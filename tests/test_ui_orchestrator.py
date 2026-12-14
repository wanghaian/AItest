"""UI 编排器测试

使用 mock LLM 客户端和 mock DOMExtractor 测试核心编排逻辑。
"""

import asyncio
import json
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from aitest.generator.ui_orchestrator import UIOrchestrator
from aitest.models.ui_schema import (
    ElementType,
    SelectorStrategy,
    UIElement,
    UIFormInfo,
    UIGenerationRequest,
    UIPageSnapshot,
    UITestCaseSpec,
    UITestCategory,
    UITestPlan,
)


# ── 辅助工厂 ──────────────────────────────────────────────

def _make_snapshot() -> UIPageSnapshot:
    """创建测试用页面快照"""
    return UIPageSnapshot(
        url="https://example.com",
        title="Example Page",
        elements=[
            UIElement(
                tag="button", element_type=ElementType.BUTTON, text="Submit",
                selectors=[SelectorStrategy(method="css", value="#submit", confidence=0.8)],
                attributes={"id": "submit"},
            ),
            UIElement(
                tag="input", element_type=ElementType.INPUT,
                attributes={"name": "email", "type": "email"},
                selectors=[SelectorStrategy(method="css", value='input[name="email"]', confidence=0.7)],
            ),
        ],
        forms=[UIFormInfo(
            action="/submit",
            method="POST",
            fields=[UIElement(tag="input", attributes={"name": "email"})],
            submit_button=UIElement(tag="button", text="Submit"),
        )],
        navigation_links=[
            UIElement(tag="a", element_type=ElementType.LINK, text="About",
                      attributes={"href": "/about"}),
        ],
        page_text_summary="Welcome to the example page",
    )


VALID_UI_TEST_CODE = '''"""Example Page UI tests"""

from playwright.sync_api import Page, expect


def test_page_loads(page: Page, base_url: str):
    """Verify page loads"""
    page.goto(base_url)
    expect(page).to_have_title("Example Page")


def test_form_submit(page: Page, base_url: str):
    """Test form submission"""
    page.goto(base_url)
    page.locator('input[name="email"]').fill("test@example.com")
    page.locator("#submit").click()
    expect(page.locator(".success")).to_be_visible()
'''

VALID_CONFTEST_CODE = '''"""Playwright conftest.py"""

import os
import pytest
from playwright.sync_api import sync_playwright


@pytest.fixture(scope="session")
def base_url():
    return os.environ.get("UI_BASE_URL", "https://example.com")


@pytest.fixture(scope="session")
def browser():
    with sync_playwright() as p:
        b = p.chromium.launch(headless=True)
        yield b
        b.close()


@pytest.fixture
def page(browser):
    context = browser.new_context()
    p = context.new_page()
    yield p
    p.close()
    context.close()
'''


LLM_ANALYSIS_RESPONSE = {
    "test_cases": [
        {
            "name": "test_page_loads",
            "description": "Verify page loads successfully",
            "category": "visibility",
            "steps": ["Navigate to page URL"],
            "target_elements": ["page title"],
            "assertions": ["Page should have title"],
        },
        {
            "name": "test_form_submit",
            "description": "Test form submission",
            "category": "form_submit",
            "steps": ["Fill email", "Click submit"],
            "target_elements": ["email input", "submit button"],
            "assertions": ["Success message visible"],
        },
    ]
}


