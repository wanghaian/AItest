"""PRDOrchestrator 编排器测试

使用 mock LLM 和 mock DOMExtractor 测试 3 阶段流水线。
"""

import asyncio
import json
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from aitest.generator.prd_orchestrator import PRDOrchestrator
from aitest.models.prd_schema import (
    FlowScenarioSpec,
    FlowStepSpec,
    PRDAnalysisResult,
    PRDFeature,
    PRDGenerationRequest,
    ResolvedFlowScenario,
    ResolvedFlowStep,
)
from aitest.models.ui_schema import (
    ElementType,
    SelectorStrategy,
    UIElement,
    UIPageSnapshot,
)


# ── Mock 数据 ──────────────────────────────────────────

LLM_ANALYSIS_RESPONSE = {
    "features": [
        {
            "name": "商品搜索",
            "description": "用户可以搜索商品",
            "user_stories": ["作为用户，我想搜索商品"],
            "acceptance_criteria": ["搜索结果应显示匹配商品"],
        }
    ],
    "test_scenarios": [
        {
            "name": "test_search_product",
            "description": "搜索商品流程",
            "priority": "high",
            "preconditions": [],
            "steps": [
                {"page_hint": "/", "action": "在搜索框输入'手机'", "expected": "显示搜索建议"},
                {"page_hint": "/search", "action": "点击第一个结果", "expected": "跳转到详情页"},
            ],
        }
    ],
    "discovered_pages": ["/", "/search", "/product"],
}

LLM_MAP_RESPONSE = {
    "resolved_steps": [
        {
            "page_url": "http://localhost:3000/",
            "action": "在搜索框输入'手机'",
            "expected": "显示搜索建议",
            "target_selector": "#search-input",
            "fallback_selectors": ['input[name="q"]'],
            "input_value": "手机",
        },
        {
            "page_url": "http://localhost:3000/search",
            "action": "点击第一个结果",
            "expected": "跳转到详情页",
            "target_selector": ".result-item:first-child",
            "fallback_selectors": [],
            "input_value": "",
        },
    ]
}

VALID_FLOW_CODE = '''\
"""搜索商品流程测试"""

from playwright.sync_api import Page, expect


def test_search_product(page: Page, base_url: str):
    """搜索商品流程"""
    page.goto(base_url)
    page.wait_for_load_state("networkidle")
    page.locator("#search-input").fill("手机")
    page.locator('button:has-text("搜索")').click()
    page.wait_for_load_state("networkidle")
    expect(page.locator(".result-item").first).to_be_visible()
    page.locator(".result-item").first.click()
    page.wait_for_load_state("networkidle")
'''


def _make_snapshot(url: str = "http://localhost:3000/") -> UIPageSnapshot:
    """创建测试用页面快照"""
    return UIPageSnapshot(
        url=url,
        title="Test Page",
        elements=[
            UIElement(
                tag="input", element_type=ElementType.INPUT,
                attributes={"id": "search-input", "name": "q"},
                selectors=[SelectorStrategy(
                    method="css", value="#search-input", confidence=0.8
                )],
            ),
            UIElement(
                tag="button", element_type=ElementType.BUTTON, text="搜索",
                selectors=[SelectorStrategy(
                    method="css", value='button:has-text("搜索")', confidence=0.5
                )],
            ),
        ],
        forms=[],
        navigation_links=[],
        page_text_summary="测试页面",
    )


def _make_orchestrator() -> PRDOrchestrator:
    """创建带 mock 的 PRDOrchestrator"""
    orch = PRDOrchestrator.__new__(PRDOrchestrator)
    orch.llm = AsyncMock()
    orch.validator = MagicMock()
    orch.scorer = MagicMock()
    import asyncio
    orch._semaphore = asyncio.Semaphore(4)

    # 默认行为
    orch.validator.validate.return_value = (True, "")
    orch.validator.count_test_functions.return_value = 1
    orch.validator.build_fix_prompt.return_value = "Fix this"
    orch.scorer.score.return_value = {
        "syntax_valid": True,
        "has_playwright_imports": True,
        "has_page_navigation": True,
        "has_element_interaction": True,
        "has_assertions": True,
        "score": 5,
        "usable": True,
    }

    return orch


# ── Phase 1: 分析测试 ──────────────────────────────────


