"""CLI 入口 - 使用 typer 构建命令行界面"""

import asyncio
import logging
from pathlib import Path

import typer
from rich.console import Console

from aitest.config import settings
from aitest.generator.orchestrator import Orchestrator
from aitest.models.generation import GenerationRequest

app = typer.Typer(
    name="aitest",
    help="AI Full-Chain Testing Platform - API Doc to pytest Generator",
    no_args_is_help=True,
)
console = Console()


def _setup_logging(verbose: bool = False) -> None:
    """配置日志"""
    level = logging.DEBUG if verbose else logging.INFO
    logging.basicConfig(
        level=level,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%H:%M:%S",
    )
    # 降低第三方库日志级别
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("openai").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)


@app.command()
def generate(
    input: Path = typer.Option(
        ..., "--input", "-i",
        help="API doc path (OpenAPI YAML/JSON, Markdown, or any text)",
        exists=True,
    ),
    output: Path = typer.Option(
        "output", "--output", "-o",
        help="Output directory for generated tests",
    ),
    base_url: str = typer.Option(
        "", "--base-url", "-b",
        help="Target API base URL (overrides value in doc)",
    ),
    model: str = typer.Option(
        "", "--model", "-m",
        help="LLM model name (overrides config default)",
    ),
    dry_run: bool = typer.Option(
        False, "--dry-run",
        help="Only analyze and show test plan, skip code generation",
    ),
    verbose: bool = typer.Option(
        False, "--verbose", "-v",
        help="Show debug logs",
    ),
) -> None:
    """Generate pytest test code from API documentation"""
    _setup_logging(verbose)

    if not settings.llm_api_key:
        console.print("[bold red]Error:[/] LLM API Key not configured")
        console.print("Set AITEST_LLM_API_KEY in .env file")
        raise typer.Exit(1)

    request = GenerationRequest(
        input_file=input,
        output_dir=output,
        base_url=base_url,
        model=model,
    )

    result = asyncio.run(Orchestrator(model=model).run(request, dry_run=dry_run))

    if not result.success:
        console.print("\n[bold red]Failed:[/]")
        for err in result.errors:
            console.print(f"  [red]x[/] {err}")
        raise typer.Exit(1)


@app.command()
def run(
    test_dir: Path = typer.Option(
        ..., "--test-dir", "-t",
        help="Directory containing generated pytest tests",
        exists=True,
    ),
    report: Path = typer.Option(
        None, "--report", "-r",
        help="HTML report output path (default: <test_dir>/report.html)",
    ),
    no_open: bool = typer.Option(
        False, "--no-open",
        help="Do not open report in browser",
    ),
    verbose: bool = typer.Option(
        False, "--verbose", "-v",
        help="Show debug logs",
    ),
) -> None:
    """Run generated tests and produce an HTML report"""
    _setup_logging(verbose)
    from aitest.executor.runner import run_tests
    from aitest.executor.report import generate_html_report

    console.print(f"\n[bold]Running tests in {test_dir} ...[/]\n")
    result = run_tests(test_dir)

    if not result.success and not result.test_cases:
        # 执行失败且无任何结果（比如 pytest 未安装）
        console.print(f"[bold red]Error:[/] {result.raw_output}")
        raise typer.Exit(1)

    # 打印摘要
    color = "green" if result.success else "red"
    console.print(f"[bold {color}]{'PASSED' if result.success else 'FAILED'}[/]"
                  f"  Total: {result.total}  Passed: {result.passed}"
                  f"  Failed: {result.failed}  Error: {result.error}"
                  f"  Skipped: {result.skipped}"
                  f"  ({result.duration:.2f}s)")

    # 生成 HTML 报告
    report_path = report or (test_dir / "report.html")
    out = generate_html_report(result, report_path, open_browser=not no_open)
    console.print(f"\nReport: [link=file://{out}]{out}[/link]")
    if not result.success:
        raise typer.Exit(1)


@app.command()
def parse(
    input: Path = typer.Option(
        ..., "--input", "-i",
        help="API doc path",
        exists=True,
    ),
) -> None:
    """Parse API doc and show structure (debug use)"""
    _setup_logging()
    from aitest.parsers.registry import registry

    try:
        doc = registry.detect_and_parse(input)
    except Exception as e:
        console.print(f"[bold red]Parse failed:[/] {e}")
        raise typer.Exit(1)

    console.print(f"\n[bold]{doc.title}[/] v{doc.version}")
    console.print(f"Base URL: {doc.base_url}")
    console.print(f"Auth: {doc.auth_type.value}")
    console.print(f"Endpoints: {doc.endpoint_count}\n")

    for ep in doc.endpoints:
        params = ", ".join(p.name for p in ep.parameters)
        console.print(f"  [cyan]{ep.method.value:6}[/] {ep.path}")
        if ep.summary:
            console.print(f"         {ep.summary}")
        if params:
            console.print(f"         Params: {params}")


