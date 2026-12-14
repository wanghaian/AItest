"""UI 测试 prompt 加载与渲染"""

from pathlib import Path

from jinja2 import Environment, FileSystemLoader

_TEMPLATE_DIR = Path(__file__).parent / "templates"
_env = Environment(loader=FileSystemLoader(str(_TEMPLATE_DIR)), autoescape=False)

# UI 分析阶段的 system prompt
UI_ANALYZE_SYSTEM = (
    "你是一个资深 UI 自动化测试工程师，擅长设计全面的 Web UI 测试用例。"
    "请严格按照要求的 JSON 格式输出。"
)

# UI 代码生成阶段的 system prompt
UI_GENERATE_SYSTEM = (
    "你是一个 Python 测试代码专家，擅长编写高质量的 Playwright UI 测试。"
    "请只输出纯 Python 代码，不要有 markdown 标记或其他说明文字。"
)


def render_ui_analyze_prompt(page_snapshot: str) -> str:
    """渲染页面分析 prompt

    Args:
        page_snapshot: UIPageSnapshot.to_prompt_str() 的输出
    """
    template = _env.get_template("ui_analyze_page.j2")
    return template.render(page_snapshot=page_snapshot)


def render_ui_generate_prompt(
    page_url: str,
    page_title: str,
    elements_summary: str,
    test_cases_json: str,
) -> str:
    """渲染 UI 测试代码生成 prompt"""
    template = _env.get_template("ui_generate_tests.j2")
    return template.render(
        page_url=page_url,
        page_title=page_title,
        elements_summary=elements_summary,
        test_cases_json=test_cases_json,
    )


def render_ui_conftest_prompt(base_url: str) -> str:
    """渲染 UI conftest.py 生成 prompt"""
    template = _env.get_template("ui_generate_conftest.j2")
    return template.render(base_url=base_url)


# 修复阶段的 system prompt
REPAIR_SYSTEM = (
    "你是一个 Playwright UI 测试修复专家，擅长分析测试失败原因并修复代码。"
    "请只输出纯 Python 代码，不要有 markdown 标记或其他说明文字。"
)


def render_repair_prompt(
    test_code: str,
    failures: list[dict],
) -> str:
    """渲染测试修复 prompt

    Args:
        test_code: 完整的测试文件源码
        failures: 失败信息列表，每项包含 name, error_type, message
    """
    template = _env.get_template("repair_tests.j2")
    return template.render(test_code=test_code, failures=failures)