class TestAnalyzePRD:
    def test_analyze_success(self):
        orch = _make_orchestrator()
        orch.llm.chat_json = AsyncMock(return_value=LLM_ANALYSIS_RESPONSE)

        result = asyncio.run(orch._analyze_prd("PRD 内容", "http://localhost:3000"))

        assert len(result.features) == 1
        assert result.total_scenarios == 1
        assert result.total_steps == 2
        assert len(result.discovered_pages) == 3

    def test_analyze_llm_error(self):
        orch = _make_orchestrator()
        orch.llm.chat_json = AsyncMock(side_effect=Exception("API error"))

        result = asyncio.run(orch._analyze_prd("PRD", "http://localhost"))

        assert result.total_scenarios == 0
        assert result.features == []

    def test_analyze_empty_response(self):
        orch = _make_orchestrator()
        orch.llm.chat_json = AsyncMock(return_value={})

        result = asyncio.run(orch._analyze_prd("PRD", "http://localhost"))

        assert result.total_scenarios == 0

    def test_analyze_invalid_scenario(self):
        """无效的场景数据应被跳过"""
        orch = _make_orchestrator()
        orch.llm.chat_json = AsyncMock(return_value={
            "features": [],
            "test_scenarios": [
                {"invalid": "data"},  # 缺少 name/description
                {
                    "name": "test_valid",
                    "description": "有效场景",
                    "steps": [{"page_hint": "/", "action": "操作"}],
                },
            ],
            "discovered_pages": [],
        })

        result = asyncio.run(orch._analyze_prd("PRD", "http://localhost"))

        assert result.total_scenarios == 1

    def test_analyze_invalid_step_skipped(self):
        """无效的步骤数据应被跳过"""
        orch = _make_orchestrator()
        orch.llm.chat_json = AsyncMock(return_value={
            "features": [],
            "test_scenarios": [
                {
                    "name": "test_flow",
                    "description": "流程",
                    "steps": [
                        {"invalid": "step"},  # 缺少 page_hint/action
                        {"page_hint": "/", "action": "有效步骤"},
                    ],
                },
            ],
            "discovered_pages": [],
        })

        result = asyncio.run(orch._analyze_prd("PRD", "http://localhost"))

        assert result.total_scenarios == 1
        assert result.total_steps == 1  # 只有有效步骤


# ── 页面收集测试 ──────────────────────────────────────


class TestCollectPages:
    def test_basic_collection(self):
        analysis = PRDAnalysisResult(
            discovered_pages=["/", "/search"],
            test_scenarios=[
                FlowScenarioSpec(
                    name="test_a", description="A",
                    steps=[FlowStepSpec(page_hint="/cart", action="操作")],
                ),
            ],
        )
        pages = PRDOrchestrator._collect_pages(analysis, "http://localhost:3000")

        assert len(pages) == 3
        assert "http://localhost:3000/" in pages
        assert "http://localhost:3000/search" in pages
        assert "http://localhost:3000/cart" in pages

    def test_skip_placeholder_paths(self):
        analysis = PRDAnalysisResult(
            discovered_pages=["/", "/product/{id}"],
        )
        pages = PRDOrchestrator._collect_pages(analysis, "http://localhost")

        # /product/{id} 应被跳过
        assert len(pages) == 1
        assert any("product" not in p for p in pages)

    def test_dedup(self):
        analysis = PRDAnalysisResult(
            discovered_pages=["/", "/"],
            test_scenarios=[
                FlowScenarioSpec(
                    name="test_a", description="A",
                    steps=[FlowStepSpec(page_hint="/", action="操作")],
                ),
            ],
        )
        pages = PRDOrchestrator._collect_pages(analysis, "http://localhost")
        assert len(pages) == 1

    def test_empty(self):
        analysis = PRDAnalysisResult()
        pages = PRDOrchestrator._collect_pages(analysis, "http://localhost")
        assert pages == []


# ── 元素映射测试 ──────────────────────────────────────