@app.command()
def crawl(
    url: str = typer.Argument(
        ..., help="URL to crawl and extract DOM structure",
    ),
    timeout: int = typer.Option(
        30000, "--timeout",
        help="Navigation timeout in ms",
    ),
    cookies: Path = typer.Option(
        None, "--cookies",
        help="Cookies JSON file for authenticated pages",
    ),
    wait_for: str = typer.Option(
        "", "--wait-for",
        help="CSS selector to wait for before extraction (for SPA)",
    ),
    verbose: bool = typer.Option(
        False, "--verbose", "-v",
        help="Show debug logs",
    ),
) -> None:
    """Crawl a URL and show extracted DOM structure (debug use)"""
    _setup_logging(verbose)
    from aitest.crawlers.dom_extractor import DOMExtractor

    console.print(f"\n[bold]Crawling {url} ...[/]\n")
    extractor = DOMExtractor(
        browser_type=settings.ui_browser,
        headless=settings.ui_headless,
    )

    try:
        snapshot = asyncio.run(extractor.extract(
            url=url,
            timeout=timeout,
            cookies_file=cookies,
            wait_for=wait_for,
        ))
    except Exception as e:
        console.print(f"[bold red]Crawl failed:[/] {e}")
        raise typer.Exit(1)

    console.print(f"[bold]{snapshot.title}[/]")
    console.print(f"URL: {snapshot.url}")
    console.print(f"Elements: {snapshot.element_count}")
    console.print(f"Forms: {len(snapshot.forms)}")
    console.print(f"Links: {len(snapshot.navigation_links)}\n")

    def _safe(text: str) -> str:
        """移除 GBK 不支持的字符（如 emoji）"""
        return text.encode("gbk", errors="replace").decode("gbk")

    # 显示表单
    if snapshot.forms:
        console.print("[bold]Forms:[/]")
        for i, form in enumerate(snapshot.forms, 1):
            console.print(f"  Form {i}: {form.method} {form.action}")
            for field in form.fields:
                console.print(f"    [cyan]{_safe(field.to_prompt_str())}[/]")
            if form.submit_button:
                console.print(f"    [green][submit] {_safe(form.submit_button.to_prompt_str())}[/]")
        console.print()

    # 显示导航链接
    if snapshot.navigation_links:
        console.print(f"[bold]Navigation Links (top 20):[/]")
        for link in snapshot.navigation_links[:20]:
            href = link.attributes.get("href", "")
            console.print(f"  [cyan]{_safe(link.text[:60])}[/] -> {href}")
        console.print()

    # 显示其他交互元素
    from aitest.models.ui_schema import ElementType
    others = [e for e in snapshot.elements
              if e.element_type not in (ElementType.LINK, ElementType.FORM)]
    if others:
        console.print(f"[bold]Interactive Elements ({len(others)}):[/]")
        for elem in others[:30]:
            console.print(f"  [{elem.element_type.value:10}] {_safe(elem.to_prompt_str())}")


@app.command(name="generate-ui")
def generate_ui(
    url: str = typer.Argument(
        ..., help="Target URL for UI test generation",
    ),
    output: Path = typer.Option(
        "output_ui", "--output", "-o",
        help="Output directory for generated UI tests",
    ),
    model: str = typer.Option(
        "", "--model", "-m",
        help="LLM model name (overrides config default)",
    ),
    cookies: Path = typer.Option(
        None, "--cookies",
        help="Cookies JSON file for authenticated pages",
    ),
    storage_state: Path = typer.Option(
        None, "--storage-state",
        help="Playwright storage state file",
    ),
    wait_for: str = typer.Option(
        "", "--wait-for",
        help="CSS selector to wait for before extraction (for SPA)",
    ),
    timeout: int = typer.Option(
        30000, "--timeout",
        help="Navigation timeout in ms",
    ),
    dry_run: bool = typer.Option(
        False, "--dry-run",
        help="Only crawl and analyze, skip code generation",
    ),
    repair: bool = typer.Option(
        False, "--repair",
        help="Run tests after generation and auto-repair failures",
    ),
    repair_rounds: int = typer.Option(
        3, "--repair-rounds",
        help="Max repair iterations (used with --repair)",
    ),
    verbose: bool = typer.Option(
        False, "--verbose", "-v",
        help="Show debug logs",
    ),
) -> None:
    """Generate Playwright UI tests from a URL"""
    _setup_logging(verbose)
    from aitest.generator.ui_orchestrator import UIOrchestrator
    from aitest.models.ui_schema import UIGenerationRequest

    if not settings.llm_api_key:
        console.print("[bold red]Error:[/] LLM API Key not configured")
        console.print("Set AITEST_LLM_API_KEY in .env file")
        raise typer.Exit(1)

    request = UIGenerationRequest(
        url=url,
        output_dir=output,
        model=model,
        cookies_file=cookies,
        storage_state=storage_state,
        wait_for=wait_for,
        timeout=timeout,
    )

    result = asyncio.run(UIOrchestrator(model=model).run(request, dry_run=dry_run))

    if not result.success:
        console.print("\n[bold red]Failed:[/]")
        for err in result.errors:
            console.print(f"  [red]x[/] {err}")
        raise typer.Exit(1)

    # 如果指定了 --repair，执行修复循环
    if repair and not dry_run:
        from aitest.generator.repairer import TestRepairer
        repairer = TestRepairer(model=model)
        asyncio.run(repairer.repair_loop(output, max_rounds=repair_rounds))


