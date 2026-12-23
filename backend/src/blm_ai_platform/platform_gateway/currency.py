"""统一预算币种与汇率换算，结算只使用调用发起时的汇率快照"""

import asyncio
import time
from datetime import UTC, date, datetime
from decimal import Decimal, InvalidOperation, ROUND_UP

import httpx
import sqlalchemy as sa

from blm_ai_platform.platform_gateway.invocation_models import budget_currency, subject_budget, quota_bucket, usage_attempt
from blm_ai_platform.platform_gateway.access_models import company_budget, grant_budget, model_application
from blm_ai_platform.shared.errors import AppError


_rate_lock = asyncio.Lock()
_latest_rate = {}
_refresh_after = 0


async def latest_exchange_rate():
    """按小时获取ECB参考汇率；失败后一分钟可重试，不沿用失效缓存或手工汇率。"""
    global _latest_rate, _refresh_after
    async with _rate_lock:
        if time.monotonic() < _refresh_after:
            return _latest_rate
        try:
            async with httpx.AsyncClient(timeout=5, trust_env=False, follow_redirects=False) as client:
                response = await client.get("https://api.frankfurter.dev/v2/providers/ecb/rate/usd/cny")
                response.raise_for_status()
                data = response.json()
            rate = Decimal(str(data["rate"]))
            rate_date = date.fromisoformat(data["date"])
            if (data["base"] != "USD" or data["quote"] != "CNY" or not rate.is_finite()
                    or not 0 < rate <= 10000 or not 0 <= (datetime.now(UTC).date() - rate_date).days <= 7):
                raise ValueError("Invalid or expired reference rate")
            _latest_rate = dict(usd_cny=rate, rate_date=rate_date.isoformat(),
                fetched_at=datetime.now(UTC).isoformat(), rate_available=True,
                source=f"Frankfurter / ECB · {rate_date.isoformat()}")
            _refresh_after = time.monotonic() + 3600
        except (httpx.HTTPError, ValueError, KeyError, TypeError, InvalidOperation):
            _latest_rate = dict(usd_cny=Decimal(0), rate_date=None, fetched_at=None,
                rate_available=False, source="Frankfurter / ECB")
            _refresh_after = time.monotonic() + 60
        return _latest_rate


async def load_currency(session, *, locked=False):
    statement = sa.select(budget_currency).where(budget_currency.c.id == 1,
        budget_currency.c.tenant_id == 0, budget_currency.c.is_deleted == 0)
    row = (await session.execute(statement.with_for_update() if locked else statement)).mappings().one_or_none()
    if row is None:
        raise AppError(403, "budget_currency_missing", "请先配置统一预算币种")
    return {**row, **await latest_exchange_rate()}


def exchange_multiplier(policy, source_currency):
    if source_currency == policy["currency"]:
        return Decimal(1)
    rate = Decimal(policy["usd_cny"])
    if rate <= 0:
        raise AppError(503, "exchange_rate_unavailable", "公开汇率暂不可用，请稍后重试跨币种调用")
    return rate if source_currency == 2 else Decimal(1) / rate


def converted_amount(amount, multiplier):
    return (Decimal(amount) * Decimal(multiplier)).quantize(Decimal("0.000001"), rounding=ROUND_UP)


async def currency_in_use(session):
    statements = [sa.select(sa.literal(1)).select_from(table).where(table.c.tenant_id == 0,
        table.c.is_deleted == 0) for table in
        (company_budget, subject_budget, grant_budget, model_application, quota_bucket, usage_attempt)]
    return await session.scalar(sa.union_all(*statements).limit(1)) is not None