class TestMapScenarios:
    def test_map_single_success(self):
        orch = _make_orchestrator()
        orch.llm.chat_json = AsyncMock(return_value=LLM_MAP_RESPONSE)

        scenario = FlowScenarioSpec(
            name="test_search", description="搜索",
            steps=[
                FlowStepSpec(page_hint="/", action="搜索"),
                FlowStepSpec(page_hint="/search", action="点击"),
            ],
        )
        site_map = {
            "http://localhost:3000/": _make_snapshot("http://localhost:3000/"),
        }

        result = asyncio.run(orch._map_single_scenario(
            scenario, site_map, "http://localhost:3000"
        ))

        assert result.name == "test_search"
        assert len(result.steps) == 2
        assert result.steps[0].target_selector == "#search-input"

    def test_map_no_snapshots_uses_simple(self):
        """没有页面快照时使用简单映射"""
        orch = _make_orchestrator()

        scenario = FlowScenarioSpec(
            name="test_flow", description="流程",
            steps=[FlowStepSpec(page_hint="/page", action="操作")],
        )

        result = asyncio.run(orch._map_single_scenario(
            scenario, {}, "http://localhost:3000"
        ))

        assert result.name == "test_flow"
        assert result.steps[0].target_selector == ""  # 无选择器

    def test_map_llm_error_uses_simple(self):
        """LLM 映射失败时使用简单映射"""
        orch = _make_orchestrator()
        orch.llm.chat_json = AsyncMock(side_effect=Exception("API error"))

        scenario = FlowScenarioSpec(
            name="test_flow", description="流程",
            steps=[FlowStepSpec(page_hint="/", action="操作")],
        )
        site_map = {"http://localhost:3000/": _make_snapshot()}

        result = asyncio.run(orch._map_single_scenario(
            scenario, site_map, "http://localhost:3000"
        ))

        assert result.name == "test_flow"
        assert result.steps[0].target_selector == ""


# ── 代码生成测试 ──────────────────────────────────────


class TestGenerateFlowTests:
    def test_generate_success(self):
        orch = _make_orchestrator()
        orch.llm.chat = AsyncMock(return_value=VALID_FLOW_CODE)

        scenario = ResolvedFlowScenario(
            name="test_search_product", description="搜索商品",
            steps=[ResolvedFlowStep(
                page_url="http://localhost:3000/",
                action="搜索", target_selector="#search",
            )],
        )

        result = asyncio.run(orch._generate_flow_test(scenario, {}))

        assert result.filename == "test_flow_search_product.py"
        assert result.syntax_valid is True

    def test_generate_llm_error_fallback(self):
        orch = _make_orchestrator()
        orch.llm.chat = AsyncMock(side_effect=Exception("API error"))

        scenario = ResolvedFlowScenario(
            name="test_search", description="搜索",
            steps=[ResolvedFlowStep(
                page_url="http://localhost/", action="操作",
            )],
        )

        result = asyncio.run(orch._generate_flow_test(scenario, {}))

        assert "placeholder" in result.content.lower()

    def test_generate_empty_response_fallback(self):
        orch = _make_orchestrator()
        orch.llm.chat = AsyncMock(return_value="")

        scenario = ResolvedFlowScenario(
            name="test_flow", description="流程",
            steps=[ResolvedFlowStep(
                page_url="http://localhost/", action="操作",
            )],
        )

        result = asyncio.run(orch._generate_flow_test(scenario, {}))

        assert "placeholder" in result.content.lower()

    def test_generate_syntax_error_triggers_fix(self):
        orch = _make_orchestrator()
        orch.llm.chat = AsyncMock(return_value=VALID_FLOW_CODE)
        orch.validator.validate.side_effect = [
            (False, "SyntaxError"),  # 初次校验
            (True, ""),             # _fix_code 内部
            (True, ""),             # 最终校验
        ]

        scenario = ResolvedFlowScenario(
            name="test_flow", description="流程",
            steps=[ResolvedFlowStep(
                page_url="http://localhost/", action="操作",
            )],
        )

        result = asyncio.run(orch._generate_flow_test(scenario, {}))

        # LLM 被调用了至少 2 次（生成 + 修复）
        assert orch.llm.chat.call_count >= 2


# ── 完整流程测试 ──────────────────────────────────────


