"""UI 测试生成编排器

串联完整流程：DOM 抓取 -> LLM 分析 -> 代码生成 -> 校验 -> 输出
复用 API 测试编排器的架构模式。
"""

import asyncio
import json
import logging
import re
from pathlib import Path

from rich.console import Console
from rich.table import Table

from aitest.config import settings
from aitest.crawlers.dom_extractor import DOMExtractor
from aitest.generator.code_renderer import extract_python_code
from aitest.generator.ui_validator import UIQualityScorer
from aitest.generator.validator import CodeValidator
from aitest.llm.router import get_llm_client
from aitest.models.generation import FileQualityScore, GeneratedFile, GenerationResult
from aitest.models.ui_schema import (
    UIGenerationRequest,
    UIPageSnapshot,
    UITestCaseSpec,
    UITestCategory,
    UITestPlan,
)
from aitest.prompts.ui_prompts import (
    UI_ANALYZE_SYSTEM,
    UI_GENERATE_SYSTEM,
    render_ui_analyze_prompt,
    render_ui_conftest_prompt,
    render_ui_generate_prompt,
)

logger = logging.getLogger(__name__)
console = Console()


class UIOrchestrator:
    """UI 测试生成编排器"""

    def __init__(self, model: str = "") -> None:
        self.llm = get_llm_client(model)
        self.validator = CodeValidator()
        self.scorer = UIQualityScorer()

    async def run(
        self, request: UIGenerationRequest, dry_run: bool = False
    ) -> GenerationResult:
        """执行完整的 UI 测试生成流程"""
        result = GenerationResult()

        # 1. 抓取页面 DOM
        console.print(f"\n[bold blue][crawl][/] {request.url}")
        try:
            extractor = DOMExtractor(
                browser_type=settings.ui_browser,
                headless=settings.ui_headless,
            )
            snapshot = await extractor.extract(
                url=request.url,
                timeout=request.timeout,
                cookies_file=request.cookies_file,
                storage_state=request.storage_state,
                wait_for=request.wait_for,
            )
        except Exception as e:
            result.success = False
            result.errors.append(f"DOM extraction failed: {type(e).__name__}: {e}")
            return result

        if snapshot.element_count == 0:
            result.success = False
            result.errors.append("No interactive elements found on page")
            return result

        console.print(
            f"   [green][ok][/] {snapshot.title}"
            f" ({snapshot.element_count} elements,"
            f" {len(snapshot.forms)} forms,"
            f" {len(snapshot.navigation_links)} links)"
        )

        # 2. LLM 分析阶段
        console.print("\n[bold blue][analyze][/] AI analyzing page structure...")
        test_plan = await self._analyze_page(snapshot)
        console.print(
            f"   [green][ok][/] Test plan: {test_plan.total_cases} test cases"
        )

        # 显示测试计划概览
        self._print_plan_summary(test_plan)

        # dry-run 模式到此结束
        if dry_run:
            self._print_dry_run_plan(test_plan)
            result.success = True
            result.total_tests = test_plan.total_cases
            return result

        # 3. 生成 conftest.py
        console.print("\n[bold blue][conftest][/] Generating conftest.py...")
        conftest = await self._generate_conftest(request.url)
        result.conftest_content = conftest

        # 4. 生成测试代码
        console.print("\n[bold blue][codegen][/] Generating Playwright test code...")
        test_file = await self._generate_tests(test_plan, snapshot)
        result.files = [test_file]

        # 5. 统计
        result.total_tests = test_file.test_count
        if test_file.syntax_valid:
            result.valid_tests = test_file.test_count

        # 6. 写入文件
        output_dir = request.output_dir
        output_dir.mkdir(parents=True, exist_ok=True)
        self._write_files(output_dir, result)
        self._write_scaffold(output_dir, request.url)

        # 7. 质量评分
        self._compute_quality(result)
        self._print_quality_report(result)

        result.success = True
        console.print(f"\n[bold green][done][/] UI test generation complete!")
        console.print(f"   Output:     {output_dir.absolute()}")
        console.print(f"   Total:      {result.total_tests} tests")
        console.print(f"   Valid:      {result.valid_tests} tests")
        if result.gate_pass:
            console.print("   [bold green]Gate:       PASS (>70% usable)[/]")
        else:
            console.print("   [bold yellow]Gate:       NOT YET (< 70% usable)[/]")

        return result

    # ── 分析阶段 ──────────────────────────────────────────────

    async def _analyze_page(self, snapshot: UIPageSnapshot) -> UITestPlan:
        """调用 LLM 分析页面结构，生成测试计划"""
        user_prompt = render_ui_analyze_prompt(snapshot.to_prompt_str())

        try:
            data = await self.llm.chat_json(UI_ANALYZE_SYSTEM, user_prompt)
        except Exception as e:
            logger.error("Page analysis failed: %s", e)
            return self._fallback_test_plan(snapshot)

        test_cases_raw = data.get("test_cases", [])
        test_cases = []
        for tc in test_cases_raw:
            try:
                # 确保 category 是有效的枚举值
                cat = tc.get("category", "interaction")
                if cat not in [c.value for c in UITestCategory]:
                    cat = "interaction"
                tc["category"] = cat
                test_cases.append(UITestCaseSpec(**tc))
            except Exception as e:
                logger.warning("Failed to parse UI test case: %s", e)
                continue

        return UITestPlan(
            page_url=snapshot.url,
            page_title=snapshot.title,
            test_cases=test_cases,
        )

    # ── 代码生成阶段 ──────────────────────────────────────────

    async def _generate_conftest(self, base_url: str) -> str:
        """生成 UI 测试的 conftest.py"""
        user_prompt = render_ui_conftest_prompt(base_url)

        try:
            raw = await self.llm.chat(UI_GENERATE_SYSTEM, user_prompt)
        except Exception as e:
            logger.error("Failed to generate UI conftest.py: %s", e)
            return self._fallback_conftest(base_url)

        code = extract_python_code(raw)
        if not code.strip():
            return self._fallback_conftest(base_url)

        valid, error = self.validator.validate(code)
        if not valid:
            logger.warning("UI conftest.py syntax error, attempting fix: %s", error)
            code = await self._fix_code(code, error)

        return code

    async def _generate_tests(
        self, plan: UITestPlan, snapshot: UIPageSnapshot
    ) -> GeneratedFile:
        """生成 UI 测试代码"""
        # 构建元素摘要（供 LLM 参考选择器）
        elements_summary = snapshot.to_prompt_str()

        cases_json = json.dumps(
            [tc.model_dump() for tc in plan.test_cases],
            ensure_ascii=False,
            indent=2,
        )

        user_prompt = render_ui_generate_prompt(
            page_url=plan.page_url,
            page_title=plan.page_title,
            elements_summary=elements_summary,
            test_cases_json=cases_json,
        )

        try:
            raw = await self.llm.chat(UI_GENERATE_SYSTEM, user_prompt)
        except Exception as e:
            logger.error("Failed to generate UI tests: %s", e)
            return self._fallback_test_file(plan)

        code = extract_python_code(raw)
        if not code.strip():
            logger.warning("LLM returned empty code for UI tests")
            return self._fallback_test_file(plan)

        # 语法校验
        valid, error = self.validator.validate(code)
        if not valid:
            logger.info("UI test code syntax error, attempting LLM fix...")
            code = await self._fix_code(code, error)
            valid, _ = self.validator.validate(code)

        test_count = self.validator.count_test_functions(code)
        filename = self._make_filename(plan.page_url)

        return GeneratedFile(
            filename=filename,
            content=code,
            endpoint_path=plan.page_url,
            test_count=test_count,
            syntax_valid=valid,
        )

    async def _fix_code(self, code: str, error: str) -> str:
        """让 LLM 修复语法错误"""
        for attempt in range(settings.llm_max_retries):
            fix_prompt = self.validator.build_fix_prompt(code, error)
            try:
                raw = await self.llm.chat(UI_GENERATE_SYSTEM, fix_prompt, temperature=0.1)
            except Exception as e:
                logger.warning("LLM fix call failed: %s", e)
                break
            code = extract_python_code(raw)
            if not code.strip():
                continue
            valid, error = self.validator.validate(code)
            if valid:
                logger.info("UI code fix succeeded (attempt %d)", attempt + 1)
                return code
            logger.warning("UI code fix failed (attempt %d): %s", attempt + 1, error)
        return code

    # ── 输出 ──────────────────────────────────────────────────

    def _print_plan_summary(self, plan: UITestPlan) -> None:
        """打印测试计划概览"""
        table = Table(title="UI Test Plan", show_lines=False)
        table.add_column("Category", style="cyan", min_width=15)
        table.add_column("Count", justify="center", min_width=8)

        category_counts: dict[str, int] = {}
        for tc in plan.test_cases:
            cat = tc.category.value
            category_counts[cat] = category_counts.get(cat, 0) + 1

        for cat, count in sorted(category_counts.items()):
            table.add_row(cat, str(count))
        table.add_row("[bold]Total[/]", f"[bold]{plan.total_cases}[/]")

        console.print(table)

    def _print_dry_run_plan(self, plan: UITestPlan) -> None:
        """打印 dry-run 测试计划详情"""
        console.print("\n[bold blue][dry-run][/] UI Test Plan Details:\n")
        for tc in plan.test_cases:
            console.print(
                f"  [{tc.category.value:12}] [bold]{tc.name}[/]"
            )
            console.print(f"               {tc.description}")
            if tc.steps:
                for step in tc.steps:
                    console.print(f"               > {step}")
            if tc.assertions:
                for assertion in tc.assertions:
                    console.print(f"               * {assertion}")
            console.print()

    def _compute_quality(self, result: GenerationResult) -> None:
        """计算 UI 测试质量评分"""
        scores = []
        for f in result.files:
            raw = self.scorer.score(f.content, f.endpoint_path)
            scores.append(
                FileQualityScore(
                    filename=f.filename,
                    test_count=f.test_count,
                    syntax_valid=raw["syntax_valid"],
                    has_imports=raw["has_playwright_imports"],
                    has_assertions=raw["has_assertions"],
                    has_http_method=raw["has_page_navigation"],
                    has_response_check=raw["has_element_interaction"],
                    score=raw["score"],
                    usable=raw["usable"],
                )
            )
        result.quality_scores = scores
        usable_count = sum(1 for s in scores if s.usable)
        total_count = len(scores)
        result.usable_rate = usable_count / total_count if total_count > 0 else 0.0
        result.gate_pass = result.usable_rate >= 0.7

    def _print_quality_report(self, result: GenerationResult) -> None:
        """打印 UI 测试质量报告"""
        table = Table(title="UI Quality Report", show_lines=False)
        table.add_column("File", style="cyan")
        table.add_column("Tests", justify="center")
        table.add_column("Syntax", justify="center")
        table.add_column("PW Import", justify="center")
        table.add_column("Navigation", justify="center")
        table.add_column("Interaction", justify="center")
        table.add_column("Assertions", justify="center")
        table.add_column("Score", justify="center", style="bold")

        def mark(v: bool) -> str:
            return "[green]Y[/]" if v else "[red]N[/]"

        for s in result.quality_scores:
            table.add_row(
                s.filename,
                str(s.test_count),
                mark(s.syntax_valid),
                mark(s.has_imports),
                mark(s.has_http_method),      # 映射为 navigation
                mark(s.has_response_check),   # 映射为 interaction
                mark(s.has_assertions),
                f"[green]{s.score}/5[/]"
                if s.usable
                else f"[yellow]{s.score}/5[/]",
            )

        console.print(table)

    @staticmethod
    def _write_files(output_dir: Path, result: GenerationResult) -> None:
        """写入生成的文件"""
        console.print("\n[bold blue][write][/] Writing files...")
        if result.conftest_content:
            conftest_path = output_dir / "conftest.py"
            conftest_path.write_text(result.conftest_content, encoding="utf-8")
            console.print(f"   [cyan]conftest.py[/]")

        for f in result.files:
            file_path = output_dir / f.filename
            file_path.write_text(f.content, encoding="utf-8")
            status = "[green][ok][/]" if f.syntax_valid else "[yellow][!!][/]"
            console.print(f"   {status} {f.filename} ({f.test_count} tests)")

    @staticmethod
    def _write_scaffold(output_dir: Path, base_url: str) -> None:
        """写入 pytest.ini 和 requirements.txt"""
        pytest_ini = output_dir / "pytest.ini"
        if not pytest_ini.exists():
            pytest_ini.write_text(
                "[pytest]\n"
                "testpaths = .\n"
                "python_files = test_*.py\n"
                "python_functions = test_*\n"
                f"# UI_BASE_URL = {base_url}\n",
                encoding="utf-8",
            )
            console.print(f"   [cyan]pytest.ini[/]")

        req_txt = output_dir / "requirements.txt"
        if not req_txt.exists():
            req_txt.write_text(
                "playwright>=1.40\npytest>=7.0\n",
                encoding="utf-8",
            )
            console.print(f"   [cyan]requirements.txt[/]")

    @staticmethod
    def _make_filename(url: str) -> str:
        """从 URL 生成测试文件名"""
        # 提取路径部分
        from urllib.parse import urlparse
        parsed = urlparse(url)
        path = parsed.path.strip("/") or "index"
        # 清理为合法文件名
        clean = re.sub(r"[^a-zA-Z0-9]", "_", path)
        clean = re.sub(r"_+", "_", clean).strip("_")
        if not clean:
            clean = "index"
        host = re.sub(r"[^a-zA-Z0-9]", "_", parsed.hostname or "page")
        return f"test_ui_{host}_{clean}.py"

    @staticmethod
    def _fallback_conftest(base_url: str) -> str:
        """UI conftest.py 后备方案"""
        return (
            '"""Auto-generated Playwright conftest.py"""\n\n'
            "import os\nimport pytest\n"
            "from playwright.sync_api import sync_playwright\n\n\n"
            "def resilient_locator(page, selectors: list[str]):\n"
            '    """依次尝试多个选择器，返回第一个匹配的 Locator"""\n'
            "    for sel in selectors:\n"
            "        loc = page.locator(sel)\n"
            "        if loc.count() > 0:\n"
            "            return loc\n"
            '    raise ValueError(f"No selector matched: {selectors}")\n\n\n'
            '@pytest.fixture(scope="session")\n'
            "def base_url():\n"
            f'    return os.environ.get("UI_BASE_URL", "{base_url}")\n\n\n'
            '@pytest.fixture(scope="session")\n'
            "def browser():\n"
            "    with sync_playwright() as p:\n"
            '        headless = os.environ.get("HEADED", "0") != "1"\n'
            "        b = p.chromium.launch(headless=headless)\n"
            "        yield b\n"
            "        b.close()\n\n\n"
            "@pytest.fixture\n"
            "def page(browser):\n"
            "    context = browser.new_context(viewport={'width': 1280, 'height': 720})\n"
            "    p = context.new_page()\n"
            "    yield p\n"
            "    p.close()\n"
            "    context.close()\n"
        )

    @staticmethod
    def _fallback_test_plan(snapshot: UIPageSnapshot) -> UITestPlan:
        """LLM 分析失败时的后备测试计划"""
        cases = [
            UITestCaseSpec(
                name="test_page_loads",
                description="Verify page loads successfully",
                category=UITestCategory.VISIBILITY,
                steps=["Navigate to page URL"],
                assertions=["Page title should not be empty"],
            ),
        ]
        # 如果有表单，添加表单测试
        if snapshot.forms:
            cases.append(UITestCaseSpec(
                name="test_form_visible",
                description="Verify form is visible",
                category=UITestCategory.FORM_SUBMIT,
                steps=["Navigate to page URL", "Check form visibility"],
                assertions=["Form should be visible"],
            ))
        return UITestPlan(
            page_url=snapshot.url,
            page_title=snapshot.title,
            test_cases=cases,
        )

    @staticmethod
    def _fallback_test_file(plan: UITestPlan) -> GeneratedFile:
        """LLM 生成失败时的后备测试文件"""
        code = (
            f'"""UI tests for {plan.page_title} - placeholder"""\n\n'
            "from playwright.sync_api import Page, expect\n\n\n"
            "def test_page_loads(page: Page, base_url: str):\n"
            '    """Placeholder - LLM generation failed, needs manual implementation"""\n'
            "    page.goto(base_url)\n"
            "    assert page.title() != ''\n"
        )
        return GeneratedFile(
            filename="test_ui_placeholder.py",
            content=code,
            endpoint_path=plan.page_url,
            test_count=1,
            syntax_valid=True,
        )
