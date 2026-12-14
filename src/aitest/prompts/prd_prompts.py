"""PRD 测试 prompt 加载与渲染

3 阶段 LLM prompt:
- Phase 1: 需求分析（PRD → 测试场景）
- Phase 2: 元素映射（场景步骤 → 真实 DOM 选择器）
- Phase 3: 代码生成（映射后的场景 → Playwright 测试代码）
"""

from pathlib import Path

from jinja2 import Environment, FileSystemLoader

_TEMPLATE_DIR = Path(__file__).parent / "templates"
_env = Environment(loader=FileSystemLoader(str(_TEMPLATE_DIR)), autoescape=False)

# Phase 1: 需求分析
PRD_ANALYZE_SYSTEM = (
    "你是一个资深 QA 测试架构师，擅长从产品需求文档中提取测试场景。"
    "你特别擅长设计跨页面的端到端用户流程测试。"
    "请严格按照要求的 JSON 格式输出。"
)

# Phase 2: 元素映射
PRD_MAP_SYSTEM = (
    "你是一个 UI 自动化测试工程师，擅长将自然语言操作映射到页面 DOM 元素。"
    "请根据页面实际元素选择最佳的选择器。"
    "请严格按照要求的 JSON 格式输出。"
)

# Phase 3: 代码生成（复用 UI 生成的角色定位）
PRD_GENERATE_SYSTEM = (
    "你是一个 Python 测试代码专家，擅长编写高质量的 Playwright 多页面端到端测试。"
    "请只输出纯 Python 代码，不要有 markdown 标记或其他说明文字。"
)


def render_prd_analyze_prompt(prd_text: str, base_url: str) -> str:
    """渲染 Phase 1 需求分析 prompt"""
    template = _env.get_template("prd_analyze.j2")
    return template.render(prd_text=prd_text, base_url=base_url)


def render_prd_map_prompt(
    scenario_json: str, page_snapshots: dict[str, str]
) -> str:
    """渲染 Phase 2 元素映射 prompt

    Args:
        scenario_json: 单个 FlowScenarioSpec 的 JSON
        page_snapshots: {页面URL: UIPageSnapshot.to_prompt_str()} 字典
    """
    template = _env.get_template("prd_map_elements.j2")
    return template.render(
        scenario_json=scenario_json,
        page_snapshots=page_snapshots,
    )


def render_prd_generate_prompt(
    resolved_scenario_json: str, page_elements: dict[str, str]
) -> str:
    """渲染 Phase 3 代码生成 prompt

    Args:
        resolved_scenario_json: ResolvedFlowScenario 的 JSON
        page_elements: {页面URL: 元素摘要} 字典
    """
    template = _env.get_template("prd_generate_tests.j2")
    return template.render(
        resolved_scenario_json=resolved_scenario_json,
        page_elements=page_elements,
    )
