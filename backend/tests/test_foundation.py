"""验证公共底座的服务边界、错误响应和追踪行为"""

import asyncio
import io
import json
import logging
import os
import secrets
import unittest
from time import time
from unittest.mock import patch

import httpx
import jwt
from fastapi import Request
from pydantic import ValidationError

from blm_ai_platform.shared.app_factory import create_service_app
from blm_ai_platform.shared.clients import InternalServiceClient
from blm_ai_platform.shared.context import RequestContext, request_context
from blm_ai_platform.shared.errors import AppError
from blm_ai_platform.shared.service_auth import issue_service_token
from blm_ai_platform.shared.settings import InternalTarget, ServiceCredential, ServiceSettings, load_settings


class SettingsTests(unittest.TestCase):
    def test_service_environment_isolation(self):
        with patch.dict(os.environ, {"BLM_AUTH_SERVICE_LOG_LEVEL": "ERROR"}, clear=True):
            self.assertEqual(load_settings("auth-service").log_level, "ERROR")
            self.assertEqual(load_settings("mcp-gateway").log_level, "INFO")

    def test_default_configuration_trusts_no_callers(self):
        settings = load_settings("auth-service")
        self.assertEqual(settings.trusted_callers, {})
        self.assertEqual(settings.internal_targets, {})

    def test_short_secret_is_rejected_without_exposing_input(self):
        with self.assertRaises(ValidationError) as caught:
            ServiceCredential(secret="short-secret", scopes={"service:inspect"})
        self.assertNotIn("short-secret", str(caught.exception))

    def test_target_url_cannot_embed_credentials(self):
        with self.assertRaises(ValidationError):
            InternalTarget(url="https://user:password@example.test", secret=secrets.token_urlsafe(32), scopes=set())

    def test_service_identity_cannot_be_overridden_by_environment(self):
        with patch.dict(os.environ, {"BLM_AUTH_SERVICE_SERVICE_NAME": "platform-gateway"}, clear=True):
            self.assertEqual(load_settings("auth-service").service_name, "auth-service")


class FoundationTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.secret = secrets.token_urlsafe(32)
        self.settings = ServiceSettings(
            service_name="auth-service", environment="test", storage_required=False,
            trusted_callers={"platform-gateway": {"secret": self.secret, "scopes": {"service:inspect"}}},
        )
        self.app = create_service_app("auth-service", description="test", settings=self.settings)
        self.log = io.StringIO()
        logging.getLogger("blm_ai_platform.auth-service").handlers[0].setStream(self.log)

        @self.app.get("/__test__/number")
        async def number(value: int):
            return {"value": value}

        @self.app.get("/__test__/failure")
        async def failure():
            raise RuntimeError("private-error-content")

        @self.app.get("/__test__/business-error")
        async def business_error():
            raise AppError(409, "conflict", "业务状态冲突")

        @self.app.get("/__test__/identity")
        async def identity(request: Request):
            return {name: value for name, value in request.headers.items() if name.startswith("x-")}

        self.lifespan = self.app.router.lifespan_context(self.app)
        await self.lifespan.__aenter__()
        self.client = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=self.app, raise_app_exceptions=False), base_url="http://local",
        )

    async def asyncTearDown(self):
        await self.client.aclose()
        await self.lifespan.__aexit__(None, None, None)

    def token(self, **changes):
        now = int(time())
        payload = {"iss": "platform-gateway", "aud": "auth-service", "iat": now, "nbf": now,
                   "exp": now + 60, "jti": secrets.token_hex(16), "token_kind": "blm-service",
                   "scope": ["service:inspect"]}
        payload.update(changes)
        return jwt.encode(payload, self.secret, algorithm="HS256")

    async def internal(self, token=None, **kwargs):
        headers = kwargs.pop("headers", {})
        if token:
            headers["Authorization"] = f"Bearer {token}"
        return await self.client.get("/internal/v1/service-info", headers=headers, **kwargs)

    async def test_public_health_remains_available(self):
        response = await self.client.get("/healthz")
        self.assertEqual(response.json(), {"service": "auth-service", "status": "ok"})

    async def test_readiness_follows_lifespan(self):
        response = await self.client.get("/readyz")
        self.assertEqual(response.status_code, 200)
        await self.lifespan.__aexit__(None, None, None)
        response = await self.client.get("/readyz")
        self.assertEqual(response.status_code, 503)
        self.lifespan = self.app.router.lifespan_context(self.app)
        await self.lifespan.__aenter__()

    async def test_error_ids_match_response_headers(self):
        response = await self.client.get("/missing")
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json()["request_id"], response.headers["X-Request-ID"])
        self.assertEqual(response.json()["trace_id"], response.headers["X-Trace-ID"])

    async def test_validation_error_hides_bad_input(self):
        response = await self.client.get("/__test__/number", params={"value": "private-input"})
        self.assertEqual(response.status_code, 422)
        self.assertNotIn("private-input", response.text)
        self.assertEqual(response.json()["error"]["code"], "invalid_request")

    async def test_unknown_error_does_not_expose_exception(self):
        response = await self.client.get("/__test__/failure")
        self.assertEqual(response.status_code, 500)
        self.assertNotIn("private-error-content", response.text)
        self.assertNotIn("private-error-content", self.log.getvalue())
        self.assertIn('"exception_type": "RuntimeError"', self.log.getvalue())
        self.assertEqual(response.headers["X-Trace-ID"], response.json()["trace_id"])

    async def test_business_error_uses_shared_envelope(self):
        response = await self.client.get("/__test__/business-error")
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["error"]["code"], "conflict")

    async def test_http_method_error_preserves_allow_header(self):
        response = await self.client.post("/healthz")
        self.assertEqual(response.status_code, 405)
        self.assertIn("GET", response.headers["allow"])

    async def test_external_trace_headers_are_replaced(self):
        response = await self.client.get("/healthz", headers={"X-Trace-ID": "a" * 32, "X-Request-ID": "b" * 32})
        self.assertNotEqual(response.headers["X-Trace-ID"], "a" * 32)
        self.assertNotEqual(response.headers["X-Request-ID"], "b" * 32)

    async def test_identity_headers_are_removed(self):
        response = await self.client.get("/__test__/identity", headers={
            "X-User-ID": "1", "X-Dept-ID": "2", "X-Internal-Role": "admin", "X-Company-ID": "3",
        })
        self.assertEqual(response.json(), {})

    async def test_concurrent_requests_do_not_share_context(self):
        responses = await asyncio.gather(*(self.client.get("/healthz") for _ in range(8)))
        self.assertEqual(len({response.headers["X-Request-ID"] for response in responses}), 8)
        self.assertIsNone(request_context.get())

    async def test_logs_exclude_headers_and_query_values(self):
        await self.client.get("/healthz?token=private-query", headers={"Authorization": "Bearer private-header"})
        output = self.log.getvalue()
        self.assertNotIn("private-query", output)
        self.assertNotIn("private-header", output)
        record = json.loads(output.splitlines()[-1])
        self.assertEqual(record["service"], "auth-service")
        self.assertEqual(record["route"], "/healthz")
        self.assertIsNotNone(record["trace_id"])

    async def test_missing_service_token_is_unauthorized(self):
        response = await self.internal()
        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.headers["WWW-Authenticate"], "Bearer")

    async def test_valid_service_token_is_accepted(self):
        response = await self.internal(self.token())
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["service"], "auth-service")
        self.assertFalse(self.secret in self.log.getvalue(), "日志包含服务凭据")

    async def test_internal_trace_continues_only_after_authentication(self):
        headers = {"X-Trace-ID": "a" * 32, "X-Request-ID": "b" * 32}
        allowed = await self.internal(self.token(), headers=dict(headers))
        denied = await self.internal(headers=dict(headers))
        self.assertEqual(allowed.headers["X-Trace-ID"], "a" * 32)
        self.assertEqual(allowed.headers["X-Request-ID"], "b" * 32)
        self.assertNotEqual(denied.headers["X-Trace-ID"], "a" * 32)

    async def test_malformed_service_token_is_unauthorized(self):
        self.assertEqual((await self.internal("invalid-token")).status_code, 401)

    async def test_expired_service_token_is_unauthorized(self):
        now = int(time())
        response = await self.internal(self.token(iat=now - 120, nbf=now - 120, exp=now - 60))
        self.assertEqual(response.status_code, 401)

    async def test_wrong_audience_is_unauthorized(self):
        self.assertEqual((await self.internal(self.token(aud="mcp-gateway"))).status_code, 401)

    async def test_unknown_issuer_is_unauthorized(self):
        self.assertEqual((await self.internal(self.token(iss="mcp-gateway"))).status_code, 401)

    async def test_non_service_token_is_unauthorized(self):
        self.assertEqual((await self.internal(self.token(token_kind="employee"))).status_code, 401)

    async def test_token_requires_expiration(self):
        now = int(time())
        payload = {"iss": "platform-gateway", "aud": "auth-service", "iat": now}
        token = jwt.encode(payload, self.secret, algorithm="HS256")
        self.assertEqual((await self.internal(token)).status_code, 401)

    async def test_token_lifetime_cannot_exceed_five_minutes(self):
        self.assertEqual((await self.internal(self.token(exp=int(time()) + 600))).status_code, 401)

    async def test_missing_operation_scope_is_forbidden(self):
        self.assertEqual((await self.internal(self.token(scope=[]))).status_code, 403)

    async def test_scope_cannot_exceed_caller_configuration(self):
        self.assertEqual((await self.internal(self.token(scope=["service:inspect", "admin"]))).status_code, 403)

    async def test_disabled_docs_are_unavailable(self):
        app = create_service_app("mcp-gateway", description="test", settings=ServiceSettings(
            service_name="mcp-gateway", docs_enabled=False,
        ))
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://local") as client:
            for path in ("/docs", "/redoc", "/openapi.json"):
                self.assertEqual((await client.get(path)).status_code, 404)


class InternalClientTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.settings = ServiceSettings(service_name="platform-gateway", internal_targets={
            "auth-service": {"url": "http://auth-service:9001", "secret": secrets.token_urlsafe(32),
                             "scopes": {"service:inspect"}},
        })

    async def test_client_signs_and_propagates_context(self):
        def transport(request):
            self.assertEqual(str(request.url), "http://auth-service:9001/internal/v1/service-info")
            self.assertEqual(request.headers["X-Trace-ID"], "a" * 32)
            claims = jwt.decode(request.headers["Authorization"].split()[1],
                                self.settings.internal_targets["auth-service"].secret.get_secret_value(),
                                algorithms=["HS256"], audience="auth-service", issuer="platform-gateway")
            self.assertEqual(claims["scope"], ["service:inspect"])
            return httpx.Response(200, json={"service": "auth-service", "version": "0.1.0"})

        marker = request_context.set(RequestContext(request_id="b" * 32, trace_id="a" * 32))
        try:
            async with httpx.AsyncClient(transport=httpx.MockTransport(transport)) as client:
                result = await InternalServiceClient(self.settings, client).get_service_info("auth-service")
                self.assertEqual(result.service, "auth-service")
        finally:
            request_context.reset(marker)

    async def test_transport_failure_maps_to_unavailable(self):
        def transport(request):
            raise httpx.ConnectError("private-connection-details")

        async with httpx.AsyncClient(transport=httpx.MockTransport(transport)) as client:
            with self.assertRaises(AppError) as caught:
                await InternalServiceClient(self.settings, client).get_service_info("auth-service")
            self.assertEqual(caught.exception.status_code, 503)
            self.assertNotIn("private-connection-details", caught.exception.message)

    async def test_redirect_is_not_followed(self):
        requests = []

        def transport(request):
            requests.append(request)
            return httpx.Response(302, headers={"Location": "https://other.example/"})

        async with httpx.AsyncClient(transport=httpx.MockTransport(transport)) as client:
            with self.assertRaises(AppError):
                await InternalServiceClient(self.settings, client).get_service_info("auth-service")
        self.assertEqual(len(requests), 1)

    async def test_invalid_response_does_not_escape_as_raw_body(self):
        async with httpx.AsyncClient(transport=httpx.MockTransport(
            lambda request: httpx.Response(200, text="private-upstream-body"),
        )) as client:
            with self.assertRaises(AppError) as caught:
                await InternalServiceClient(self.settings, client).get_service_info("auth-service")
            self.assertEqual(caught.exception.status_code, 502)
            self.assertNotIn("private-upstream-body", caught.exception.message)

    async def test_unconfigured_target_does_not_send_request(self):
        settings = ServiceSettings(service_name="platform-gateway")
        async with httpx.AsyncClient() as client:
            with self.assertRaises(AppError) as caught:
                await InternalServiceClient(settings, client).get_service_info("auth-service")
            self.assertEqual(caught.exception.status_code, 503)

    async def test_issue_scope_must_be_allowed_by_configuration(self):
        with self.assertRaises(AppError) as caught:
            issue_service_token(self.settings, "auth-service", frozenset({"admin"}))
        self.assertEqual(caught.exception.status_code, 403)
