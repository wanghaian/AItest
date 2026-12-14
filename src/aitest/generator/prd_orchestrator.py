"""PRD 测试生成编排器

3 阶段 LLM 流水线：
Phase 1: PRD 需求分析（chat_json）→ 结构化测试场景
Phase 2: 站点爬取 + 元素映射（DOMExtractor + chat_json）→ 带真实选择器的场景
Phase 3: 代码生成（chat）→ Playwright 多页面测试代码
"""

import asyncio
import json
import logging
from pathlib import Path
from urllib.parse import urljoin

from rich.console import Console
from rich.table import Table

from aitest.config import settings
from aitest.crawlers.dom_extractor import DOMExtractor
from aitest.generator.code_renderer import extract_python_code
from aitest.generator.ui_validator import UIQualityScorer
from aitest.generator.validator import CodeValidator
from aitest.llm.router import get_llm_client
from aitest.models.generation import FileQualityScore, GeneratedFile, GenerationResult
from aitest.models.prd_schema import (
    FlowScenarioSpec,
    FlowStepSpec,
    PRDAnalysisResult,
    PRDFeature,
    PRDGenerationRequest,
    ResolvedFlowScenario,
    ResolvedFlowStep,
)
from aitest.models.ui_schema import UIPageSnapshot
from aitest.parsers.prd_parser import PRDParser
from aitest.exporters.test_case_designer import TestCaseDesigner
from aitest.exporters.xmind_exporter import XMindExporter
from aitest.exporters.review_reporter import ReviewReporter
from aitest.prompts.prd_prompts import (
    PRD_ANALYZE_SYSTEM,
    PRD_GENERATE_SYSTEM,
    PRD_MAP_SYSTEM,
    render_prd_analyze_prompt,
    render_prd_generate_prompt,
    render_prd_map_prompt,
)

logger = logging.getLogger(__name__)
console = Console()

MAX_CONCURRENCY = 4

# 占位符路径正则（如 {id}, {user_id} 等）
_PLACEHOLDER_RE_STR = r"\{[^}]+\}"
import re
_PLACEHOLDER_RE = re.compile(_PLACEHOLDER_RE_STR)