class TestUIOrchestrator:
    """测试 UI 编排器核心逻辑"""

    def _make_orchestrator(self) -> UIOrchestrator:
        """创建带 mock LLM 的编排器"""
        orch = UIOrchestrator.__new__(UIOrchestrator)
        orch.llm = AsyncMock()
        orch.validator = MagicMock()
        orch.scorer = MagicMock()
        return orch

    # ── 分析阶段 ──────────────────────────────────────────

    @pytest.mark.asyncio
    async def test_analyze_page_success(self):
        """LLM 分析成功返回测试计划"""
        orch = self._make_orchestrator()
        orch.llm.chat_json = AsyncMock(return_value=LLM_ANALYSIS_RESPONSE)

        snapshot = _make_snapshot()
        plan = await orch._analyze_page(snapshot)

        assert plan.page_url == "https://example.com"
        assert plan.total_cases == 2
        assert plan.test_cases[0].name == "test_page_loads"
        assert plan.test_cases[1].category == UITestCategory.FORM_SUBMIT

    @pytest.mark.asyncio
    async def test_analyze_page_llm_failure(self):
        """LLM 失败时返回后备计划"""
        orch = self._make_orchestrator()
        orch.llm.chat_json = AsyncMock(side_effect=Exception("API error"))

        snapshot = _make_snapshot()
        plan = await orch._analyze_page(snapshot)

        # 后备计划至少有 1 个测试
        assert plan.total_cases >= 1
        assert plan.page_url == "https://example.com"

    @pytest.mark.asyncio
    async def test_analyze_page_invalid_category(self):
        """无效的 category 值被替换为 interaction"""
        orch = self._make_orchestrator()
        orch.llm.chat_json = AsyncMock(return_value={
            "test_cases": [{
                "name": "test_x",
                "description": "X",
                "category": "invalid_category",
                "steps": [],
                "assertions": [],
            }]
        })

        snapshot = _make_snapshot()
        plan = await orch._analyze_page(snapshot)
        assert plan.total_cases == 1
        assert plan.test_cases[0].category == UITestCategory.INTERACTION

    # ── 代码生成阶段 ──────────────────────────────────────

    @pytest.mark.asyncio
    async def test_generate_tests_success(self):
        """成功生成测试代码"""
        orch = self._make_orchestrator()
        orch.llm.chat = AsyncMock(return_value=VALID_UI_TEST_CODE)
        orch.validator.validate = MagicMock(return_value=(True, ""))
        orch.validator.count_test_functions = MagicMock(return_value=2)

        plan = UITestPlan(
            page_url="https://example.com",
            page_title="Example Page",
            test_cases=[
                UITestCaseSpec(name="test_a", description="A"),
                UITestCaseSpec(name="test_b", description="B"),
            ],
        )
        snapshot = _make_snapshot()

        result = await orch._generate_tests(plan, snapshot)
        assert result.test_count == 2
        assert result.syntax_valid is True
        assert result.filename.startswith("test_ui_")

    @pytest.mark.asyncio
    async def test_generate_tests_empty_response(self):
        """LLM 返回空内容时使用后备模板"""
        orch = self._make_orchestrator()
        orch.llm.chat = AsyncMock(return_value="")

        plan = UITestPlan(
            page_url="https://example.com",
            page_title="Test",
            test_cases=[UITestCaseSpec(name="test_x", description="X")],
        )
        snapshot = _make_snapshot()

        with patch("aitest.generator.ui_orchestrator.extract_python_code", return_value=""):
            result = await orch._generate_tests(plan, snapshot)

        assert result.test_count >= 1
        assert "placeholder" in result.filename.lower() or result.syntax_valid

    @pytest.mark.asyncio
    async def test_generate_conftest_success(self):
        """成功生成 conftest.py"""
        orch = self._make_orchestrator()
        orch.llm.chat = AsyncMock(return_value=VALID_CONFTEST_CODE)
        orch.validator.validate = MagicMock(return_value=(True, ""))

        with patch("aitest.generator.ui_orchestrator.extract_python_code",
                    return_value=VALID_CONFTEST_CODE):
            code = await orch._generate_conftest("https://example.com")

        assert "playwright" in code.lower() or "fixture" in code.lower()

    @pytest.mark.asyncio
    async def test_generate_conftest_failure(self):
        """conftest 生成失败时使用后备方案"""
        orch = self._make_orchestrator()
        orch.llm.chat = AsyncMock(side_effect=Exception("API error"))

        code = await orch._generate_conftest("https://example.com")
        assert "playwright" in code.lower()
        assert "resilient_locator" in code

    # ── 文件名生成 ────────────────────────────────────────

    def test_make_filename_basic(self):
        name = UIOrchestrator._make_filename("https://example.com/login")
        assert name.startswith("test_ui_")
        assert name.endswith(".py")
        assert "login" in name

    def test_make_filename_index(self):
        name = UIOrchestrator._make_filename("https://example.com/")
        assert "index" in name

    def test_make_filename_complex_path(self):
        name = UIOrchestrator._make_filename("https://app.example.com/dashboard/settings")
        assert name.startswith("test_ui_")
        assert "dashboard" in name or "settings" in name

    # ── 后备方案 ──────────────────────────────────────────

    def test_fallback_test_plan(self):
        """后备测试计划包含基本测试"""
        snapshot = _make_snapshot()
        plan = UIOrchestrator._fallback_test_plan(snapshot)
        assert plan.total_cases >= 1
        # 有表单时应包含表单测试
        assert plan.total_cases >= 2

    def test_fallback_test_plan_no_forms(self):
        """无表单时后备计划只有基本测试"""
        snapshot = UIPageSnapshot(url="https://example.com", title="Test")
        plan = UIOrchestrator._fallback_test_plan(snapshot)
        assert plan.total_cases == 1

    def test_fallback_test_file(self):
        """后备测试文件是有效 Python"""
        plan = UITestPlan(page_url="https://example.com", page_title="Test")
        f = UIOrchestrator._fallback_test_file(plan)
        assert f.syntax_valid is True
        assert f.test_count >= 1

    def test_fallback_conftest(self):
        """后备 conftest 是有效 Python"""
        code = UIOrchestrator._fallback_conftest("https://example.com")
        import ast
        ast.parse(code)  # 不应抛异常
        assert "resilient_locator" in code
        assert "playwright" in code

    # ── 质量评分 ──────────────────────────────────────────

    def test_compute_quality(self):
        """质量评分计算"""
        from aitest.models.generation import FileQualityScore, GeneratedFile, GenerationResult
        orch = self._make_orchestrator()
        orch.scorer.score = MagicMock(return_value={
            "syntax_valid": True,
            "has_playwright_imports": True,
            "has_page_navigation": True,
            "has_element_interaction": True,
            "has_assertions": True,
            "score": 5,
            "usable": True,
        })

        result = GenerationResult(
            files=[GeneratedFile(
                filename="test_ui.py",
                content=VALID_UI_TEST_CODE,
                test_count=2,
                syntax_valid=True,
            )]
        )
        orch._compute_quality(result)

        assert len(result.quality_scores) == 1
        assert result.usable_rate == 1.0
        assert result.gate_pass is True
