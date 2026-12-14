"""核心编排器

串联完整流程：解析 -> LLM 分析 -> 代码生成 -> 校验 -> 输出
支持并发 LLM 调用、dry-run 模式、质量评分、覆盖矩阵。
"""

import asyncio
import json
import logging
import re
from pathlib import Path

from rich.console import Console
from rich.table import Table

from aitest.config import settings
from aitest.generator.code_renderer import extract_python_code
from aitest.generator.validator import CodeValidator, QualityScorer
from aitest.llm.base import BaseLLMClient
from aitest.llm.router import get_llm_client
from aitest.models.api_schema import APIDocument, EndpointInfo
from aitest.models.generation import (
    FileQualityScore,
    GeneratedFile,
    GenerationRequest,
    GenerationResult,
)
from aitest.models.test_spec import EndpointTestPlan, FullTestPlan, TestCaseSpec
from aitest.parsers.registry import registry as parser_registry
from aitest.prompts.analyze import render_analyze_prompt
from aitest.prompts.generate import render_conftest_prompt, render_generate_prompt

logger = logging.getLogger(__name__)
console = Console()

# 分析阶段的 system prompt
ANALYZE_SYSTEM = (
    "你是一个资深 API 测试工程师，擅长设计全面的测试用例。"
    "请严格按照要求的 JSON 格式输出。"
)

# 代码生成阶段的 system prompt
GENERATE_SYSTEM = (
    "你是一个 Python 测试代码专家，擅长编写高质量的 pytest 测试。"
    "请只输出纯 Python 代码，不要有 markdown 标记或其他说明文字。"
)

# 并发限制（防止 LLM API 限流）
MAX_CONCURRENCY = 4