class PRDOrchestrator:
    """PRD 测试生成编排器

    从 PRD 需求文档 + 目标网站 URL 生成 Playwright 端到端测试。
    """

    def __init__(self, model: str = "") -> None:
        self.llm = get_llm_client(model)
        self.validator = CodeValidator()
        self.scorer = UIQualityScorer()
        self._semaphore = asyncio.Semaphore(MAX_CONCURRENCY)

    # ── 完整编排流程 ──────────────────────────────────────────

    async def run(
        self,
        request: PRDGenerationRequest,
        dry_run: bool = False,
        export_json: bool = True,
        export_xmind: bool = False,
        export_excel: bool = False,
        export_review: bool = True,
    ) -> GenerationResult:
        """执行完整的 PRD 测试生成流程"""
        result = GenerationResult()

        # === Phase 1: PRD 分析 ===
        console.print(f"\n[bold blue][prd][/] Reading {request.input_file.name}")
        try:
            prd_text = PRDParser().parse(request.input_file)
        except (FileNotFoundError, ValueError) as e:
            result.success = False
            result.errors.append(str(e))
            return result

        console.print(
            f"   [green][ok][/] {len(prd_text)} chars loaded"
        )

        console.print("\n[bold blue][prd][/] AI analyzing requirements...")
        analysis = await self._analyze_prd(prd_text, request.base_url)
        console.print(
            f"   [green][ok][/] {len(analysis.features)} features,"
            f" {analysis.total_scenarios} scenarios,"
            f" {analysis.total_steps} steps"
        )

        self._print_analysis_summary(analysis)

        if analysis.total_scenarios == 0:
            result.success = False
            result.errors.append("No test scenarios extracted from PRD")
            return result

        # dry-run 到此结束
        if dry_run:
            self._print_scenarios_detail(analysis)
            result.success = True
            result.total_tests = analysis.total_scenarios
            return result

        # === Phase 2: 站点爬取 + 元素映射 ===
        console.print("\n[bold blue][crawl][/] Crawling target pages...")
        pages = self._collect_pages(analysis, request.base_url)
        console.print(f"   Found {len(pages)} pages to crawl")

        site_map = await self._crawl_pages(pages, request)
        console.print(
            f"   [green][ok][/] Crawled {len(site_map)} pages successfully"
        )

        console.print("\n[bold blue][map][/] Mapping steps to DOM elements...")
        resolved = await self._map_all_scenarios(
            analysis.test_scenarios, site_map, request.base_url
        )
        console.print(
            f"   [green][ok][/] Mapped {len(resolved)} scenarios"
        )

        # === Phase 3: 代码生成 ===
        conftest = self._fallback_conftest(request.base_url)
        result.conftest_content = conftest

        console.print("\n[bold blue][codegen][/] Generating Playwright test code...")
        files = await self._generate_all_tests(resolved, site_map)
        result.files = files

        # 统计
        for f in result.files:
            result.total_tests += f.test_count
            if f.syntax_valid:
                result.valid_tests += f.test_count

        # 写入文件
        output_dir = request.output_dir
        output_dir.mkdir(parents=True, exist_ok=True)
        self._write_files(output_dir, result)
        self._write_scaffold(output_dir, request.base_url)

        # 质量评分
        self._compute_quality(result)
        self._print_quality_report(result)

        result.success = True
        console.print(f"\n[bold green][done][/] PRD test generation complete!")
        console.print(f"   Output:     {output_dir.absolute()}")
        console.print(f"   Scenarios:  {len(resolved)}")
        console.print(f"   Total:      {result.total_tests} tests")

        return result

    # ── Phase 1: PRD 分析 ──────────────────────────────────────

    async def _analyze_prd(
        self, prd_text: str, base_url: str
    ) -> PRDAnalysisResult:
        """调用 LLM 分析 PRD，提取测试场景"""
        user_prompt = render_prd_analyze_prompt(prd_text, base_url)

        try:
            data = await self.llm.chat_json(PRD_ANALYZE_SYSTEM, user_prompt)
        except Exception as e:
            logger.error("PRD analysis LLM call failed: %s", e)
            return PRDAnalysisResult()

        # 解析 features
        features = []
        for f_raw in data.get("features", []):
            try:
                features.append(PRDFeature(**f_raw))
            except Exception as e:
                logger.warning("Failed to parse feature: %s", e)

        # 解析 test_scenarios
        scenarios = []
        for sc_raw in data.get("test_scenarios", []):
            try:
                # 解析嵌套的 steps
                steps_raw = sc_raw.pop("steps", [])
                steps = []
                for s in steps_raw:
                    try:
                        steps.append(FlowStepSpec(**s))
                    except Exception:
                        pass
                sc_raw["steps"] = steps
                scenarios.append(FlowScenarioSpec(**sc_raw))
            except Exception as e:
                logger.warning("Failed to parse scenario: %s", e)

        # discovered_pages
        discovered = data.get("discovered_pages", [])
        if not isinstance(discovered, list):
            discovered = []

        return PRDAnalysisResult(
            features=features,
            test_scenarios=scenarios,
            discovered_pages=discovered,
        )

    # ── Phase 2: 爬取 + 元素映射 ──────────────────────────────

    @staticmethod
    def _collect_pages(
        analysis: PRDAnalysisResult, base_url: str
    ) -> list[str]:
        """收集需要爬取的唯一页面 URL 列表"""
        hints: set[str] = set()

        # 从 discovered_pages 收集
        for page in analysis.discovered_pages:
            hints.add(page)

        # 从场景步骤收集
        for sc in analysis.test_scenarios:
            for step in sc.steps:
                hints.add(step.page_hint)

        # 过滤含占位符的路径，转为绝对 URL
        urls: list[str] = []
        seen: set[str] = set()
        for hint in sorted(hints):
            if _PLACEHOLDER_RE.search(hint):
                continue
            url = urljoin(base_url.rstrip("/") + "/", hint.lstrip("/"))
            if url not in seen:
                seen.add(url)
                urls.append(url)

        return urls

    async def _crawl_pages(
        self,
        urls: list[str],
        request: PRDGenerationRequest,
    ) -> dict[str, UIPageSnapshot]:
        """并发爬取多个页面"""
        site_map: dict[str, UIPageSnapshot] = {}

        # 限制爬取数量
        urls = urls[: request.max_pages]

        async def _crawl_one(url: str) -> None:
            async with self._semaphore:
                try:
                    extractor = DOMExtractor(
                        browser_type=settings.ui_browser,
                        headless=settings.ui_headless,
                    )
                    snapshot = await extractor.extract(
                        url=url,
                        timeout=request.timeout,
                        cookies_file=request.cookies_file,
                        storage_state=request.storage_state,
                        wait_for=request.wait_for,
                    )
                    site_map[url] = snapshot
                    console.print(
                        f"   [green][ok][/] {url}"
                        f" ({snapshot.element_count} elements)"
                    )
                except Exception as e:
                    logger.warning("Failed to crawl %s: %s", url, e)
                    console.print(f"   [yellow][skip][/] {url}: {e}")

        tasks = [_crawl_one(url) for url in urls]
        await asyncio.gather(*tasks)

        return site_map

    async def _map_all_scenarios(
        self,
        scenarios: list[FlowScenarioSpec],
        site_map: dict[str, UIPageSnapshot],
        base_url: str,
    ) -> list[ResolvedFlowScenario]:
        """并发映射所有场景到真实 DOM 元素"""
        results: list[ResolvedFlowScenario] = []

        async def _map_one(sc: FlowScenarioSpec) -> ResolvedFlowScenario:
            async with self._semaphore:
                return await self._map_single_scenario(sc, site_map, base_url)

        tasks = [_map_one(sc) for sc in scenarios]
        results = await asyncio.gather(*tasks)

        return list(results)

    async def _map_single_scenario(
        self,
        scenario: FlowScenarioSpec,
        site_map: dict[str, UIPageSnapshot],
        base_url: str,
    ) -> ResolvedFlowScenario:
        """将单个场景的步骤映射到真实 DOM 元素"""
        # 收集该场景涉及的页面快照
        page_snapshots: dict[str, str] = {}
        for step in scenario.steps:
            url = urljoin(base_url.rstrip("/") + "/", step.page_hint.lstrip("/"))
            # 找到最匹配的已爬取页面
            snapshot = self._find_best_snapshot(url, site_map)
            if snapshot:
                page_snapshots[url] = snapshot.to_prompt_str()

        # 如果没有任何页面快照，直接返回基于 page_hint 的简单映射
        if not page_snapshots:
            return self._simple_resolve(scenario, base_url)

        scenario_json = json.dumps(
            scenario.model_dump(), ensure_ascii=False, indent=2
        )

        user_prompt = render_prd_map_prompt(scenario_json, page_snapshots)

        try:
            data = await self.llm.chat_json(PRD_MAP_SYSTEM, user_prompt)
        except Exception as e:
            logger.warning("Element mapping failed for %s: %s", scenario.name, e)
            return self._simple_resolve(scenario, base_url)

        # 解析映射结果
        resolved_steps = []
        for s_raw in data.get("resolved_steps", []):
            try:
                resolved_steps.append(ResolvedFlowStep(**s_raw))
            except Exception as e:
                logger.warning("Failed to parse resolved step: %s", e)

        if not resolved_steps:
            return self._simple_resolve(scenario, base_url)

        return ResolvedFlowScenario(
            name=scenario.name,
            description=scenario.description,
            priority=scenario.priority,
            steps=resolved_steps,
            preconditions=scenario.preconditions,
        )

    @staticmethod
    def _find_best_snapshot(
        url: str, site_map: dict[str, UIPageSnapshot]
    ) -> UIPageSnapshot | None:
        """在 site_map 中找到最匹配 url 的快照"""
        # 精确匹配
        if url in site_map:
            return site_map[url]
        # 去掉尾部斜杠重试
        url_stripped = url.rstrip("/")
        for key, snapshot in site_map.items():
            if key.rstrip("/") == url_stripped:
                return snapshot
        return None

    @staticmethod
    def _simple_resolve(
        scenario: FlowScenarioSpec, base_url: str
    ) -> ResolvedFlowScenario:
        """无页面快照时的简单映射（不含真实选择器）"""
        steps = []
        for step in scenario.steps:
            url = urljoin(base_url.rstrip("/") + "/", step.page_hint.lstrip("/"))
            steps.append(ResolvedFlowStep(
                page_url=url,
                action=step.action,
                expected=step.expected,
            ))
        return ResolvedFlowScenario(
            name=scenario.name,
            description=scenario.description,
            priority=scenario.priority,
            steps=steps,
            preconditions=scenario.preconditions,
        )

    # ── Phase 3: 代码生成 ──────────────────────────────────────

    async def _generate_all_tests(
        self,
        scenarios: list[ResolvedFlowScenario],
        site_map: dict[str, UIPageSnapshot],
    ) -> list[GeneratedFile]:
        """并发生成所有场景的测试代码"""
        files: list[GeneratedFile] = []

        async def _gen_one(sc: ResolvedFlowScenario) -> GeneratedFile:
            async with self._semaphore:
                return await self._generate_flow_test(sc, site_map)

        tasks = [_gen_one(sc) for sc in scenarios]
        results = await asyncio.gather(*tasks)

        return list(results)

    async def _generate_flow_test(
        self,
        scenario: ResolvedFlowScenario,
        site_map: dict[str, UIPageSnapshot],
    ) -> GeneratedFile:
        """为单个场景生成测试文件"""
        # 收集页面元素摘要
        page_elements: dict[str, str] = {}
        for step in scenario.steps:
            snapshot = self._find_best_snapshot(step.page_url, site_map)
            if snapshot and step.page_url not in page_elements:
                page_elements[step.page_url] = snapshot.to_prompt_str()

        scenario_json = json.dumps(
            scenario.model_dump(), ensure_ascii=False, indent=2
        )

        user_prompt = render_prd_generate_prompt(scenario_json, page_elements)

        try:
            raw = await self.llm.chat(PRD_GENERATE_SYSTEM, user_prompt)
        except Exception as e:
            logger.error("Code gen failed for %s: %s", scenario.name, e)
            return self._fallback_test_file(scenario)

        code = extract_python_code(raw)

        if not code.strip():
            logger.warning("LLM returned empty code for %s", scenario.name)
            return self._fallback_test_file(scenario)

        # 语法校验 + 修复
        valid, error = self.validator.validate(code)
        if not valid:
            logger.info("Flow test syntax error for %s, fixing...", scenario.name)
            code = await self._fix_code(code, error)
            valid, _ = self.validator.validate(code)

        test_count = self.validator.count_test_functions(code)
        filename = f"test_flow_{scenario.name.removeprefix('test_')}.py"

        return GeneratedFile(
            filename=filename,
            content=code,
            endpoint_path=f"flow/{scenario.name}",
            test_count=test_count,
            syntax_valid=valid,
        )

    async def _fix_code(self, code: str, error: str) -> str:
        """让 LLM 修复语法错误（最多重试 2 次）"""
        for attempt in range(settings.llm_max_retries):
            fix_prompt = self.validator.build_fix_prompt(code, error)
            try:
                raw = await self.llm.chat(
                    PRD_GENERATE_SYSTEM, fix_prompt, temperature=0.1
                )
            except Exception as e:
                logger.warning("LLM fix call failed: %s", e)
                break
            code = extract_python_code(raw)
            if not code.strip():
                continue
            valid, error = self.validator.validate(code)
            if valid:
                logger.info("Flow code fix succeeded (attempt %d)", attempt + 1)
                return code
            logger.warning(
                "Flow code fix failed (attempt %d): %s", attempt + 1, error
            )
        return code

    # ── 输出辅助方法 ──────────────────────────────────────────

    def _print_analysis_summary(self, analysis: PRDAnalysisResult) -> None:
        """打印 PRD 分析概览"""
        if not analysis.test_scenarios:
            return

        table = Table(title="PRD Analysis", show_lines=False)
        table.add_column("Scenario", style="cyan", min_width=30)
        table.add_column("Priority", justify="center", min_width=8)
        table.add_column("Steps", justify="center", min_width=8)

        for sc in analysis.test_scenarios:
            color = {"high": "red", "medium": "yellow", "low": "green"}.get(
                sc.priority, "white"
            )
            table.add_row(
                sc.name, f"[{color}]{sc.priority}[/]", str(sc.step_count)
            )

        console.print(table)

    def _print_scenarios_detail(self, analysis: PRDAnalysisResult) -> None:
        """打印 dry-run 场景详情"""
        console.print("\n[bold blue][dry-run][/] Test Scenario Details:\n")
        for sc in analysis.test_scenarios:
            console.print(f"  [bold]{sc.name}[/] ({sc.priority})")
            console.print(f"    {sc.description}")
            if sc.preconditions:
                console.print(
                    f"    Preconditions: {', '.join(sc.preconditions)}"
                )
            for i, step in enumerate(sc.steps, 1):
                console.print(
                    f"    {i}. [{step.page_hint}] {step.action}"
                )
                if step.expected:
                    console.print(f"       -> {step.expected}")
            console.print()

    def _compute_quality(self, result: GenerationResult) -> None:
        """计算质量评分"""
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
        """打印质量报告"""
        table = Table(title="PRD Test Quality", show_lines=False)
        table.add_column("File", style="cyan")
        table.add_column("Tests", justify="center")
        table.add_column("Syntax", justify="center")
        table.add_column("PW Import", justify="center")
        table.add_column("Navigation", justify="center")
        table.add_column("Interaction", justify="center")
        table.add_column("Score", justify="center", style="bold")

        def mark(v: bool) -> str:
            return "[green]Y[/]" if v else "[red]N[/]"

        for s in result.quality_scores:
            table.add_row(
                s.filename,
                str(s.test_count),
                mark(s.syntax_valid),
                mark(s.has_imports),
                mark(s.has_http_method),
                mark(s.has_response_check),
                f"[green]{s.score}/5[/]"
                if s.usable
                else f"[yellow]{s.score}/5[/]",
            )

        console.print(table)

    @staticmethod
    def _write_files(output_dir: Path, result: GenerationResult) -> None:
        """写入生成的文件"""
        console.print("\n[bold blue][write][/] Writing flow test files...")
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

        req_txt = output_dir / "requirements.txt"
        if not req_txt.exists():
            req_txt.write_text(
                "playwright>=1.40\npytest>=7.0\n",
                encoding="utf-8",
            )

    @staticmethod
    def _fallback_conftest(base_url: str) -> str:
        """后备 conftest.py"""
        return (
            '"""Auto-generated Playwright conftest for PRD flow tests"""\n\n'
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
            "    context = browser.new_context("
            "viewport={'width': 1280, 'height': 720})\n"
            "    p = context.new_page()\n"
            "    yield p\n"
            "    p.close()\n"
            "    context.close()\n"
        )

    @staticmethod
    def _fallback_test_file(
        scenario: ResolvedFlowScenario,
    ) -> GeneratedFile:
        """代码生成失败时的占位测试"""
        code = (
            f'"""Flow test: {scenario.description} -- placeholder"""\n\n'
            "from playwright.sync_api import Page, expect\n\n\n"
            f"def {scenario.name}(page: Page, base_url: str):\n"
            '    """Placeholder - LLM generation failed"""\n'
            "    page.goto(base_url)\n"
            "    assert page.title() != ''\n"
        )
        filename = f"test_flow_{scenario.name.removeprefix('test_')}.py"
        return GeneratedFile(
            filename=filename,
            content=code,
            endpoint_path=f"flow/{scenario.name}",
            test_count=1,
            syntax_valid=True,
        )
