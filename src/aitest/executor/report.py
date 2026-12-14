"""HTML 报告生成器 — Jinja2 模板渲染"""

import webbrowser
from datetime import datetime
from pathlib import Path

from jinja2 import Environment, FileSystemLoader

from aitest.executor.runner import RunResult

_TEMPLATE_DIR = Path(__file__).parent / "templates"


def generate_html_report(
    result: RunResult,
    output_path: Path,
    title: str = "AItest Report",
    open_browser: bool = True,
) -> Path:
    """根据执行结果生成 HTML 报告

    Args:
        result: pytest 执行结果
        output_path: 报告输出路径 (如 output/report.html)
        title: 报告标题
        open_browser: 是否自动打开浏览器
    Returns:
        报告文件的绝对路径
    """
    env = Environment(
        loader=FileSystemLoader(str(_TEMPLATE_DIR)),
        autoescape=True,
    )
    template = env.get_template("report.html.j2")

    # 按结果分组
    failed_cases = [t for t in result.test_cases if t.outcome == "failed"]
    error_cases = [t for t in result.test_cases if t.outcome == "error"]
    passed_cases = [t for t in result.test_cases if t.outcome == "passed"]
    skipped_cases = [t for t in result.test_cases if t.outcome == "skipped"]

    pass_rate = (result.passed / result.total * 100) if result.total > 0 else 0.0

    html = template.render(
        title=title,
        generated_at=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        result=result,
        pass_rate=f"{pass_rate:.1f}",
        failed_cases=failed_cases,
        error_cases=error_cases,
        passed_cases=passed_cases,
        skipped_cases=skipped_cases,
    )

    output_path = output_path.resolve()
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(html, encoding="utf-8")

    if open_browser:
        webbrowser.open(output_path.as_uri())

    return output_path
