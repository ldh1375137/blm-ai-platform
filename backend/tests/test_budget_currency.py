"""统一币种隔离回归：公开汇率HTTP与数据库会话均替换为受控边界"""

import asyncio
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase, TestCase
from unittest.mock import AsyncMock, MagicMock, patch

import httpx

from blm_ai_platform.platform_gateway import currency, invocation
from blm_ai_platform.shared.errors import AppError
from blm_ai_platform.platform_gateway.schemas import TokenUsage


class CurrencyCalculationTests(TestCase):
    def test_both_conversion_directions_and_same_currency(self):
        for target, source, expected in ((1, 2, "7"), (2, 1, str(Decimal(1) / 7)), (1, 1, "1"), (2, 2, "1")):
            with self.subTest(target=target, source=source):
                self.assertEqual(currency.exchange_multiplier(dict(currency=target, usd_cny=Decimal(7)), source), Decimal(expected))

    def test_unavailable_rate_blocks_only_cross_currency(self):
        policy = dict(currency=1, usd_cny=Decimal(0))
        self.assertEqual(currency.exchange_multiplier(policy, 1), Decimal(1))
        with self.assertRaises(AppError) as caught:
            currency.exchange_multiplier(policy, 2)
        self.assertEqual(caught.exception.code, "exchange_rate_unavailable")

    def test_small_cost_rounds_up_at_six_decimal_places(self):
        self.assertEqual(currency.converted_amount("0.000001", "0.1"), Decimal("0.000001"))
        self.assertEqual(currency.converted_amount("1", Decimal(1) / 7), Decimal("0.142858"))
        self.assertEqual(currency.converted_amount("0", "7"), Decimal("0.000000"))


