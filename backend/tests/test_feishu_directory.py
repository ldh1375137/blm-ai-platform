"""飞书目录分页及失败边界，全部使用合成数据和官方接口的受控替身"""

import unittest
from unittest.mock import patch

import httpx
from pydantic import ValidationError

from blm_ai_platform.auth_service import feishu_directory as directory
from blm_ai_platform.shared.errors import AppError
from blm_ai_platform.shared.settings import ServiceSettings


def employee(open_id="ou_one", departments=None, **status):
    return dict(open_id=open_id, name="合成员工", department_ids=departments or ["od-child"],
        status={"is_activated": True, "is_frozen": False, "is_resigned": False, "is_exited": False, **status})


def department(open_id="od-child", parent="od-parent"):
    return dict(open_department_id=open_id, parent_department_id=parent, name="合成部门", status={"is_deleted": False})


class DirectoryFetchTests(unittest.IsolatedAsyncioTestCase):
    async def fetch(self, change=None):
        self.requests = []
        settings = ServiceSettings(service_name="auth-service", environment="test", storage_required=False,
            feishu_app_id="cli_fixture", feishu_app_secret="synthetic-secret", feishu_tenant_key="fixture")

        def handler(request):
            self.requests.append(request)
            path = request.url.path
            if path.endswith("internal"):
                return httpx.Response(200, json={"code": 0, "tenant_access_token": "synthetic-token"})
            if path.endswith("scopes"):
                data = dict(department_ids=["od-parent"], user_ids=["ou_one"], group_ids=[], has_more=False)
            elif path.endswith("find_by_department"):
                data = dict(items=[employee()] if request.url.params["department_id"] == "od-child" else [], has_more=False)
            elif path.endswith("/children"):
                data = dict(items=[department()] if "/od-parent/" in path else [], has_more=False)
            elif path.endswith("od-parent"):
                data = dict(department=department("od-parent", "0"))
            else:
                data = dict(department=department())
            return change(request, data) if change else httpx.Response(200, json={"code": 0, "data": data})

        client_type = httpx.AsyncClient
        with patch.object(directory.httpx, "AsyncClient", side_effect=lambda **kwargs:
                client_type(transport=httpx.MockTransport(handler), **kwargs)):
            return await directory.fetch_directory(settings)

    async def test_scope_subtree_and_employee_deduplication(self):
        result = await self.fetch()
        self.assertEqual(set(result.departments), {"od-parent", "od-child"})
        self.assertEqual(set(result.users), {"ou_one"})
        self.assertFalse(any(request.url.path.endswith("users/ou_one") for request in self.requests))
        self.assertTrue(all(request.url.host == "open.feishu.cn" for request in self.requests))
        self.assertTrue(all(request.headers.get("Authorization") == "Bearer synthetic-token"
            for request in self.requests[1:]))

    async def test_users_and_scopes_follow_all_pages(self):
        def change(request, data):
            if request.url.path.endswith("scopes") and "page_token" not in request.url.params:
                data = dict(department_ids=[], user_ids=[], group_ids=[], has_more=True, page_token="scope-next")
            if request.url.path.endswith("find_by_department") and request.url.params["department_id"] == "od-child":
                data = (dict(items=[employee()], has_more=True, page_token="user-next")
                    if "page_token" not in request.url.params else dict(items=[employee("ou_two")], has_more=False))
            return httpx.Response(200, json={"code": 0, "data": data})
        result = await self.fetch(change)
        self.assertEqual(set(result.users), {"ou_one", "ou_two"})

    async def test_missing_parent_field_requires_permission_instead_of_flattening(self):
        def change(request, data):
            if "department" in data:
                data["department"].pop("parent_department_id")
            return httpx.Response(200, json={"code": 0, "data": data})
        with self.assertRaises(AppError) as caught:
            await self.fetch(change)
        self.assertEqual(caught.exception.code, "feishu_department_permission_denied")

    async def test_failed_later_page_never_returns_partial_snapshot(self):
        def change(request, data):
            if request.url.path.endswith("find_by_department"):
                return httpx.Response(400, json={"code": 99991672, "msg": "synthetic-private-body"})
            return httpx.Response(200, json={"code": 0, "data": data})
        with self.assertRaises(AppError) as caught:
            await self.fetch(change)
        self.assertEqual(caught.exception.code, "feishu_permission_denied")
        self.assertNotIn("synthetic-private-body", str(caught.exception))

    async def test_repeated_page_token_is_rejected(self):
        def change(request, data):
            if request.url.path.endswith("scopes"):
                data.update(has_more=True, page_token="repeated")
            return httpx.Response(200, json={"code": 0, "data": data})
        with self.assertRaises(AppError) as caught:
            await self.fetch(change)
        self.assertEqual(caught.exception.code, "invalid_feishu_directory")

    async def test_group_scope_is_explicitly_rejected(self):
        def change(request, data):
            if request.url.path.endswith("scopes"):
                data["group_ids"] = ["synthetic-group"]
            return httpx.Response(200, json={"code": 0, "data": data})
        with self.assertRaises(AppError) as caught:
            await self.fetch(change)
        self.assertEqual(caught.exception.code, "feishu_group_scope_unsupported")

    async def test_missing_employee_status_is_not_treated_as_active(self):
        def change(request, data):
            if data.get("items") and "open_id" in data["items"][0]:
                data["items"][0]["status"].pop("is_frozen")
            return httpx.Response(200, json={"code": 0, "data": data})
        with self.assertRaises(ValidationError):
            await self.fetch(change)

    async def test_external_identifier_cannot_modify_request_path(self):
        def change(request, data):
            if request.url.path.endswith("scopes"):
                data["department_ids"] = ["od-unsafe?other=1"]
            return httpx.Response(200, json={"code": 0, "data": data})
        with self.assertRaises(ValueError):
            await self.fetch(change)

    async def test_inactive_employee_does_not_require_access_to_former_department(self):
        def change(request, data):
            if data.get("items") and "open_id" in data["items"][0]:
                data["items"][0] = employee(departments=["od-deleted"], is_resigned=True)
            return httpx.Response(200, json={"code": 0, "data": data})
        result = await self.fetch(change)
        self.assertTrue(result.users["ou_one"].status.is_resigned)
        self.assertFalse(any(request.url.path.endswith("od-deleted") for request in self.requests))

    async def test_cyclic_departments_are_rejected(self):
        def change(request, data):
            if request.url.path.endswith("od-parent"):
                data["department"]["parent_department_id"] = "od-child"
            return httpx.Response(200, json={"code": 0, "data": data})
        with self.assertRaisesRegex(ValueError, "cyclic_departments"):
            await self.fetch(change)


    async def test_individually_scoped_unactivated_employee_resolves_department(self):
        def change(request, data):
            if request.url.path.endswith("scopes"):
                data = dict(department_ids=[], user_ids=["ou_one"], group_ids=[], has_more=False)
            elif request.url.path.endswith("users/ou_one"):
                data = dict(user=employee(is_activated=False))
            return httpx.Response(200, json={"code": 0, "data": data})
        snapshot = await self.fetch(change)
        self.assertFalse(snapshot.users["ou_one"].status.is_activated)
        self.assertIn("od-child", snapshot.departments)
