"""Skill生命周期与权限验收，真实隔离MySQL及受限账号，外部服务使用替身"""

from unittest.mock import AsyncMock

from test_model_access import AccessMySQLFixture
from blm_ai_platform.mcp_gateway.models import builtin_tool_config
from blm_ai_platform.platform_gateway import skills
from blm_ai_platform.platform_gateway.skill_models import skill, skill_audit, skill_role, skill_version


class SkillMySQLTests(AccessMySQLFixture):
    fixture_permissions = {4: ["model:publish", "budget:manage", "skill:read", "skill:edit",
        "skill:publish", "log:metadata:read"]}
    async def asyncSetUp(self):
        await super().asyncSetUp()
        async with self.root_engine.begin() as connection:
            for table in (skill_audit, skill_role, skill_version, skill):
                await connection.execute(table.delete())
            await connection.execute(builtin_tool_config.update().where(builtin_tool_config.c.name == "list_owners")
                .values(enabled=1))
        self.app.include_router(skills.router)
        self.identity.people[201].permissions = ["skill:read"]
        self.identity.business_mcp = AsyncMock(return_value=dict(tools=[dict(
            name="query_fixture", title="合成查询", annotations=dict(readOnlyHint=True))]))

    def content(self):
        return dict(code="fixture-skill", name="测试查询", description="查询合成资料",
            instructions="只根据工具结果回答", example="查询示例", tools=[])

    async def create_skill(self):
        result = self.accept(await self.request("POST", "/skills", 101, self.content()), 201)
        return result["id"]

    async def info(self, identifier):
        return self.accept(await self.request("GET", f"/skills/{identifier}", 101))

    async def action(self, identifier, action, **values):
        item = await self.info(identifier)
        return self.accept(await self.request("POST",
            f"/skills/{identifier}/{action}", 101, dict(version=item["version"], **values)))

    async def test_publish_now_pending_and_filtered_audit(self):
        self.identity.people[201].permissions.append("skill:edit")
        self.accept(await self.request("POST", "/skills?publish_now=true", 201, self.content()), 403)
        identifier = self.accept(await self.request("POST", "/skills?publish_now=true", 101, self.content()), 201)["id"]
        item = self.accept(await self.request("GET", "/skills", 101))["items"][0]
        self.assertFalse(item["pending"])
        body = dict(self.content(), version=item["version"])
        self.accept(await self.request("PUT", f"/skills/{identifier}?publish_now=true", 101, body), 409)
        body["name"] = "更新查询"
        self.accept(await self.request("PUT", f"/skills/{identifier}", 101, body))
        self.assertTrue(self.accept(await self.request("GET", "/skills", 101))["items"][0]["pending"])
        body["version"] += 1
        self.accept(await self.request("PUT", f"/skills/{identifier}?publish_now=true", 101, body))
        self.accept(await self.request("GET", "/skills/audits", 201), 403)
        logs = self.accept(await self.request("GET", "/skills/audits?action=skill:publish&query=更新", 101))
        self.assertEqual(logs["total"], 2)
        self.assertEqual(logs["items"][0]["skill_name"], body["name"])

    async def test_full_lifecycle_module_visibility_version_isolation_and_logs(self):
        identifier = await self.create_skill()
        self.assertEqual(self.accept(await self.request("GET", "/skills/available"))["total"], 0)
        await self.action(identifier, "publish")
        self.accept(await self.request("GET", f"/skills/available/{identifier}"), 403)
        self.identity.people[201].resource_access.append(dict(resource_type="skill", resource_id=identifier,
            action="use", environment=1))
        first = self.accept(await self.request("GET", f"/skills/available/{identifier}"))
        self.assertEqual(first["version"], 1)
        self.assertEqual(self.accept(await self.request("GET", "/skills/available"))["total"], 1)
        self.accept(await self.request("GET", f"/skills/available/{identifier}", 203), 403)
        draft = await self.info(identifier)
        content = self.content()
        content["instructions"] = "更新后的指引"
        self.accept(await self.request("PUT", f"/skills/{identifier}", 101, dict(**content, version=draft["version"])))
        self.assertEqual(self.accept(await self.request("GET", f"/skills/available/{identifier}")), first)
        await self.action(identifier, "publish")
        current = self.accept(await self.request("GET", f"/skills/available/{identifier}"))
        self.assertEqual(current["version"], 2)
        self.assertEqual(first["instructions"], "只根据工具结果回答")
        versions = self.accept(await self.request("GET", f"/skills/{identifier}/versions", 101))
        self.assertEqual([item["version"] for item in versions["items"]], [2, 1])
        await self.action(identifier, "disable")
        self.accept(await self.request("GET", f"/skills/available/{identifier}"), 403)
        self.assertEqual(self.accept(await self.request("GET", "/skills/available"))["total"], 0)
        logs = self.accept(await self.request("GET", f"/skills/{identifier}/audits", 101))
        self.assertEqual(logs["total"], 5)
        edit = next(item for item in logs["items"] if item["action"] == "skill:edit")
        self.assertEqual(edit["details"]["changes"]["instructions"],
            dict(before="只根据工具结果回答", after="更新后的指引"))

    async def test_employee_without_skill_capability_cannot_manage_or_read_admin_details(self):
        identifier = await self.create_skill()
        for method, suffix, body in [("GET", "", None), ("GET", f"/{identifier}", None),
            ("GET", "/options", None), ("GET", f"/{identifier}/audits", None),
            ("GET", f"/{identifier}/versions", None), ("POST", "", self.content()),
            ("POST", f"/{identifier}/publish", dict(version=0)),
            ("POST", f"/{identifier}/disable", dict(version=0))]:
            with self.subTest(method=method, suffix=suffix):
                self.accept(await self.request(method, "/skills" + suffix, 203, body), 403)

    async def test_invalid_content_and_duplicate_code_are_rejected(self):
        for changes in (dict(name=" "), dict(instructions=""), dict(tools=["q", "q"]), dict(code="Bad/Code")):
            body = self.content()
            body.update(changes)
            self.accept(await self.request("POST", "/skills", 101, body), 422)
        await self.create_skill()
        self.accept(await self.request("POST", "/skills", 101, self.content()), 409)

    async def test_stale_revision_and_code_change_rejected_without_extra_version(self):
        identifier = await self.create_skill()
        await self.action(identifier, "publish")
        self.accept(await self.request("POST", f"/skills/{identifier}/publish", 101, dict(version=0)), 409)
        item = await self.info(identifier)
        body = self.content()
        body["code"] = "changed-code"
        self.accept(await self.request("PUT", f"/skills/{identifier}", 101, dict(**body, version=item["version"])), 422)
        self.assertEqual(self.accept(await self.request("GET", f"/skills/{identifier}/versions", 101))["total"], 1)

    async def test_module_read_revocation_and_regrant_preserve_published_version(self):
        identifier = await self.create_skill()
        await self.action(identifier, "publish")
        self.accept(await self.request("GET", f"/skills/available/{identifier}"), 403)
        self.identity.people[201].resource_access.append(dict(resource_type="skill", resource_id=identifier,
            action="use", environment=1))
        first = self.accept(await self.request("GET", f"/skills/available/{identifier}"))
        self.identity.people[201].permissions = []
        self.accept(await self.request("GET", f"/skills/available/{identifier}"), 403)
        self.accept(await self.request("GET", f"/skills/available/{identifier}", 101))
        self.identity.people[201].permissions = ["skill:read"]
        self.assertEqual(self.accept(await self.request("GET", f"/skills/available/{identifier}")), first)
        self.accept(await self.request("PUT", f"/skills/{identifier}/roles", 101,
            dict(version=1, role_ids=["1"])), 404)

    async def test_detail_returns_only_linked_tool_titles_on_request(self):
        body = dict(self.content(), tools=["list_owners"])
        ident = self.accept(await self.request("POST", "/skills?publish_now=true", 101, body), 201)["id"]
        self.assertNotIn("linked_tools", await self.info(ident))
        for path in (f"/skills/{ident}", f"/skills/available/{ident}"):
            tools = self.accept(await self.request("GET", path + "?references=true", 101))["linked_tools"]
            self.assertEqual([tool["name"] for tool in tools], ["list_owners"])
            self.assertNotEqual(tools[0]["title"], "list_owners")

    async def test_unavailable_database_tools_rejected(self):
        body = self.content()
        body["code"], body["tools"] = "restricted", ["missing_tool"]
        self.accept(await self.request("POST", "/skills", 101, body), 409)
        body["tools"] = ["list_owners"]
        restricted = self.accept(await self.request("POST", "/skills", 101, body), 201)["id"]
        await self.modify(builtin_tool_config.update().where(builtin_tool_config.c.name == "list_owners")
            .values(enabled=0))
        self.accept(await self.request("POST", f"/skills/{restricted}/publish", 101, dict(version=0)), 409)

    async def test_inherit_mode_and_roles_options_do_not_require_mcp(self):
        self.identity.business_mcp.side_effect = RuntimeError("合成MCP离线")
        identifier = await self.create_skill()
        await self.action(identifier, "publish")
        self.accept(await self.request("GET", "/skills/options?include_tools=false", 101))
        self.identity.business_mcp.assert_not_awaited()

    async def test_search_pagination_and_tenant_isolation(self):
        for index in range(21):
            body = self.content()
            body["code"], body["name"] = f"page-{index}", f"分页{index:02}"
            self.accept(await self.request("POST", "/skills", 101, body), 201)
        first = self.accept(await self.request("GET", "/skills?query=分页&page=1", 101))
        second = self.accept(await self.request("GET", "/skills?query=分页&page=2", 101))
        third = self.accept(await self.request("GET", "/skills?query=分页&page=3", 101))
        self.assertEqual((first["total"], len(first["items"]), len(second["items"]), len(third["items"])), (21, 10, 10, 1))
        self.assertEqual(len({item["id"] for page in (first, second, third) for item in page["items"]}), 21)
        self.assertFalse({item["id"] for item in first["items"]} & {item["id"] for item in second["items"]})
        identifier = second["items"][0]["id"]
        await self.modify(skill.update().where(skill.c.id == int(identifier)).values(tenant_id=99))
        self.accept(await self.request("GET", f"/skills/{identifier}", 101), 404)
        self.accept(await self.request("GET", f"/skills/{identifier}", None), 401)
