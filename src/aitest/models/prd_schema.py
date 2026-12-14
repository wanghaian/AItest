"""PRD 测试生成相关数据模型

定义从 PRD 需求文档到端到端测试的全链路数据结构：
- Phase 1（LLM 分析）：PRDFeature, FlowStepSpec, FlowScenarioSpec, PRDAnalysisResult
- Phase 2（元素映射）：ResolvedFlowStep, ResolvedFlowScenario
- 请求模型：PRDGenerationRequest
"""

from pathlib import Path

from pydantic import BaseModel, Field


class PRDFeature(BaseModel):
    """PRD 中提取的功能模块"""

    name: str
    description: str = ""
    user_stories: list[str] = Field(default_factory=list)
    acceptance_criteria: list[str] = Field(default_factory=list)


class FlowStepSpec(BaseModel):
    """Phase 1 输出：单个步骤规格（自然语言级别）

    page_hint 是 LLM 推断的页面路径提示（如 "/" 或 "/search"），
    不是精确 URL，需要后续 Phase 2 解析。
    """

    page_hint: str
    action: str
    expected: str = ""
    wait_for: str = ""


class FlowScenarioSpec(BaseModel):
    """一个完整的跨页面用户流程测试场景"""

    name: str
    description: str
    priority: str = "medium"
    steps: list[FlowStepSpec] = Field(default_factory=list)
    preconditions: list[str] = Field(default_factory=list)

    @property
    def step_count(self) -> int:
        return len(self.steps)

    @property
    def page_hints(self) -> list[str]:
        """去重后的页面路径提示列表"""
        seen: set[str] = set()
        result: list[str] = []
        for s in self.steps:
            if s.page_hint not in seen:
                seen.add(s.page_hint)
                result.append(s.page_hint)
        return result


class PRDAnalysisResult(BaseModel):
    """Phase 1 LLM 分析结果"""

    features: list[PRDFeature] = Field(default_factory=list)
    test_scenarios: list[FlowScenarioSpec] = Field(default_factory=list)
    discovered_pages: list[str] = Field(default_factory=list)

    @property
    def total_scenarios(self) -> int:
        return len(self.test_scenarios)

    @property
    def total_steps(self) -> int:
        return sum(s.step_count for s in self.test_scenarios)


class ResolvedFlowStep(BaseModel):
    """Phase 2 输出：映射到真实 DOM 元素的步骤"""

    page_url: str
    action: str
    expected: str = ""
    target_selector: str = ""
    fallback_selectors: list[str] = Field(default_factory=list)
    input_value: str = ""


class ResolvedFlowScenario(BaseModel):
    """元素映射后的完整场景"""

    name: str
    description: str
    priority: str = "medium"
    steps: list[ResolvedFlowStep] = Field(default_factory=list)
    preconditions: list[str] = Field(default_factory=list)

    @property
    def step_count(self) -> int:
        return len(self.steps)


class PRDGenerationRequest(BaseModel):
    """PRD 测试生成请求"""

    input_file: Path
    base_url: str
    output_dir: Path = Path("output_prd")
    model: str = ""
    cookies_file: Path | None = None
    storage_state: Path | None = None
    wait_for: str = ""
    timeout: int = 30000
    max_pages: int = 10
