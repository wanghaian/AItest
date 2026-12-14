"""测试代码自动修复器

执行测试 → 收集失败 → LLM 分析修复 → 写回文件 → 重新执行，
迭代提升通过率。
"""

import logging
import re
from collections import defaultdict
from pathlib import Path

from rich.console import Console

from aitest.config import settings
from aitest.executor.runner import RunResult, run_tests
from aitest.generator.code_renderer import extract_python_code
from aitest.generator.validator import CodeValidator
from aitest.llm.base import BaseLLMClient
from aitest.llm.router import get_llm_client
from aitest.models.generation import RepairReport, RepairResult
from aitest.prompts.ui_prompts import REPAIR_SYSTEM, render_repair_prompt

logger = logging.getLogger(__name__)
console = Console()


def _classify_error(message: str) -> str:
    """根据错误信息分类错误类型"""
    msg_lower = message.lower()
    if "timeout" in msg_lower and "not visible" in msg_lower:
        return "ElementNotVisible"
    if "timeout" in msg_lower and "waiting for locator" in msg_lower:
        return "SelectorTimeout"
    if "timeout" in msg_lower:
        return "Timeout"
    if "strict mode violation" in msg_lower:
        return "StrictModeViolation"
    if "assertion" in msg_lower or "assert" in msg_lower:
        return "AssertionError"
    if "locator" in msg_lower:
        return "LocatorError"
    return "RuntimeError"


def _group_failures_by_file(
    run_result: RunResult, test_dir: Path
) -> dict[Path, list[dict]]:
    """将失败的测试按文件分组，并提取错误信息"""
    groups: dict[Path, list[dict]] = defaultdict(list)

    for tc in run_result.test_cases:
        if tc.outcome not in ("failed", "error"):
            continue

        # nodeid 格式: "test_file.py::test_func_name" 或 "dir/test_file.py::test_func_name"
        parts = tc.nodeid.split("::")
        if len(parts) < 2:
            continue

        # 提取文件路径和函数名
        file_rel = parts[0]
        func_name = parts[-1]

        # 构建完整文件路径
        file_path = test_dir / Path(file_rel).name
        if not file_path.exists():
            # 尝试直接用 nodeid 路径
            file_path = Path(file_rel)
            if not file_path.exists():
                logger.warning("Cannot find test file: %s", file_rel)
                continue

        groups[file_path].append({
            "name": func_name,
            "error_type": _classify_error(tc.message),
            "message": tc.message[:2000],  # 截断过长的错误信息
        })

    return dict(groups)


