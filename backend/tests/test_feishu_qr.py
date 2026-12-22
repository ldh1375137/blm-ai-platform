"""内嵌飞书扫码协议隔离回归，不连接业务库或真实飞书"""

import asyncio
import hashlib
import json
import time
import unittest
from unittest.mock import AsyncMock, patch

import httpx

import test_feishu_auth
from test_system_management import MemorySessions
from blm_ai_platform.auth_service import feishu_qr
from blm_ai_platform.shared.errors import AppError


class QrSessions(MemorySessions):
    async def set(self, key, value, nx=False, xx=False, **kwargs):
        if nx and key in self.values or xx and key not in self.values:
            return None
        self.values[key] = value
        return True


class FeishuQrTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        await test_feishu_auth.FeishuAuthTests.asyncSetUp(self)
        self.app.include_router(feishu_qr.router)
        self.redis = QrSessions()
        self.app.state.storage.redis = self.redis
        self.headers = {"X-Requested-With": "XMLHttpRequest", "Origin": "http://127.0.0.1:5137"}
        self.device = {"device_code": "private-device-code", "user_code": "TEST-CODE",
            "verification_uri_complete": "https://accounts.feishu.cn/oauth/verify?user_code=TEST-CODE",
            "expires_in": 600, "interval": 5}

    async def begin(self):
        with patch.object(feishu_qr, "device_request", new=AsyncMock(return_value=self.device)):
            response = await self.client.post("/api/v1/auth/feishu/qr/start", json={"return_to": "/organization"}, headers=self.headers)
        self.assertEqual(response.status_code, 200, response.text)
        self.challenge = response.json()["challenge_id"]
        self.key = "fixture:feishu-qr:" + hashlib.sha256((self.client.cookies["blm_feishu_qr"] + ":" + self.challenge).encode()).hexdigest()
        return response

    async def poll(self):
        return await self.client.post("/api/v1/auth/feishu/qr/poll", json={"challenge_id": self.challenge}, headers=self.headers)

    async def test_start_keeps_device_code_server_side_and_sets_http_only_cookie(self):
        response = await self.begin()
        self.assertIn("HttpOnly", response.headers["set-cookie"])
        self.assertIn("SameSite=strict", response.headers["set-cookie"])
        self.assertEqual(response.headers["cache-control"], "no-store")
        self.assertNotIn("private-device-code", response.text)
        self.assertNotIn("synthetic-secret", response.text)
        self.assertEqual(json.loads(self.redis.values[self.key])["return_to"], "/organization")

    async def test_start_rejects_cross_origin_and_external_return_without_upstream_call(self):
        with patch.object(feishu_qr, "device_request", new=AsyncMock()) as remote:
            response = await self.client.post("/api/v1/auth/feishu/qr/start", json={}, headers={**self.headers, "Origin": "https://external.example"})
            self.assertEqual(response.status_code, 403)
            response = await self.client.post("/api/v1/auth/feishu/qr/start", json={"return_to": "https://external.example"}, headers=self.headers)
            self.assertEqual(response.status_code, 422)
            remote.assert_not_awaited()

    async def test_untrusted_verification_url_is_rejected(self):
        self.device["verification_uri_complete"] = "https://accounts.feishu.cn.external.example/login"
        with patch.object(feishu_qr, "device_request", new=AsyncMock(return_value=self.device)):
            response = await self.client.post("/api/v1/auth/feishu/qr/start", json={}, headers=self.headers)
        self.assertEqual(response.status_code, 502)

    async def test_poll_rejects_different_browser_without_contacting_feishu(self):
        await self.begin()
        self.client.cookies.clear()
        with patch.object(feishu_qr, "device_request", new=AsyncMock()) as remote:
            self.assertEqual((await self.poll()).status_code, 400)
            remote.assert_not_awaited()

    async def test_pending_is_throttled_and_slow_down_increases_interval(self):
        await self.begin()
        with patch.object(feishu_qr, "device_request", new=AsyncMock(return_value={"error": "authorization_pending"})) as remote:
            self.assertEqual((await self.poll()).json()["status"], "pending")
            self.assertEqual((await self.poll()).json()["status"], "pending")
            remote.assert_awaited_once()
        await self.redis.delete(self.key + ":pace")
        with patch.object(feishu_qr, "device_request", new=AsyncMock(return_value={"error": "slow_down"})):
            self.assertEqual((await self.poll()).json()["interval"], 10)
        self.assertEqual(json.loads(self.redis.values[self.key])["interval"], 10)

    async def test_denied_or_expired_never_creates_a_session(self):
        for error in ("access_denied", "expired_token"):
            await self.begin()
            with patch.object(feishu_qr, "device_request", new=AsyncMock(return_value={"error": error})), \
                 patch.object(feishu_qr, "synchronize_employee", new=AsyncMock()) as sync:
                response = await self.poll()
            self.assertEqual(response.status_code, 400)
            self.assertNotIn(self.key, self.redis.values)
            sync.assert_not_awaited()

    async def test_success_checks_identity_and_consumes_challenge_once(self):
        await self.begin()
        with patch.object(feishu_qr, "device_request", new=AsyncMock(return_value={"access_token": "private-access-token"})), \
             patch.object(feishu_qr, "profile_from_token", new=AsyncMock(return_value=(None, None, []))) as profile, \
             patch.object(feishu_qr, "synchronize_employee", new=AsyncMock(return_value=self.account)) as sync:
            response = await self.poll()
            self.assertEqual(response.json(), {"status": "complete", "return_to": "/organization"})
            self.assertIn("blm_session", response.cookies)
            self.assertNotIn("private-access-token", response.text)
            profile.assert_awaited_once()
            sync.assert_awaited_once()
            self.assertEqual((await self.poll()).status_code, 400)

    async def test_tenant_or_employee_rejection_rolls_back_without_session(self):
        await self.begin()
        with patch.object(feishu_qr, "device_request", new=AsyncMock(return_value={"access_token": "private-access-token"})), \
             patch.object(feishu_qr, "profile_from_token", new=AsyncMock(side_effect=AppError(403, "feishu_tenant_mismatch", "请使用指定企业"))):
            response = await self.poll()
        self.assertEqual(response.status_code, 403)
        self.assertNotIn("blm_session", response.cookies)
        self.session.rollback.assert_awaited_once()

    async def test_expired_challenge_is_rejected_before_exchange(self):
        await self.begin()
        saved = json.loads(self.redis.values[self.key])
        saved["expires_at"] = time.time() - 1
        self.redis.values[self.key] = json.dumps(saved)
        with patch.object(feishu_qr, "device_request", new=AsyncMock()) as remote:
            self.assertEqual((await self.poll()).status_code, 400)
            remote.assert_not_awaited()

    async def test_cancel_during_exchange_prevents_session_creation(self):
        await self.begin()
        started, release = asyncio.Event(), asyncio.Event()

        async def exchange(*args):
            started.set()
            await release.wait()
            return {"access_token": "private-access-token"}

        with patch.object(feishu_qr, "device_request", new=exchange), \
             patch.object(feishu_qr, "synchronize_employee", new=AsyncMock()) as sync:
            polling = asyncio.create_task(self.poll())
            await started.wait()
            cancelled = await self.client.post("/api/v1/auth/feishu/qr/cancel", json={"challenge_id": self.challenge}, headers=self.headers)
            self.assertEqual(cancelled.status_code, 200)
            release.set()
            self.assertEqual((await polling).status_code, 400)
            sync.assert_not_awaited()

    async def test_token_endpoint_uses_one_client_authentication_method(self):
        response = httpx.Response(400, json={"error": "authorization_pending"}, request=httpx.Request("POST", "https://accounts.feishu.cn/oauth/v3/token"))
        client = AsyncMock()
        client.post.return_value = response
        with patch.object(feishu_qr.httpx, "AsyncClient") as factory:
            factory.return_value.__aenter__.return_value = client
            result = await feishu_qr.device_request(self.settings, "/oauth/v3/token", {"client_secret": "synthetic-secret"})
        self.assertEqual(result["error"], "authorization_pending")
        self.assertIsNone(client.post.call_args.kwargs["auth"])