class TestRun:
    def test_run_dry_run(self, tmp_path):
        orch = _make_orchestrator()
        orch.llm.chat_json = AsyncMock(return_value=LLM_ANALYSIS_RESPONSE)

        prd = tmp_path / "prd.md"
        prd.write_text("# 需求\n\n用户可以搜索商品\n", encoding="utf-8")

        request = PRDGenerationRequest(
            input_file=prd,
            base_url="http://localhost:3000",
            output_dir=tmp_path / "output",
        )

        result = asyncio.run(orch.run(request, dry_run=True))

        assert result.success is True
        assert result.total_tests == 1
        # dry-run 不生成代码
        assert not (tmp_path / "output").exists()

    def test_run_file_not_found(self, tmp_path):
        orch = _make_orchestrator()

        request = PRDGenerationRequest(
            input_file=Path("nonexistent.md"),
            base_url="http://localhost",
            output_dir=tmp_path / "output",
        )

        result = asyncio.run(orch.run(request))

        assert result.success is False
        assert any("不存在" in e for e in result.errors)

    def test_run_no_scenarios(self, tmp_path):
        orch = _make_orchestrator()
        orch.llm.chat_json = AsyncMock(return_value={})

        prd = tmp_path / "prd.md"
        prd.write_text("空文档\n", encoding="utf-8")

        request = PRDGenerationRequest(
            input_file=prd,
            base_url="http://localhost",
            output_dir=tmp_path / "output",
        )

        result = asyncio.run(orch.run(request))

        assert result.success is False
        assert any("no test scenarios" in e.lower() for e in result.errors)

    @patch("aitest.generator.prd_orchestrator.DOMExtractor")
    def test_run_full_success(self, mock_extractor_cls, tmp_path):
        orch = _make_orchestrator()
        orch.llm.chat_json = AsyncMock(side_effect=[
            LLM_ANALYSIS_RESPONSE,  # Phase 1: 分析
            LLM_MAP_RESPONSE,       # Phase 2: 映射
        ])
        orch.llm.chat = AsyncMock(return_value=VALID_FLOW_CODE)

        # Mock DOMExtractor
        mock_extractor = AsyncMock()
        mock_extractor.extract = AsyncMock(return_value=_make_snapshot())
        mock_extractor_cls.return_value = mock_extractor

        prd = tmp_path / "prd.md"
        prd.write_text("# 需求\n\n搜索商品\n", encoding="utf-8")

        request = PRDGenerationRequest(
            input_file=prd,
            base_url="http://localhost:3000",
            output_dir=tmp_path / "output",
        )

        result = asyncio.run(orch.run(request))

        assert result.success is True
        assert result.total_tests > 0
        assert (tmp_path / "output").exists()


# ── 辅助方法测试 ──────────────────────────────────────


class TestHelpers:
    def test_simple_resolve(self):
        scenario = FlowScenarioSpec(
            name="test_flow", description="流程",
            steps=[
                FlowStepSpec(page_hint="/", action="操作1"),
                FlowStepSpec(page_hint="/page2", action="操作2"),
            ],
        )

        result = PRDOrchestrator._simple_resolve(scenario, "http://localhost:3000")

        assert result.name == "test_flow"
        assert len(result.steps) == 2
        assert result.steps[0].page_url == "http://localhost:3000/"
        assert result.steps[1].page_url == "http://localhost:3000/page2"

    def test_find_best_snapshot_exact(self):
        site_map = {"http://localhost/": _make_snapshot()}
        result = PRDOrchestrator._find_best_snapshot("http://localhost/", site_map)
        assert result is not None

    def test_find_best_snapshot_trailing_slash(self):
        site_map = {"http://localhost": _make_snapshot("http://localhost")}
        result = PRDOrchestrator._find_best_snapshot("http://localhost/", site_map)
        assert result is not None

    def test_find_best_snapshot_not_found(self):
        result = PRDOrchestrator._find_best_snapshot("http://other.com", {})
        assert result is None

    def test_fallback_conftest_syntax(self):
        import ast
        code = PRDOrchestrator._fallback_conftest("http://localhost:3000")
        ast.parse(code)
        assert "base_url" in code
        assert "browser" in code
        assert "resilient_locator" in code

    def test_fallback_test_file(self):
        scenario = ResolvedFlowScenario(
            name="test_search", description="搜索",
            steps=[ResolvedFlowStep(
                page_url="http://localhost/", action="操作",
            )],
        )
        result = PRDOrchestrator._fallback_test_file(scenario)
        assert result.filename == "test_flow_search.py"
        assert "placeholder" in result.content.lower()
        assert result.syntax_valid is True
