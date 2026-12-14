"""PRD 数据模型测试"""

from pathlib import Path

import pytest

from aitest.models.prd_schema import (
    FlowScenarioSpec,
    FlowStepSpec,
    PRDAnalysisResult,
    PRDFeature,
    PRDGenerationRequest,
    ResolvedFlowScenario,
    ResolvedFlowStep,
)


# ── PRDFeature ──────────────────────────────────────────


class TestPRDFeature:
    def test_create_minimal(self):
        f = PRDFeature(name="商品搜索")
        assert f.name == "商品搜索"
        assert f.description == ""
        assert f.user_stories == []
        assert f.acceptance_criteria == []

    def test_create_full(self):
        f = PRDFeature(
            name="用户登录",
            description="支持手机号和邮箱登录",
            user_stories=["作为用户，我想用手机号登录"],
            acceptance_criteria=["输入正确手机号和验证码后跳转到首页"],
        )
        assert len(f.user_stories) == 1
        assert len(f.acceptance_criteria) == 1


# ── FlowStepSpec ──────────────────────────────────────


class TestFlowStepSpec:
    def test_create_minimal(self):
        s = FlowStepSpec(page_hint="/", action="点击搜索按钮")
        assert s.page_hint == "/"
        assert s.action == "点击搜索按钮"
        assert s.expected == ""
        assert s.wait_for == ""

    def test_create_full(self):
        s = FlowStepSpec(
            page_hint="/search",
            action="在搜索框输入'手机'",
            expected="显示搜索结果",
            wait_for=".search-results",
        )
        assert s.wait_for == ".search-results"


# ── FlowScenarioSpec ──────────────────────────────────


class TestFlowScenarioSpec:
    def test_create_minimal(self):
        sc = FlowScenarioSpec(name="test_search", description="搜索流程")
        assert sc.name == "test_search"
        assert sc.priority == "medium"
        assert sc.step_count == 0
        assert sc.preconditions == []

    def test_step_count(self):
        sc = FlowScenarioSpec(
            name="test_flow",
            description="多步流程",
            steps=[
                FlowStepSpec(page_hint="/", action="操作1"),
                FlowStepSpec(page_hint="/page2", action="操作2"),
                FlowStepSpec(page_hint="/page3", action="操作3"),
            ],
        )
        assert sc.step_count == 3

    def test_page_hints_dedup(self):
        sc = FlowScenarioSpec(
            name="test_flow",
            description="含重复页面",
            steps=[
                FlowStepSpec(page_hint="/", action="操作1"),
                FlowStepSpec(page_hint="/search", action="操作2"),
                FlowStepSpec(page_hint="/", action="操作3"),
            ],
        )
        assert sc.page_hints == ["/", "/search"]

    def test_priority(self):
        sc = FlowScenarioSpec(
            name="test_critical", description="关键流程", priority="high"
        )
        assert sc.priority == "high"


# ── PRDAnalysisResult ──────────────────────────────────


class TestPRDAnalysisResult:
    def test_empty(self):
        r = PRDAnalysisResult()
        assert r.total_scenarios == 0
        assert r.total_steps == 0
        assert r.features == []
        assert r.discovered_pages == []

    def test_totals(self):
        r = PRDAnalysisResult(
            test_scenarios=[
                FlowScenarioSpec(
                    name="test_a",
                    description="A",
                    steps=[
                        FlowStepSpec(page_hint="/", action="a1"),
                        FlowStepSpec(page_hint="/p", action="a2"),
                    ],
                ),
                FlowScenarioSpec(
                    name="test_b",
                    description="B",
                    steps=[FlowStepSpec(page_hint="/", action="b1")],
                ),
            ],
            discovered_pages=["/", "/p"],
        )
        assert r.total_scenarios == 2
        assert r.total_steps == 3
        assert len(r.discovered_pages) == 2


# ── ResolvedFlowStep ──────────────────────────────────


class TestResolvedFlowStep:
    def test_create_minimal(self):
        s = ResolvedFlowStep(page_url="http://localhost/", action="点击按钮")
        assert s.target_selector == ""
        assert s.fallback_selectors == []
        assert s.input_value == ""

    def test_create_full(self):
        s = ResolvedFlowStep(
            page_url="http://localhost/search",
            action="输入搜索词",
            expected="显示结果",
            target_selector='[data-testid="search-input"]',
            fallback_selectors=["#search", 'input[name="q"]'],
            input_value="手机",
        )
        assert s.target_selector == '[data-testid="search-input"]'
        assert len(s.fallback_selectors) == 2
        assert s.input_value == "手机"


# ── ResolvedFlowScenario ──────────────────────────────


class TestResolvedFlowScenario:
    def test_create(self):
        sc = ResolvedFlowScenario(
            name="test_search",
            description="搜索流程",
            steps=[
                ResolvedFlowStep(
                    page_url="http://localhost/",
                    action="输入搜索词",
                ),
            ],
        )
        assert sc.step_count == 1
        assert sc.priority == "medium"


# ── PRDGenerationRequest ──────────────────────────────


class TestPRDGenerationRequest:
    def test_defaults(self):
        req = PRDGenerationRequest(
            input_file=Path("prd.md"),
            base_url="http://localhost:3000",
        )
        assert req.output_dir == Path("output_prd")
        assert req.model == ""
        assert req.cookies_file is None
        assert req.storage_state is None
        assert req.wait_for == ""
        assert req.timeout == 30000
        assert req.max_pages == 10

    def test_custom(self):
        req = PRDGenerationRequest(
            input_file=Path("prd.md"),
            base_url="https://example.com",
            output_dir=Path("custom_output"),
            model="gpt-4",
            max_pages=5,
        )
        assert req.output_dir == Path("custom_output")
        assert req.max_pages == 5
