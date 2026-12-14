"""Orchestrator 编排器测试

使用 mock LLM 客户端测试核心编排逻辑。
"""

import asyncio
import json
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from aitest.generator.orchestrator import Orchestrator
from aitest.models.api_schema import (
    APIDocument,
    AuthType,
    EndpointInfo,
    FieldSchema,
    FieldType,
    HTTPMethod,
    ParameterInfo,
    ParameterLocation,
)
from aitest.models.generation import GeneratedFile, GenerationRequest, GenerationResult
from aitest.models.test_spec import EndpointTestPlan, TestCaseSpec, TestCategory


# ── 辅助工厂 ──────────────────────────────────────────────


def _make_api_doc(endpoints: list[EndpointInfo] | None = None) -> APIDocument:
    """创建测试用 API 文档"""
    if endpoints is None:
        endpoints = [
            EndpointInfo(
                path="/api/users",
                method=HTTPMethod.GET,
                summary="获取用户列表",
            ),
        ]
    return APIDocument(
        title="Test API",
        version="1.0",
        base_url="http://localhost:8080",
        auth_type=AuthType.BEARER,
        endpoints=endpoints,
    )


def _make_ep_plan(
    path: str = "/api/users",
    method: str = "GET",
    cases: list[TestCaseSpec] | None = None,
) -> EndpointTestPlan:
    if cases is None:
        cases = [
            TestCaseSpec(
                name="test_get_users_success",
                description="正常获取用户列表",
                category=TestCategory.HAPPY_PATH,
                method="GET",
                path="/api/users",
                expected_status=200,
            ),
        ]
    return EndpointTestPlan(
        endpoint_path=path,
        endpoint_method=method,
        test_cases=cases,
    )


VALID_TEST_CODE = '''"""Tests for GET /api/users"""

import httpx
import pytest


def test_get_users_success(client: httpx.Client, base_url: str, auth_headers: dict):
    response = client.get(f"{base_url}/api/users", headers=auth_headers)
    assert response.status_code == 200
    data = response.json()
    assert isinstance(data, list)
'''


# ── _make_filename 测试 ──────────────────────────────────


class TestMakeFilename:
    def test_simple_path(self):
        assert Orchestrator._make_filename("/users", "GET") == "test_users_get.py"

    def test_nested_path(self):
        assert (
            Orchestrator._make_filename("/flights/{id}/seats", "GET")
            == "test_flights_id_seats_get.py"
        )

    def test_strips_api_prefix(self):
        assert Orchestrator._make_filename("/api/v1/users", "POST") == "test_users_post.py"

    def test_strips_v2_prefix(self):
        assert Orchestrator._make_filename("/v2/items", "PUT") == "test_items_put.py"

    def test_dashes_to_underscores(self):
        assert (
            Orchestrator._make_filename("/user-profiles", "DELETE")
            == "test_user_profiles_delete.py"
        )

    def test_method_lowercase(self):
        assert Orchestrator._make_filename("/items", "PATCH") == "test_items_patch.py"


# ── _fallback_conftest 测试 ──────────────────────────────


class TestFallbackConftest:
    def test_contains_fixtures(self):
        code = Orchestrator._fallback_conftest("http://example.com")
        assert "base_url" in code
        assert "auth_headers" in code
        assert "client" in code
        assert "http://example.com" in code

    def test_syntax_valid(self):
        import ast

        code = Orchestrator._fallback_conftest("http://localhost:8080")
        ast.parse(code)  # 不应抛异常

    def test_has_imports(self):
        code = Orchestrator._fallback_conftest("http://localhost")
        assert "import httpx" in code
        assert "import pytest" in code


# ── _fallback_test 测试 ──────────────────────────────────


class TestFallbackTest:
    def test_contains_placeholder(self):
        ep_plan = _make_ep_plan()
        code = Orchestrator._fallback_test(ep_plan)
        assert "placeholder" in code.lower()
        assert "def test_" in code

    def test_syntax_valid(self):
        import ast

        ep_plan = _make_ep_plan("/api/items/{id}", "POST")
        code = Orchestrator._fallback_test(ep_plan)
        ast.parse(code)

    def test_uses_correct_method(self):
        ep_plan = _make_ep_plan(method="DELETE")
        code = Orchestrator._fallback_test(ep_plan)
        assert "client.delete" in code


# ── _analyze_endpoint 测试 (mock LLM) ───────────────────


