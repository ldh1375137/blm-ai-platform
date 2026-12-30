"""业务授权会话与账号隔离回归，使用内存存储和合成业务响应"""

import json
from datetime import timedelta
from contextlib import ExitStack
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, MagicMock, patch

from cryptography.fernet import Fernet
from pydantic import SecretStr

from blm_ai_platform.mcp_gateway import business_authorization as authorization, business_sessions as sessions
from blm_ai_platform.shared.errors import AppError
from blm_ai_platform.mcp_gateway import business_renewal as renewal


class BusinessAuthorizationTests(IsolatedAsyncioTestCase):
    def setUp(self):
        self.actor = SimpleNamespace(id="201")
        self.scope = dict(user_id="201", binding={"id": "301"}, source_changed=False, version=2, source_digest="synthetic-source")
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
        db = SimpleNamespace(commit=AsyncMock(), execute=AsyncMock())
        payload = payload if payload is not None else dict(accessToken="synthetic-token", tokenPrefix="Bearer", expireIn="-1")
        with ExitStack() as stack:
            stack.enter_context(patch.object(renewal, "login_lock", return_value=MagicMock()))
            stack.enter_context(patch.object(renewal, "valid_binding", new=AsyncMock(return_value=not changed)))
            stack.enter_context(patch.object(authorization, "bound_scope", new=AsyncMock(
                side_effect=[self.scope, dict(self.scope, version=3)] if changed else None, return_value=self.scope)))
            stack.enter_context(patch.object(renewal, "account_summaries", new=AsyncMock(
                return_value={"301": dict(active=True, username="synthetic-user")})))
            api = stack.enter_context(patch.object(renewal, "api_request", new=AsyncMock(return_value=payload)))
            stack.enter_context(patch.object(renewal, "check_identity", new=AsyncMock(side_effect=identity_error)))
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

    async def test_proxy_token_is_limited_to_verified_owner(self):
        self.scope.update(proxy_owners=["11"], binding_error=None)
        token = SecretStr("Bearer operator")
        self.redis.get.return_value = None
        response = dict(ownerId=11, tokenPrefix="Bearer ", expireIn=60, accessToken="customer")
        with patch.object(sessions, "api_request", new=AsyncMock(side_effect=[
            dict(user=dict(id=301, status=0)), response])) as api:
            owner, proxy = await sessions.proxy_token(self.request, self.actor, self.scope, token, None)
            self.assertEqual((owner, proxy.get_secret_value()), ("11", "Bearer customer"))
            self.assertEqual(api.call_args.args[4], "/wms/user/proxyOwnerLogin")
            self.assertEqual(api.call_args.kwargs["parameters"], {"ownerId": "11"})
        for invalid in (dict(ownerId=22), dict(expireIn=0), dict(accessToken="bad token")):
            with patch.object(sessions, "api_request", new=AsyncMock(side_effect=[
                dict(user=dict(id=301, status=0)), {**response, **invalid}])), self.assertRaises(AppError):
                await sessions.proxy_token(self.request, self.actor, self.scope, token, "11")

    async def test_proxy_denies_unassigned_and_ambiguous_owner_without_login(self):
        self.scope.update(proxy_owners=["11", "12"], owners_all=True)
        token = SecretStr("Bearer operator")
        self.redis.get.return_value = None
        with patch.object(sessions, "api_request", new=AsyncMock()) as api:
            for owner in (None, "99"):
                with self.assertRaises(AppError):
                    await sessions.proxy_token(self.request, self.actor, self.scope, token, owner)
            api.assert_not_awaited()
        self.assertNotEqual(sessions.selection_key(self.request, self.actor, self.scope, token),
            sessions.selection_key(self.request, self.actor, self.scope, SecretStr("Bearer other")))

    async def test_default_owner_is_checked_against_current_scope(self):
        self.scope.update(proxy_owners=["11", "12"])
        self.redis.get.return_value = "12"
        token = SecretStr("Bearer employee")
        with patch.object(sessions, "api_request", new=AsyncMock(side_effect=[
            dict(user=dict(id=301, status=0)), dict(ownerId="12", tokenPrefix="Bearer", expireIn=60, accessToken="proxy")
        ])) as api:
            owner, _ = await sessions.proxy_token(self.request, self.actor, self.scope, token, None)
            self.assertEqual(owner, "12")
            self.scope["proxy_owners"] = ["11"]
            with self.assertRaises(AppError):
                await sessions.proxy_token(self.request, self.actor, self.scope, token, None)
            self.assertEqual(api.await_count, 2)

    async def test_ams_refusal_never_falls_back_to_employee_token(self):
        self.scope.update(proxy_owners=["11"])
        with patch.object(sessions, "api_request", new=AsyncMock(side_effect=[
            dict(user=dict(id=301, status=0)), AppError(403, "business_api_denied", "拒绝")
        ])), self.assertRaises(AppError) as caught:
            await sessions.proxy_token(self.request, self.actor, self.scope, SecretStr("Bearer employee"), "11")
        self.assertEqual(caught.exception.code, "business_api_denied")

    async def test_expiry_follows_ams_and_opt_in_defaults_off(self):
        _, save, _ = await self.login(dict(accessToken="synthetic-token", tokenPrefix="Bearer", expireIn=54000))
        self.assertEqual(save.call_args.args[-1], 54000)
        self.assertFalse(authorization.AuthorizationLogin(password=SecretStr("synthetic")).auto_renew)
        self.assertAlmostEqual((renewal.schedule(54000) - renewal.now()).total_seconds(), 52200, delta=1)

    async def test_password_bound_to_user_source_and_binding_version(self):
        self.request.app.state.settings.business_password_master_key = SecretStr(Fernet.generate_key().decode())
        password = SecretStr("synthetic-password")
        sealed = renewal.seal(self.request, self.scope, password)
        self.assertNotIn("synthetic-password", sealed)
        self.assertEqual(renewal.unseal(self.request, self.scope, sealed), password)
        for change in (dict(user_id="202"), dict(binding=dict(id="302")), dict(version=3), dict(source_digest="other")):
            with self.assertRaises(AppError):
                renewal.unseal(self.request, dict(self.scope, **change), sealed)

    async def test_transient_failures_are_bounded_and_rejection_erases_ciphertext(self):
        db = SimpleNamespace(execute=AsyncMock(return_value=SimpleNamespace(rowcount=1)), commit=AsyncMock())
        for count, transient in [(0, True), (2, True), (3, True), (0, False)]:
            row = dict(user_id=201, business_user_id=301, lock_version=1, failure_count=count)
            with patch.object(renewal, "record", new=AsyncMock()):
                await renewal.fail(db, row, "synthetic", transient)
            values = db.execute.call_args.args[0].compile().params
            self.assertEqual(values["auto_renew"], transient and count < 3)
            if not values["auto_renew"]:
                self.assertIsNone(values["credential_ciphertext"])

    async def test_scheduled_renewal_respects_pause_idle_and_revocation(self):
        storage = self.request.app.state.storage
        db = MagicMock()
        db.execute = AsyncMock()
        db.rollback = AsyncMock()
        db.commit = AsyncMock()
        storage.session_factory = MagicMock()
        storage.session_factory.return_value.__aenter__.return_value = db
        row = dict(user_id=201, business_user_id=301, lock_version=1, binding_version=2, auto_renew=True,
            source_digest=self.scope["source_digest"], credential_ciphertext="sealed", status="active", failure_count=0,
            last_used_time=renewal.now(), next_renew_time=renewal.now())
        with ExitStack() as stack:
            stack.enter_context(patch.object(renewal, "login_lock", return_value=MagicMock()))
            stack.enter_context(patch.object(renewal, "valid_binding", new=AsyncMock(return_value=True)))
            stack.enter_context(patch.object(renewal, "source_settings", return_value=(None, row["source_digest"])))
            stack.enter_context(patch.object(renewal, "session_status", new=AsyncMock(return_value=dict(status="expired"))))
            stack.enter_context(patch.object(renewal, "unseal", return_value=SecretStr("synthetic")))
            stack.enter_context(patch.object(renewal, "record", new=AsyncMock()))
            read = stack.enter_context(patch.object(renewal, "read_row", new=AsyncMock()))
            login = stack.enter_context(patch.object(renewal, "authenticate", new=AsyncMock(return_value=(SecretStr("new"), 54000))))
            save = stack.enter_context(patch.object(renewal, "save_session", new=AsyncMock()))
            for value in (None, dict(row, auto_renew=False), dict(row, binding_version=1),
                          dict(row, last_used_time=renewal.now()-timedelta(days=8))):
                read.return_value = value
                await renewal.renew(self.request, self.actor, self.scope)
            login.assert_not_awaited()
            read.return_value = row
            db.execute.return_value = SimpleNamespace(rowcount=0)
            await renewal.renew(self.request, self.actor, self.scope)
            save.assert_not_awaited()
            db.execute.return_value = SimpleNamespace(rowcount=1)
            await renewal.renew(self.request, self.actor, self.scope)
            save.assert_awaited_once()