@app.command()
def repair(
    test_dir: Path = typer.Option(
        ..., "--test-dir", "-t",
        help="Directory containing test files to repair",
        exists=True,
    ),
    max_rounds: int = typer.Option(
        3, "--max-rounds", "-n",
        help="Maximum number of repair iterations",
    ),
    model: str = typer.Option(
        "", "--model", "-m",
        help="LLM model name (overrides config default)",
    ),
    verbose: bool = typer.Option(
        False, "--verbose", "-v",
        help="Show debug logs",
    ),
) -> None:
    """Auto-repair failing tests using LLM analysis"""
    _setup_logging(verbose)
    from aitest.generator.repairer import TestRepairer

    if not settings.llm_api_key:
        console.print("[bold red]Error:[/] LLM API Key not configured")
        console.print("Set AITEST_LLM_API_KEY in .env file")
        raise typer.Exit(1)

    repairer = TestRepairer(model=model)
    report = asyncio.run(repairer.repair_loop(test_dir, max_rounds=max_rounds))

    if report.final_failed > 0:
        raise typer.Exit(1)


@app.command(name="generate-prd")
def generate_prd(
    input: Path = typer.Option(
        ..., "--input", "-i",
        help="PRD file path (Markdown/Text/HTML)",
        exists=True,
    ),
    url: str = typer.Option(
        ..., "--url", "-u",
        help="Target website URL",
    ),
    output: Path = typer.Option(
        "output_prd", "--output", "-o",
        help="Output directory for generated flow tests",
    ),
    model: str = typer.Option(
        "", "--model", "-m",
        help="LLM model name (overrides config default)",
    ),
    cookies: Path = typer.Option(
        None, "--cookies",
        help="Cookies JSON file for authenticated pages",
    ),
    storage_state: Path = typer.Option(
        None, "--storage-state",
        help="Playwright storage state file",
    ),
    wait_for: str = typer.Option(
        "", "--wait-for",
        help="CSS selector to wait for before extraction (for SPA)",
    ),
    timeout: int = typer.Option(
        30000, "--timeout",
        help="Navigation timeout in ms",
    ),
    max_pages: int = typer.Option(
        10, "--max-pages",
        help="Maximum number of pages to crawl",
    ),
    dry_run: bool = typer.Option(
        False, "--dry-run",
        help="Only analyze PRD, skip crawling and code generation",
    ),
    repair: bool = typer.Option(
        False, "--repair",
        help="Run tests after generation and auto-repair failures",
    ),
    repair_rounds: int = typer.Option(
        3, "--repair-rounds",
        help="Max repair iterations (used with --repair)",
    ),
    verbose: bool = typer.Option(
        False, "--verbose", "-v",
        help="Show debug logs",
    ),
) -> None:
    """Generate Playwright end-to-end tests from PRD + target URL"""
    _setup_logging(verbose)
    from aitest.generator.prd_orchestrator import PRDOrchestrator
    from aitest.models.prd_schema import PRDGenerationRequest

    if not settings.llm_api_key:
        console.print("[bold red]Error:[/] LLM API Key not configured")
        console.print("Set AITEST_LLM_API_KEY in .env file")
        raise typer.Exit(1)

    request = PRDGenerationRequest(
        input_file=input,
        base_url=url,
        output_dir=output,
        model=model,
        cookies_file=cookies,
        storage_state=storage_state,
        wait_for=wait_for,
        timeout=timeout,
        max_pages=max_pages,
    )

    result = asyncio.run(PRDOrchestrator(model=model).run(request, dry_run=dry_run))

    if not result.success:
        console.print("\n[bold red]Failed:[/]")
        for err in result.errors:
            console.print(f"  [red]x[/] {err}")
        raise typer.Exit(1)

    # 如果指定了 --repair，执行修复循环
    if repair and not dry_run:
        from aitest.generator.repairer import TestRepairer
        repairer = TestRepairer(model=model)
        asyncio.run(repairer.repair_loop(output, max_rounds=repair_rounds))


if __name__ == "__main__":
    app()
