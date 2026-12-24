"""业务授权会话与账号隔离回归，使用内存存储和合成业务响应"""

import json
from contextlib import ExitStack
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, MagicMock, patch

from cryptography.fernet import Fernet
from pydantic import SecretStr

from blm_ai_platform.mcp_gateway import business_authorization as authorization, business_sessions as sessions
from blm_ai_platform.shared.errors import AppError


class BusinessAuthorizationTests(IsolatedAsyncioTestCase):
    def setUp(self):
        self.actor = SimpleNamespace(id="201")
        self.scope = dict(binding={"id": "301"}, source_changed=False, version=2, source_digest="synthetic-source")
        self.redis = SimpleNamespace(get=AsyncMock(), mget=AsyncMock(), delete=AsyncMock())
        self.request = SimpleNamespace(cookies={}, headers={}, app=SimpleNamespace(state=SimpleNamespace(
            settings=SimpleNamespace(environment="test", business_token_master_key=SecretStr(Fernet.generate_key().decode())),
            storage=SimpleNamespace(redis=self.redis, redis_key=lambda key: "test:" + key),
            mcp_http=None, internal_client=SimpleNamespace(get_mcp_principal=AsyncMock(return_value=self.actor)))))

    async def test_session_keys_separate_users_binding_versions_and_sources(self):
        original = sessions.session_keys(self.request, self.actor, self.scope)
        variants = [sessions.session_keys(self.request, SimpleNamespace(id="202"), self.scope),
            sessions.session_keys(self.request, self.actor, dict(self.scope, version=3)),
            sessions.session_keys(self.request, self.actor, dict(self.scope, source_digest="changed-source"))]
        self.assertTrue(all(not set(original).intersection(keys) for keys in variants))

    async def test_token_is_encrypted_and_saved_with_bounded_expiry(self):
        pipe = MagicMock()
        pipe.execute = AsyncMock()
        pipe.__aenter__ = AsyncMock(return_value=pipe)
        pipe.__aexit__ = AsyncMock(return_value=False)
        self.redis.pipeline = MagicMock(return_value=pipe)
        await sessions.save_session(self.request, self.actor, self.scope, SecretStr("Bearer synthetic"), 60)
        saved = pipe.set.call_args_list
        self.assertEqual(saved[0].kwargs["ex"], 60)
        self.assertNotIn("Bearer synthetic", saved[0].args[1])
        self.assertEqual(sessions.session_cipher(self.request).decrypt(saved[0].args[1].encode()), b"Bearer synthetic")
        self.assertGreater(saved[1].kwargs["ex"], 60)
        pipe.execute.assert_awaited_once()

    async def test_authorization_status_distinguishes_expired_missing_and_live_tokens(self):
        with patch.object(sessions.time, "time", return_value=100):
            for values, expected in (([None, None], "unauthorized"),
                    ([None, json.dumps(dict(expires_at=200))], "expired"),
                    (["cipher", json.dumps(dict(expires_at=99))], "expired"),
                    (["cipher", json.dumps(dict(expires_at=200))], "authorized")):
                self.redis.mget.return_value = values
                with self.subTest(expected=expected):
                    result = await sessions.session_status(self.request, self.actor, self.scope)
                    self.assertEqual(result["status"], expected)

    async def test_authorized_token_roundtrip_and_no_fallback_for_other_user(self):
        encrypted = sessions.session_cipher(self.request).encrypt(b"Bearer synthetic").decode()
        with patch.object(sessions, "session_status", new=AsyncMock(return_value=dict(status="authorized"))):
            self.redis.get.return_value = encrypted
            token = await sessions.authorized_token(self.request, self.actor, self.scope)
            self.assertEqual(token.get_secret_value(), "Bearer synthetic")
            self.redis.get.return_value = None
            with self.assertRaises(AppError) as caught:
                await sessions.authorized_token(self.request, SimpleNamespace(id="202"), self.scope)
            self.assertEqual(caught.exception.code, "business_authorization_required")
            self.assertIn(":202:", self.redis.get.call_args.args[0])

    async def test_corrupt_ciphertext_fails_closed(self):
        self.redis.get.return_value = "invalid-ciphertext"
        with patch.object(sessions, "session_status", new=AsyncMock(return_value=dict(status="authorized"))):
            with self.assertRaises(AppError) as caught:
                await sessions.authorized_token(self.request, self.actor, self.scope)
        self.assertEqual(caught.exception.code, "business_authorization_decryption_failed")

    async def test_revoke_deletes_only_current_users_token_and_status(self):
        await sessions.revoke_session(self.request, self.actor, self.scope)
        self.redis.delete.assert_awaited_once_with(*sessions.session_keys(self.request, self.actor, self.scope))

    async def test_missing_storage_or_key_is_explicit(self):
        self.request.app.state.storage.redis = None
        with self.assertRaises(AppError) as caught:
            sessions.session_storage(self.request)
        self.assertEqual(caught.exception.code, "business_authorization_storage_missing")
        self.request.app.state.settings.business_token_master_key = None
        with self.assertRaises(AppError) as caught:
            sessions.session_cipher(self.request)
        self.assertEqual(caught.exception.code, "business_authorization_key_missing")

    async def login(self, payload=None, identity_error=None, changed=False):
        db = SimpleNamespace(commit=AsyncMock())
        payload = payload if payload is not None else dict(accessToken="synthetic-token", tokenPrefix="Bearer", expireIn="-1")
        with ExitStack() as stack:
            stack.enter_context(patch.object(authorization, "bound_scope", new=AsyncMock(
                side_effect=[self.scope, dict(self.scope, version=3)] if changed else None, return_value=self.scope)))
            stack.enter_context(patch.object(authorization, "account_summaries", new=AsyncMock(
                return_value={"301": dict(active=True, username="synthetic-user")})))
            api = stack.enter_context(patch.object(authorization, "api_request", new=AsyncMock(return_value=payload)))
            stack.enter_context(patch.object(authorization, "check_identity", new=AsyncMock(side_effect=identity_error)))
            save = stack.enter_context(patch.object(authorization, "save_session", new=AsyncMock()))
            stack.enter_context(patch.object(authorization, "audit_action", new=AsyncMock()))
            try:
                result = await authorization.login(authorization.AuthorizationLogin(password=SecretStr("synthetic")),
                    self.actor, db, self.request)
            except AppError:
                save.assert_not_awaited()
                db.commit.assert_not_awaited()
                raise
        return result, save, api

    async def test_password_login_caps_unlimited_business_expiry_at_eight_hours(self):
        result, save, api = await self.login()
        self.assertEqual(result["status"], "authorized")
        self.assertEqual(save.call_args.args[-1], 28800)
        self.assertNotEqual(api.call_args.kwargs["parameters"]["password"], "synthetic")

    async def test_password_login_keeps_shorter_business_expiry(self):
        _, save, _ = await self.login(dict(accessToken="synthetic", tokenPrefix="Bearer", expireIn="60"))
        self.assertEqual(save.call_args.args[-1], 60)

    async def test_invalid_login_contract_never_saves_authorization(self):
        for changes in (dict(expireIn=True), dict(expireIn="1.5"), dict(expireIn=0),
                dict(accessToken="bad\nheader"), dict(tokenPrefix="Basic")):
            payload = dict(accessToken="synthetic", tokenPrefix="Bearer", expireIn=60)
            payload.update(changes)
            with self.subTest(changes=changes), self.assertRaises(AppError):
                await self.login(payload)

    async def test_wrong_identity_and_concurrent_rebinding_never_save_token(self):
        with self.assertRaises(AppError) as caught:
            await self.login(identity_error=AppError(403, "business_authorization_identity_mismatch", "不一致"))
        self.assertEqual(caught.exception.code, "business_authorization_identity_mismatch")
        with self.assertRaises(AppError) as caught:
            await self.login(changed=True)
        self.assertEqual(caught.exception.code, "business_authorization_changed")