class TestRepairer:
    """测试代码自动修复器

    执行 run → analyze → repair → re-run 循环，
    迭代修复失败的测试用例。
    """

    def __init__(self, model: str = "") -> None:
        self.llm: BaseLLMClient = get_llm_client(model)
        self.validator = CodeValidator()

    async def repair_loop(
        self,
        test_dir: Path,
        max_rounds: int = 3,
    ) -> RepairReport:
        """主修复循环

        Args:
            test_dir: 测试目录
            max_rounds: 最大修复轮次

        Returns:
            RepairReport 修复报告
        """
        report = RepairReport()

        # 初次执行
        console.print(f"\n[bold blue][repair][/] Round 0: Running initial tests...")
        run_result = run_tests(test_dir)
        report.initial_passed = run_result.passed
        report.initial_failed = run_result.failed + run_result.error
        report.final_total = run_result.total

        self._print_run_summary(run_result, 0)

        if run_result.failed == 0 and run_result.error == 0:
            console.print("   [green]All tests passed! No repair needed.[/]")
            report.final_passed = run_result.passed
            report.final_failed = 0
            return report

        prev_passed = run_result.passed

        for round_num in range(1, max_rounds + 1):
            console.print(
                f"\n[bold blue][repair][/] Round {round_num}/{max_rounds}: "
                f"Analyzing {run_result.failed + run_result.error} failures..."
            )

            # 按文件分组失败
            failed_by_file = _group_failures_by_file(run_result, test_dir)
            if not failed_by_file:
                console.print("   [yellow]No repairable failures found.[/]")
                break

            # 修复每个文件
            round_results = []
            for filepath, failures in failed_by_file.items():
                console.print(
                    f"   Repairing {filepath.name} "
                    f"({len(failures)} failures)..."
                )
                result = await self._repair_file(filepath, failures)
                round_results.append(result)
                if result.fixed_count > 0:
                    console.print(
                        f"   [green][ok][/] Wrote repaired {filepath.name}"
                    )
                else:
                    console.print(
                        f"   [yellow][skip][/] No changes for {filepath.name}"
                    )

            report.file_results.extend(round_results)
            report.rounds_completed = round_num

            # 如果没有文件被修改，停止
            if not any(r.fixed_count > 0 for r in round_results):
                console.print("   [yellow]No repairs made this round, stopping.[/]")
                break

            # 重新执行
            console.print(
                f"\n[bold blue][repair][/] Round {round_num}: Re-running tests..."
            )
            run_result = run_tests(test_dir)
            self._print_run_summary(run_result, round_num)

            # 如果全部通过，提前退出
            if run_result.failed == 0 and run_result.error == 0:
                console.print("   [bold green]All tests passed![/]")
                break

            # 如果通过数没有增加，停止
            if run_result.passed <= prev_passed:
                console.print(
                    "   [yellow]No improvement this round, stopping.[/]"
                )
                break

            prev_passed = run_result.passed

        # 填充最终结果
        report.final_passed = run_result.passed
        report.final_failed = run_result.failed + run_result.error
        report.final_total = run_result.total

        self._print_repair_report(report)
        return report

    async def _repair_file(
        self, filepath: Path, failures: list[dict]
    ) -> RepairResult:
        """修复单个测试文件

        读取源码 → LLM 修复 → 语法校验 → 写回文件
        如果修复失败则回滚。
        """
        result = RepairResult(
            filename=filepath.name,
            original_failures=len(failures),
        )

        # 读取原始代码
        original_code = filepath.read_text(encoding="utf-8")
        original_test_count = self.validator.count_test_functions(original_code)

        # 构建修复 prompt
        user_prompt = render_repair_prompt(
            test_code=original_code,
            failures=failures,
        )

        # 调用 LLM
        try:
            raw = await self.llm.chat(
                REPAIR_SYSTEM, user_prompt, temperature=0.2
            )
        except Exception as e:
            logger.error("LLM repair call failed: %s", e)
            result.remaining_failures = len(failures)
            return result

        repaired_code = extract_python_code(raw)
        if not repaired_code.strip():
            logger.warning("LLM returned empty repair for %s", filepath.name)
            result.remaining_failures = len(failures)
            return result

        # 语法校验
        valid, error = self.validator.validate(repaired_code)
        if not valid:
            logger.warning(
                "Repaired code has syntax error: %s, rolling back", error
            )
            result.remaining_failures = len(failures)
            return result

        # 检查测试函数数量不减少
        new_test_count = self.validator.count_test_functions(repaired_code)
        if new_test_count < original_test_count:
            logger.warning(
                "Repaired code lost tests (%d -> %d), rolling back",
                original_test_count, new_test_count,
            )
            result.remaining_failures = len(failures)
            return result

        # 检查代码确实有变化
        if repaired_code.strip() == original_code.strip():
            logger.info("No changes in repaired code for %s", filepath.name)
            result.remaining_failures = len(failures)
            return result

        # 写回文件
        filepath.write_text(repaired_code, encoding="utf-8")
        result.fixed_count = len(failures)  # 乐观估计，实际要等重新执行
        logger.info("Wrote repaired code to %s", filepath.name)

        return result

    @staticmethod
    def _print_run_summary(run_result: RunResult, round_num: int) -> None:
        """打印执行摘要"""
        color = "green" if run_result.success else "yellow"
        console.print(
            f"   [{color}]Round {round_num}:[/] "
            f"Total={run_result.total} "
            f"Passed={run_result.passed} "
            f"Failed={run_result.failed} "
            f"Error={run_result.error} "
            f"({run_result.duration:.1f}s)"
        )

    @staticmethod
    def _print_repair_report(report: RepairReport) -> None:
        """打印最终修复报告"""
        console.print(f"\n[bold]{'=' * 50}[/]")
        console.print(f"[bold]Repair Report[/]")
        console.print(f"[bold]{'=' * 50}[/]")
        console.print(f"  Rounds completed: {report.rounds_completed}")
        console.print(
            f"  Initial:  {report.initial_passed} passed, "
            f"{report.initial_failed} failed"
        )
        console.print(
            f"  Final:    {report.final_passed} passed, "
            f"{report.final_failed} failed"
        )

        if report.total_fixed > 0:
            console.print(
                f"  [bold green]Fixed: {report.total_fixed} tests[/]"
            )
        else:
            console.print("  [yellow]No tests were fixed.[/]")

        pass_rate = report.pass_rate
        color = "green" if pass_rate >= 0.7 else "yellow"
        console.print(f"  [{color}]Pass rate: {pass_rate:.0%}[/]")
