"""代码生成 prompt 加载"""

from pathlib import Path

from jinja2 import Environment, FileSystemLoader

_TEMPLATE_DIR = Path(__file__).parent / "templates"
_env = Environment(loader=FileSystemLoader(str(_TEMPLATE_DIR)), autoescape=False)


def render_generate_prompt(
    endpoint_path: str,
    endpoint_method: str,
    test_cases_json: str,
    base_url: str,
) -> str:
    """渲染测试代码生成 prompt"""
    template = _env.get_template("generate_tests.j2")
    return template.render(
        endpoint_path=endpoint_path,
        endpoint_method=endpoint_method,
        test_cases_json=test_cases_json,
        base_url=base_url,
    )


def render_conftest_prompt(
    base_url: str,
    auth_type: str,
    auth_details: str,
    endpoints_summary: str,
) -> str:
    """渲染 conftest.py 生成 prompt"""
    template = _env.get_template("generate_conftest.j2")
    return template.render(
        base_url=base_url,
        auth_type=auth_type,
        auth_details=auth_details,
        endpoints_summary=endpoints_summary,
    )