class ExchangeRateTests(IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.calls = []
        self.payload = dict(base="USD", quote="CNY", rate=7, date=datetime.now(UTC).date().isoformat())
        self.failure = False

        async def handle(request):
            self.calls.append(request)
            if self.failure:
                raise httpx.ReadTimeout("synthetic timeout", request=request)
            return httpx.Response(200, json=self.payload)

        self.client = httpx.AsyncClient(transport=httpx.MockTransport(handle))
        self.addAsyncCleanup(self.client.aclose)
        for name, value in (("_latest_rate", {}), ("_refresh_after", 0), ("_rate_lock", asyncio.Lock())):
            mock = patch.object(currency, name, value)
            mock.start()
            self.addCleanup(mock.stop)
        mock = patch.object(currency.httpx, "AsyncClient", return_value=self.client)
        self.client_factory = mock.start()
        self.addCleanup(mock.stop)

    async def test_fixed_public_request_and_hour_cache(self):
        first = await currency.latest_exchange_rate()
        self.assertTrue(first["rate_available"])
        self.assertEqual(first["usd_cny"], Decimal(7))
        self.assertEqual(await currency.latest_exchange_rate(), first)
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(str(self.calls[0].url), "https://api.frankfurter.dev/v2/providers/ecb/rate/usd/cny")
        self.assertEqual(self.calls[0].content, b"")
        self.assertNotIn("authorization", self.calls[0].headers)
        self.client_factory.assert_called_once_with(timeout=5, trust_env=False, follow_redirects=False)
        self.assertGreater(currency._refresh_after - currency.time.monotonic(), 3590)

    async def test_concurrent_reads_share_one_refresh(self):
        results = await asyncio.gather(*(currency.latest_exchange_rate() for _ in range(8)))
        self.assertTrue(all(item["rate_available"] for item in results))
        self.assertEqual(len(self.calls), 1)

    async def test_failure_drops_previous_rate_and_caches_failure_for_one_minute(self):
        currency._latest_rate = dict(usd_cny=Decimal(7), rate_available=True)
        self.failure = True
        result = await currency.latest_exchange_rate()
        self.assertFalse(result["rate_available"])
        self.assertEqual(result["usd_cny"], 0)
        self.assertIsNone(result["rate_date"])
        await currency.latest_exchange_rate()
        self.assertEqual(len(self.calls), 1)
        self.assertTrue(50 < currency._refresh_after - currency.time.monotonic() <= 60)

    async def test_invalid_reference_rates_fail_closed(self):
        today = datetime.now(UTC).date()
        changes = [{"rate": value} for value in (0, -1, "NaN", "Infinity", 10001, None)]
        changes += [{"base": "CNY"}, {"quote": "USD"}, {"date": "invalid"},
                    {"date": (today - timedelta(days=8)).isoformat()},
                    {"date": (today + timedelta(days=1)).isoformat()}]
        original = self.payload.copy()
        # 每次提供独立HTTP客户端，避免复用已退出上下文的连接
        for change in changes:
            with self.subTest(change=change):
                currency._refresh_after = 0
                self.payload = {**original, **change}
                response = httpx.Response(200, json=self.payload, request=httpx.Request("GET", "https://fixture.test"))
                fixture = MagicMock()
                fixture.__aenter__ = AsyncMock(return_value=fixture)
                fixture.__aexit__ = AsyncMock(return_value=False)
                fixture.get = AsyncMock(return_value=response)
                self.client_factory.return_value = fixture
                self.assertFalse((await currency.latest_exchange_rate())["rate_available"])


class SettlementSnapshotTests(IsolatedAsyncioTestCase):
    async def test_settlement_uses_frozen_multiplier_and_original_buckets(self):
        row = dict(status=1, reserved_amount=Decimal("2"), bucket_ids=[11, 12, 13, 14],
                   price_snapshot={"exchange": {"multiplier": "7"}})
        result = MagicMock()
        result.mappings.return_value.one.side_effect = [row] + [dict(reserved_amount=Decimal("2"))] * 4
        session = SimpleNamespace(execute=AsyncMock(return_value=result))
        with patch.object(invocation, "load_currency", new=AsyncMock(side_effect=AssertionError("不能重读汇率"))):
            await invocation.settle(session, 1, SimpleNamespace(id="201", username="fixture"), Decimal("0.1"))
        updates = [call.args[0].compile().params for call in session.execute.call_args_list
                   if call.args[0].is_update]
        self.assertEqual(len(updates), 5)
        for values in updates[:4]:
            self.assertEqual(values["used_amount_1"], Decimal("0.700000"))
            self.assertEqual(values["reserved_amount_1"], Decimal("2"))
        self.assertEqual(updates[-1]["cost_amount"], Decimal("0.700000"))
        self.assertEqual(updates[-1]["source_cost_amount"], Decimal("0.1"))

    async def test_already_settled_attempt_cannot_deduct_again(self):
        result = MagicMock()
        result.mappings.return_value.one.return_value = dict(status=2)
        session = SimpleNamespace(execute=AsyncMock(return_value=result))
        with self.assertRaises(AppError) as caught:
            await invocation.settle(session, 1, SimpleNamespace(id="201"), Decimal("1"))
        self.assertEqual(caught.exception.code, "attempt_already_settled")
        self.assertEqual(session.execute.await_count, 1)

    async def test_unknown_usage_and_overrun_do_not_release_reservation(self):
        result = MagicMock()
        result.mappings.return_value.one.return_value = dict(source_reserved_amount=Decimal("0.000001"))
        session = SimpleNamespace(execute=AsyncMock(return_value=result), commit=AsyncMock())
        price = dict(input_per_million="2", output_per_million="4")
        cases = [(None, "invalid_model_usage"),
                 (TokenUsage(prompt_tokens=10, completion_tokens=2, total_tokens=11), "invalid_model_usage"),
                 (TokenUsage(prompt_tokens=10, completion_tokens=17, total_tokens=27), "invalid_model_usage"),
                 (TokenUsage(prompt_tokens=10, completion_tokens=2, total_tokens=12), "reservation_bound_exceeded")]
        with patch.object(invocation, "settle", new=AsyncMock()) as settle:
            for usage, code in cases:
                with self.subTest(code=code), self.assertRaises(AppError) as caught:
                    await invocation.settle_model_usage(session, 1, SimpleNamespace(id="201"), usage, price, 16)
                self.assertEqual(caught.exception.code, code)
        settle.assert_not_awaited()
        session.commit.assert_not_awaited()

    async def test_failure_releases_only_proven_undispatched_attempt(self):
        result = MagicMock(rowcount=1)
        session = SimpleNamespace(execute=AsyncMock(return_value=result), rollback=AsyncMock(), commit=AsyncMock())
        for code, undispatched, expected in (("model_not_dispatched", True, 1),
                ("model_not_dispatched", False, 0), ("model_timeout", True, 0),
                ("model_stream_incomplete", True, 0), ("chat_cancelled", True, 0)):
            with self.subTest(code=code, undispatched=undispatched), \
                    patch.object(invocation, "settle", new=AsyncMock()) as settle:
                await invocation.record_invocation_failure(session, None, 1,
                    SimpleNamespace(id="201", username="fixture"), AppError(502, code, "fixture"), {}, undispatched=undispatched)
                self.assertEqual(settle.await_count, expected)

    def test_full_message_reservation_includes_system_prompt_and_ignores_legacy_manual_amount(self):
        body = invocation.CompletionInput(model="fixture", messages=[dict(role="user", content="你好")], max_tokens=16)
        price = dict(input_per_million="2", output_per_million="4", reserve_per_call="100")
        messages = invocation.provider_messages(body, dict(system_prompt="模型版本的系统提示词"))
        plain = invocation.automatic_reservation(invocation.provider_messages(body, {}), 16, price)
        full = invocation.automatic_reservation(messages, 16, price)
        self.assertGreater(full, plain)
        self.assertEqual(full, invocation.automatic_reservation(messages, 16, {**price, "reserve_per_call": "0"}))
        self.assertEqual(len(body.messages), 1)