class Orchestrator:
    """测试生成编排器"""

    def __init__(self, model: str = "") -> None:
        self.llm: BaseLLMClient = get_llm_client(model)
        self.validator = CodeValidator()
        self.scorer = QualityScorer()
        self._semaphore = asyncio.Semaphore(MAX_CONCURRENCY)

    async def run(
        self, request: GenerationRequest, dry_run: bool = False
    ) -> GenerationResult:
        """执行完整的生成流程"""
        result = GenerationResult()

        # 1. 解析 API 文档
        console.print(f"\n[bold blue][parse][/] {request.input_file.name}")
        try:
            api_doc = parser_registry.detect_and_parse(request.input_file)
        except FileNotFoundError:
            result.success = False
            result.errors.append(f"File not found: {request.input_file}")
            return result
        except Exception as e:
            result.success = False
            result.errors.append(f"Parse failed: {type(e).__name__}: {e}")
            return result

        if api_doc.endpoint_count == 0:
            result.success = False
            result.errors.append("No endpoints found in document")
            return result

        console.print(
            f"   [green][ok][/] {api_doc.title} v{api_doc.version}"
            f" ({api_doc.endpoint_count} endpoints)"
        )

        # 覆盖 base_url
        base_url = request.base_url or api_doc.base_url or "http://localhost:8080"

        # 2. LLM 分析阶段：并发分析所有端点
        console.print("\n[bold blue][analyze][/] AI analyzing endpoints...")
        test_plan = await self._analyze_all_endpoints(api_doc)
        console.print(
            f"   [green][ok][/] Test plan: {test_plan.total_cases} test cases"
        )

        # 显示覆盖矩阵
        self._print_coverage_matrix(test_plan)

        # dry-run 模式到此结束
        if dry_run:
            self._print_dry_run_plan(test_plan)
            result.success = True
            result.total_tests = test_plan.total_cases
            return result

        # 3. 生成 conftest.py
        console.print("\n[bold blue][conftest][/] Generating conftest.py...")
        conftest = await self._generate_conftest(api_doc, base_url)
        result.conftest_content = conftest

        # 4. LLM 代码生成阶段：并发生成所有端点的测试代码
        console.print("\n[bold blue][codegen][/] Generating test code...")
        generated_files = await self._generate_all_tests(test_plan, base_url)
        result.files = generated_files

        # 5. 质量评分
        for f in result.files:
            result.total_tests += f.test_count
            if f.syntax_valid:
                result.valid_tests += f.test_count

        # 6. 写入文件
        output_dir = request.output_dir
        output_dir.mkdir(parents=True, exist_ok=True)
        self._write_files(output_dir, result)
        self._write_scaffold(output_dir, base_url)

        # 7. 质量评分报告
        self._compute_quality(result)
        self._print_quality_report(result)

        result.success = True
        console.print(f"\n[bold green][done][/] Generation complete!")
        console.print(f"   Output:     {output_dir.absolute()}")
        console.print(f"   Total:      {result.total_tests} tests")
        console.print(f"   Valid:      {result.valid_tests} tests")
        console.print(f"   Syntax:     {result.validity_rate:.0%}")
        if result.gate_pass:
            console.print("   [bold green]Gate:       PASS (>70% usable)[/]")
        else:
            console.print("   [bold yellow]Gate:       NOT YET (< 70% usable)[/]")

        return result

    # ── 分析阶段 ──────────────────────────────────────────────

    async def _analyze_all_endpoints(self, api_doc: APIDocument) -> FullTestPlan:
        """并发调用 LLM 分析所有端点"""
        plan = FullTestPlan(api_title=api_doc.title)

        async def analyze_one(ep: EndpointInfo) -> tuple[EndpointInfo, EndpointTestPlan]:
            async with self._semaphore:
                return ep, await self._analyze_endpoint(ep, api_doc)

        tasks = [analyze_one(ep) for ep in api_doc.endpoints]
        results = await asyncio.gather(*tasks, return_exceptions=True)

        for r in results:
            if isinstance(r, Exception):
                logger.error("Endpoint analysis failed: %s", r)
                console.print(f"   [yellow][warn][/] {r}")
            else:
                ep, ep_plan = r
                plan.endpoint_plans.append(ep_plan)
                logger.info(
                    "Analyzed %s: %d test cases", ep.display_name, ep_plan.case_count
                )

        return plan

    async def _analyze_endpoint(
        self, endpoint: EndpointInfo, api_doc: APIDocument
    ) -> EndpointTestPlan:
        """分析单个端点"""
        # 构建参数文本
        params_text = ""
        if endpoint.parameters:
            params_lines = []
            for p in endpoint.parameters:
                req = "required" if p.required else "optional"
                params_lines.append(
                    f"- {p.name} ({p.location.value}, {req}): {p.description}"
                )
            params_text = "\n".join(params_lines)

        # 构建请求体文本
        body_text = ""
        if endpoint.request_body:
            body_text = endpoint.request_body.to_prompt_str()

        # 构建响应文本
        responses_text = ""
        if endpoint.responses:
            resp_lines = []
            for code, schema in endpoint.responses.items():
                resp_lines.append(f"### {code}\n{schema.to_prompt_str()}")
            responses_text = "\n".join(resp_lines)

        # 渲染 prompt
        user_prompt = render_analyze_prompt(
            endpoint_path=endpoint.path,
            endpoint_method=endpoint.method.value,
            endpoint_summary=endpoint.summary,
            endpoint_description=endpoint.description,
            parameters_text=params_text,
            request_body_text=body_text,
            responses_text=responses_text,
            auth_type=api_doc.auth_type.value,
        )

        # 调用 LLM
        data = await self.llm.chat_json(ANALYZE_SYSTEM, user_prompt)
        test_cases_raw = data.get("test_cases", [])

        # 解析为 TestCaseSpec
        test_cases = []
        for tc in test_cases_raw:
            try:
                test_cases.append(TestCaseSpec(**tc))
            except Exception as e:
                logger.warning("Failed to parse test case: %s", e)
                continue

        return EndpointTestPlan(
            endpoint_path=endpoint.path,
            endpoint_method=endpoint.method.value,
            test_cases=test_cases,
        )

    # ── 代码生成阶段 ──────────────────────────────────────────

    async def _generate_conftest(self, api_doc: APIDocument, base_url: str) -> str:
        """生成 conftest.py"""
        endpoints_summary = "\n".join(
            f"- {e.method.value} {e.path}: {e.summary}"
            for e in api_doc.endpoints
        )

        user_prompt = render_conftest_prompt(
            base_url=base_url,
            auth_type=api_doc.auth_type.value,
            auth_details=json.dumps(api_doc.auth_details, ensure_ascii=False),
            endpoints_summary=endpoints_summary,
        )

        try:
            raw = await self.llm.chat(GENERATE_SYSTEM, user_prompt)
        except Exception as e:
            logger.error("Failed to generate conftest.py: %s", e)
            # 返回一个最小可用的 conftest
            return self._fallback_conftest(base_url)

        code = extract_python_code(raw)
        if not code.strip():
            return self._fallback_conftest(base_url)

        valid, error = self.validator.validate(code)
        if not valid:
            logger.warning("conftest.py syntax error, attempting fix: %s", error)
            code = await self._fix_code(code, error)

        return code

    async def _generate_all_tests(
        self, plan: FullTestPlan, base_url: str
    ) -> list[GeneratedFile]:
        """并发生成所有端点的测试代码"""

        async def generate_one(
            ep_plan: EndpointTestPlan,
        ) -> GeneratedFile:
            async with self._semaphore:
                return await self._generate_endpoint_tests(ep_plan, base_url)

        tasks = [generate_one(ep) for ep in plan.endpoint_plans]
        results = await asyncio.gather(*tasks, return_exceptions=True)

        files = []
        for i, r in enumerate(results):
            if isinstance(r, Exception):
                ep = plan.endpoint_plans[i]
                name = f"{ep.endpoint_method} {ep.endpoint_path}"
                logger.error("Failed to generate tests for %s: %s", name, r)
                console.print(f"   [yellow][warn][/] {name}: {r}")
            else:
                files.append(r)

        return files

    async def _generate_endpoint_tests(
        self, ep_plan: EndpointTestPlan, base_url: str
    ) -> GeneratedFile:
        """为单个端点生成测试代码"""
        cases_json = json.dumps(
            [tc.model_dump() for tc in ep_plan.test_cases],
            ensure_ascii=False,
            indent=2,
        )

        user_prompt = render_generate_prompt(
            endpoint_path=ep_plan.endpoint_path,
            endpoint_method=ep_plan.endpoint_method,
            test_cases_json=cases_json,
            base_url=base_url,
        )

        raw = await self.llm.chat(GENERATE_SYSTEM, user_prompt)
        code = extract_python_code(raw)

        # 空响应保护
        if not code.strip():
            logger.warning(
                "LLM returned empty code for %s %s",
                ep_plan.endpoint_method,
                ep_plan.endpoint_path,
            )
            code = self._fallback_test(ep_plan)

        # 语法校验
        valid, error = self.validator.validate(code)
        if not valid:
            logger.info("Code syntax error, attempting LLM fix...")
            code = await self._fix_code(code, error)
            valid, error = self.validator.validate(code)

        test_count = self.validator.count_test_functions(code)
        filename = self._make_filename(
            ep_plan.endpoint_path, ep_plan.endpoint_method
        )

        return GeneratedFile(
            filename=filename,
            content=code,
            endpoint_path=ep_plan.endpoint_path,
            test_count=test_count,
            syntax_valid=valid,
        )

    async def _fix_code(self, code: str, error: str) -> str:
        """让 LLM 修复语法错误（最多重试 2 次）"""
        for attempt in range(settings.llm_max_retries):
            fix_prompt = self.validator.build_fix_prompt(code, error)
            try:
                raw = await self.llm.chat(GENERATE_SYSTEM, fix_prompt, temperature=0.1)
            except Exception as e:
                logger.warning("LLM fix call failed: %s", e)
                break
            code = extract_python_code(raw)
            if not code.strip():
                continue
            valid, error = self.validator.validate(code)
            if valid:
                logger.info("Code fix succeeded (attempt %d)", attempt + 1)
                return code
            logger.warning("Code fix failed (attempt %d): %s", attempt + 1, error)
        return code

    # ── 输出 ──────────────────────────────────────────────────

    def _print_coverage_matrix(self, plan: FullTestPlan) -> None:
        """打印端点 x 类别覆盖矩阵"""
        categories = ["happy_path", "error", "auth", "boundary", "validation"]
        table = Table(title="Coverage Matrix", show_lines=False)
        table.add_column("Endpoint", style="cyan", min_width=30)
        for cat in categories:
            table.add_column(cat, justify="center", min_width=6)
        table.add_column("Total", justify="center", style="bold")

        for ep in plan.endpoint_plans:
            counts = {}
            for cat in categories:
                counts[cat] = sum(
                    1 for tc in ep.test_cases if tc.category.value == cat
                )
            total = sum(counts.values())
            row = [f"{ep.endpoint_method} {ep.endpoint_path}"]
            for cat in categories:
                c = counts[cat]
                row.append(str(c) if c > 0 else "[dim]-[/]")
            row.append(str(total))
            table.add_row(*row)

        console.print(table)

    def _print_dry_run_plan(self, plan: FullTestPlan) -> None:
        """打印 dry-run 测试计划详情"""
        console.print("\n[bold blue][dry-run][/] Test Plan Details:\n")
        for ep in plan.endpoint_plans:
            console.print(
                f"  [bold]{ep.endpoint_method} {ep.endpoint_path}[/]"
                f" ({ep.case_count} cases)"
            )
            for tc in ep.test_cases:
                console.print(
                    f"    [{tc.category.value:10}] {tc.name}"
                )
                console.print(f"               {tc.description}")
            console.print()

    def _compute_quality(self, result: GenerationResult) -> None:
        """计算质量评分，填充 result 的 quality_scores / gate_pass / usable_rate"""
        scores = []
        for f in result.files:
            raw = self.scorer.score(f.content, f.endpoint_path)
            scores.append(
                FileQualityScore(
                    filename=f.filename,
                    test_count=f.test_count,
                    syntax_valid=raw["syntax_valid"],
                    has_imports=raw["has_imports"],
                    has_assertions=raw["has_assertions"],
                    has_http_method=raw["has_http_method"],
                    has_response_check=raw["has_response_check"],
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
        """打印质量评分报告"""
        table = Table(title="Quality Report", show_lines=False)
        table.add_column("File", style="cyan")
        table.add_column("Tests", justify="center")
        table.add_column("Syntax", justify="center")
        table.add_column("Imports", justify="center")
        table.add_column("Assertions", justify="center")
        table.add_column("HTTP Check", justify="center")
        table.add_column("Score", justify="center", style="bold")

        def mark(v: bool) -> str:
            return "[green]Y[/]" if v else "[red]N[/]"

        for s in result.quality_scores:
            table.add_row(
                s.filename,
                str(s.test_count),
                mark(s.syntax_valid),
                mark(s.has_imports),
                mark(s.has_assertions),
                mark(s.has_http_method),
                f"[green]{s.score}/5[/]"
                if s.usable
                else f"[yellow]{s.score}/5[/]",
            )

        console.print(table)

        usable_count = sum(1 for s in result.quality_scores if s.usable)
        total_count = len(result.quality_scores)
        console.print(
            f"\n   Usable files: {usable_count}/{total_count} ({result.usable_rate:.0%})"
        )

    @staticmethod
    def _write_files(output_dir: Path, result: GenerationResult) -> None:
        """写入生成的文件到输出目录"""
        console.print("\n[bold blue][write][/] Writing files...")
        if result.conftest_content:
            conftest_path = output_dir / "conftest.py"
            conftest_path.write_text(result.conftest_content, encoding="utf-8")
            console.print(f"   [cyan]{conftest_path.name}[/]")

        for f in result.files:
            file_path = output_dir / f.filename
            file_path.write_text(f.content, encoding="utf-8")
            status = "[green][ok][/]" if f.syntax_valid else "[yellow][!!][/]"
            console.print(f"   {status} {f.filename} ({f.test_count} tests)")

    @staticmethod
    def _write_scaffold(output_dir: Path, base_url: str) -> None:
        """写入 pytest.ini 和 requirements.txt"""
        # pytest.ini
        pytest_ini = output_dir / "pytest.ini"
        if not pytest_ini.exists():
            pytest_ini.write_text(
                "[pytest]\n"
                "testpaths = .\n"
                "python_files = test_*.py\n"
                "python_functions = test_*\n"
                f"# BASE_URL = {base_url}\n",
                encoding="utf-8",
            )
            console.print(f"   [cyan]pytest.ini[/]")

        # requirements.txt
        req_txt = output_dir / "requirements.txt"
        if not req_txt.exists():
            req_txt.write_text(
                "httpx>=0.24\npytest>=7.0\n",
                encoding="utf-8",
            )
            console.print(f"   [cyan]requirements.txt[/]")

    @staticmethod
    def _make_filename(path: str, method: str) -> str:
        """从端点路径生成文件名"""
        clean = re.sub(r"[{}]", "", path)
        clean = clean.strip("/").replace("/", "_").replace("-", "_")
        for prefix in ("api_v1_", "api_v2_", "api_", "v1_", "v2_"):
            if clean.startswith(prefix):
                clean = clean[len(prefix):]
                break
        return f"test_{clean}_{method.lower()}.py"

    @staticmethod
    def _fallback_conftest(base_url: str) -> str:
        """当 LLM 生成 conftest 失败时的后备方案"""
        return (
            '"""Auto-generated conftest.py"""\n\n'
            "import os\nimport pytest\nimport httpx\n\n\n"
            '@pytest.fixture(scope="session")\n'
            "def base_url():\n"
            f'    return os.environ.get("API_BASE_URL", "{base_url}")\n\n\n'
            '@pytest.fixture(scope="session")\n'
            "def auth_headers():\n"
            '    token = os.environ.get("API_TOKEN", "")\n'
            '    return {"Authorization": f"Bearer {token}"}\n\n\n'
            '@pytest.fixture(scope="session")\n'
            "def client(base_url, auth_headers):\n"
            "    with httpx.Client(base_url=base_url, headers=auth_headers) as c:\n"
            "        yield c\n"
        )

    @staticmethod
    def _fallback_test(ep_plan: EndpointTestPlan) -> str:
        """当 LLM 返回空内容时的后备测试模板"""
        method = ep_plan.endpoint_method.lower()
        path = ep_plan.endpoint_path
        func_name = re.sub(r"[{}/\-]", "_", path).strip("_")
        return (
            f'"""Tests for {ep_plan.endpoint_method} {path}"""\n\n'
            f"import httpx\nimport pytest\n\n\n"
            f"def test_{func_name}_{method}_placeholder("
            f"client: httpx.Client, base_url: str, auth_headers: dict):\n"
            f'    """Placeholder test - LLM generation failed, needs manual implementation"""\n'
            f'    response = client.{method}(f"{{base_url}}{path}", headers=auth_headers)\n'
            f"    assert response.status_code in [200, 201, 400, 401, 403, 404]\n"
        )