class TestAnalyzeEndpoint:
    @pytest.fixture
    def orchestrator(self):
        with patch("aitest.generator.orchestrator.get_llm_client") as mock_get:
            mock_llm = AsyncMock()
            mock_get.return_value = mock_llm
            orch = Orchestrator()
            orch.llm = mock_llm
            return orch

    def test_parses_llm_response(self, orchestrator):
        orchestrator.llm.chat_json = AsyncMock(
            return_value={
                "test_cases": [
                    {
                        "name": "test_get_ok",
                        "description": "正常获取",
                        "category": "happy_path",
                        "method": "GET",
                        "path": "/users",
                        "expected_status": 200,
                    }
                ]
            }
        )
        api_doc = _make_api_doc()
        ep = api_doc.endpoints[0]

        result = asyncio.run(orchestrator._analyze_endpoint(ep, api_doc))

        assert isinstance(result, EndpointTestPlan)
        assert len(result.test_cases) == 1
        assert result.test_cases[0].name == "test_get_ok"

    def test_skips_invalid_test_cases(self, orchestrator):
        """LLM 返回部分无效数据时应跳过"""
        orchestrator.llm.chat_json = AsyncMock(
            return_value={
                "test_cases": [
                    {"name": "valid", "description": "ok", "method": "GET", "path": "/x"},
                    {"invalid_field_only": True},  # 缺少必填字段
                ]
            }
        )
        api_doc = _make_api_doc()
        ep = api_doc.endpoints[0]

        result = asyncio.run(orchestrator._analyze_endpoint(ep, api_doc))
        assert len(result.test_cases) == 1

    def test_handles_empty_test_cases(self, orchestrator):
        orchestrator.llm.chat_json = AsyncMock(return_value={"test_cases": []})
        api_doc = _make_api_doc()
        ep = api_doc.endpoints[0]

        result = asyncio.run(orchestrator._analyze_endpoint(ep, api_doc))
        assert result.case_count == 0


# ── _generate_endpoint_tests 测试 (mock LLM) ────────────


class TestGenerateEndpointTests:
    @pytest.fixture
    def orchestrator(self):
        with patch("aitest.generator.orchestrator.get_llm_client") as mock_get:
            mock_llm = AsyncMock()
            mock_get.return_value = mock_llm
            orch = Orchestrator()
            orch.llm = mock_llm
            return orch

    def test_generates_valid_file(self, orchestrator):
        orchestrator.llm.chat = AsyncMock(return_value=VALID_TEST_CODE)
        ep_plan = _make_ep_plan()

        result = asyncio.run(
            orchestrator._generate_endpoint_tests(ep_plan, "http://localhost")
        )

        assert isinstance(result, GeneratedFile)
        assert result.syntax_valid
        assert result.test_count >= 1
        assert result.filename.endswith(".py")

    def test_fallback_on_empty_response(self, orchestrator):
        orchestrator.llm.chat = AsyncMock(return_value="")
        ep_plan = _make_ep_plan()

        result = asyncio.run(
            orchestrator._generate_endpoint_tests(ep_plan, "http://localhost")
        )

        assert result.test_count >= 1
        assert "placeholder" in result.content.lower()

    def test_attempts_fix_on_syntax_error(self, orchestrator):
        bad_code = "def test_bad(\n  syntax error here"
        orchestrator.llm.chat = AsyncMock(
            side_effect=[bad_code, VALID_TEST_CODE]
        )
        ep_plan = _make_ep_plan()

        result = asyncio.run(
            orchestrator._generate_endpoint_tests(ep_plan, "http://localhost")
        )

        # 应该调用了两次 chat（一次生成 + 一次修复）
        assert orchestrator.llm.chat.call_count == 2


# ── _fix_code 测试 ───────────────────────────────────────


class TestFixCode:
    @pytest.fixture
    def orchestrator(self):
        with patch("aitest.generator.orchestrator.get_llm_client") as mock_get:
            mock_llm = AsyncMock()
            mock_get.return_value = mock_llm
            orch = Orchestrator()
            orch.llm = mock_llm
            return orch

    def test_fix_succeeds(self, orchestrator):
        orchestrator.llm.chat = AsyncMock(return_value=VALID_TEST_CODE)

        result = asyncio.run(
            orchestrator._fix_code("bad code", "SyntaxError: invalid syntax")
        )

        assert "def test_" in result

    def test_fix_exhausted_returns_original(self, orchestrator):
        """修复重试耗尽后返回最后一次尝试的代码"""
        orchestrator.llm.chat = AsyncMock(return_value="still bad code {{{")

        result = asyncio.run(
            orchestrator._fix_code("bad code", "SyntaxError")
        )
        # 应该返回（可能仍然坏的）代码而不是抛异常
        assert isinstance(result, str)

    def test_fix_handles_llm_exception(self, orchestrator):
        orchestrator.llm.chat = AsyncMock(side_effect=Exception("LLM down"))

        result = asyncio.run(
            orchestrator._fix_code("bad code", "SyntaxError")
        )
        assert result == "bad code"


# ── _compute_quality 测试 ─────────────────────────────────


class TestComputeQuality:
    @pytest.fixture
    def orchestrator(self):
        with patch("aitest.generator.orchestrator.get_llm_client") as mock_get:
            mock_get.return_value = AsyncMock()
            return Orchestrator()

    def test_scores_valid_file(self, orchestrator):
        result = GenerationResult(
            files=[
                GeneratedFile(
                    filename="test_users_get.py",
                    content=VALID_TEST_CODE,
                    endpoint_path="/api/users",
                    test_count=1,
                    syntax_valid=True,
                )
            ]
        )
        orchestrator._compute_quality(result)
        assert len(result.quality_scores) == 1
        assert result.quality_scores[0].usable is True
        assert result.gate_pass is True
        assert result.usable_rate >= 0.7

    def test_scores_empty_file(self, orchestrator):
        result = GenerationResult(
            files=[
                GeneratedFile(
                    filename="test_empty.py",
                    content="# empty",
                    endpoint_path="/empty",
                    test_count=0,
                    syntax_valid=True,
                )
            ]
        )
        orchestrator._compute_quality(result)
        assert result.quality_scores[0].usable is False
        assert result.gate_pass is False
