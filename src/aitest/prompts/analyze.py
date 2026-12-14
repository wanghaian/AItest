"""API 分析 prompt 加载"""

from pathlib import Path

from jinja2 import Environment, FileSystemLoader

_TEMPLATE_DIR = Path(__file__).parent / "templates"
_env = Environment(loader=FileSystemLoader(str(_TEMPLATE_DIR)), autoescape=False)


def render_analyze_prompt(
    endpoint_path: str,
    endpoint_method: str,
    endpoint_summary: str,
    endpoint_description: str,
    parameters_text: str,
    request_body_text: str,
    responses_text: str,
    auth_type: str,
) -> str:
    """渲染端点分析 prompt"""
    template = _env.get_template("analyze_endpoint.j2")
    return template.render(
        endpoint_path=endpoint_path,
        endpoint_method=endpoint_method,
        endpoint_summary=endpoint_summary,
        endpoint_description=endpoint_description,
        parameters_text=parameters_text,
        request_body_text=request_body_text,
        responses_text=responses_text,
        auth_type=auth_type,
    )
