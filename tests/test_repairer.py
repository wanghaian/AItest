"""测试自动修复器 (TestRepairer)

使用 mock LLM 和 mock run_tests 测试修复循环逻辑。
"""

import asyncio
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from aitest.executor.runner import RunResult, TestCaseResult
from aitest.generator.repairer import (
    TestRepairer,
    _classify_error,
    _group_failures_by_file,
)
from aitest.models.generation import RepairReport


# ── 辅助数据 ──────────────────────────────────────────────

ORIGINAL_TEST_CODE = '''"""UI tests"""

from playwright.sync_api import Page, expect


def test_page_loads(page: Page, base_url: str):
    """Test page loads"""
    page.goto(base_url)
    expect(page).to_have_title("Example")


def test_form_submit(page: Page, base_url: str):
    """Test form submit"""
    page.goto(base_url)
    page.locator("#username").fill("test")
    page.locator("#submit").click()
    expect(page.locator(".success")).to_be_visible()
'''

REPAIRED_TEST_CODE = '''"""UI tests"""

from playwright.sync_api import Page, expect


def test_page_loads(page: Page, base_url: str):
    """Test page loads"""
    page.goto(base_url)
    assert page.title() != ""


def test_form_submit(page: Page, base_url: str):
    """Test form submit"""
    page.goto(base_url)
    username = page.locator("#username")
    if username.is_visible():
        username.fill("test")
        page.locator("#submit").click()
    assert True
'''


def _make_run_result(passed: int = 1, failed: int = 1, failures: list | None = None) -> RunResult:
    """创建测试执行结果"""
    cases = []
    for i in range(passed):
        cases.append(TestCaseResult(
            nodeid=f"test_ui.py::test_passed_{i}",
            outcome="passed",
            duration=1.0,
        ))
    if failures is None:
        failures = [("test_ui.py::test_form_submit", "TimeoutError: element is not visible")]
    for nodeid, msg in failures:
        cases.append(TestCaseResult(
            nodeid=nodeid,
            outcome="failed",
            duration=30.0,
            message=msg,
        ))
    return RunResult(
        success=failed == 0,
        total=passed + failed,
        passed=passed,
        failed=failed,
        error=0,
        duration=31.0,
        test_cases=cases,
    )


# ── 错误分类测试 ──────────────────────────────────────────

class TestClassifyError:
    """测试错误分类"""

    def test_element_not_visible(self):
        msg = "TimeoutError: Locator.fill: Timeout 30000ms exceeded. element is not visible"
        assert _classify_error(msg) == "ElementNotVisible"

    def test_selector_timeout(self):
        msg = "TimeoutError: waiting for locator('#nonexist')"
        assert _classify_error(msg) == "SelectorTimeout"

    def test_generic_timeout(self):
        msg = "TimeoutError: page.goto: Timeout 30000ms exceeded"
        assert _classify_error(msg) == "Timeout"

    def test_strict_mode(self):
        msg = 'strict mode violation: locator("text=Submit") resolved to 2 elements'
        assert _classify_error(msg) == "StrictModeViolation"

    def test_assertion_error(self):
        msg = "AssertionError: expected True"
        assert _classify_error(msg) == "AssertionError"

    def test_runtime_error(self):
        msg = "ValueError: something went wrong"
        assert _classify_error(msg) == "RuntimeError"

    def test_locator_error(self):
        msg = "Error: locator.click: Target closed"
        assert _classify_error(msg) == "LocatorError"


# ── 失败分组测试 ──────────────────────────────────────────

class TestGroupFailures:
    """测试按文件分组失败"""

    def test_group_basic(self, tmp_path):
        """正确按文件分组"""
        test_file = tmp_path / "test_ui.py"
        test_file.write_text("# test", encoding="utf-8")

        result = _make_run_result(
            passed=1, failed=2,
            failures=[
                ("test_ui.py::test_a", "TimeoutError: not visible"),
                ("test_ui.py::test_b", "AssertionError: mismatch"),
            ],
        )
        groups = _group_failures_by_file(result, tmp_path)
        assert len(groups) == 1
        file_path = list(groups.keys())[0]
        assert file_path.name == "test_ui.py"
        assert len(groups[file_path]) == 2

    def test_group_no_failures(self, tmp_path):
        """无失败时返回空"""
        result = _make_run_result(passed=3, failed=0, failures=[])
        groups = _group_failures_by_file(result, tmp_path)
        assert len(groups) == 0

    def test_group_missing_file(self, tmp_path):
        """找不到测试文件时跳过"""
        result = _make_run_result(
            passed=0, failed=1,
            failures=[("nonexist.py::test_x", "error")],
        )
        groups = _group_failures_by_file(result, tmp_path)
        assert len(groups) == 0


# ── 修复器核心测试 ────────────────────────────────────────

class TestTestRepairer:
    """测试修复器核心逻辑"""

    def _make_repairer(self) -> TestRepairer:
        """创建带 mock LLM 的修复器"""
        repairer = TestRepairer.__new__(TestRepairer)
        repairer.llm = AsyncMock()
        repairer.validator = MagicMock()
        return repairer

    @pytest.mark.asyncio
    async def test_repair_file_success(self, tmp_path):
        """成功修复文件"""
        test_file = tmp_path / "test_ui.py"
        test_file.write_text(ORIGINAL_TEST_CODE, encoding="utf-8")

        repairer = self._make_repairer()
        repairer.llm.chat = AsyncMock(return_value=REPAIRED_TEST_CODE)
        repairer.validator.validate = MagicMock(return_value=(True, ""))
        repairer.validator.count_test_functions = MagicMock(return_value=2)

        failures = [{"name": "test_form_submit", "error_type": "ElementNotVisible",
                      "message": "element is not visible"}]
        result = await repairer._repair_file(test_file, failures)

        assert result.fixed_count > 0
        # 文件应已被写入修复后的代码
        new_code = test_file.read_text(encoding="utf-8")
        assert "if username.is_visible" in new_code

    @pytest.mark.asyncio
    async def test_repair_file_syntax_error_rollback(self, tmp_path):
        """修复后语法错误应回滚"""
        test_file = tmp_path / "test_ui.py"
        test_file.write_text(ORIGINAL_TEST_CODE, encoding="utf-8")

        repairer = self._make_repairer()
        repairer.llm.chat = AsyncMock(return_value="invalid python code (((")
        repairer.validator.validate = MagicMock(return_value=(False, "SyntaxError"))
        repairer.validator.count_test_functions = MagicMock(return_value=0)

        with patch("aitest.generator.repairer.extract_python_code",
                    return_value="invalid python code ((("):
            failures = [{"name": "test_x", "error_type": "Timeout", "message": "timeout"}]
            result = await repairer._repair_file(test_file, failures)

        assert result.fixed_count == 0
        # 原始文件应未被修改
        assert test_file.read_text(encoding="utf-8") == ORIGINAL_TEST_CODE

    @pytest.mark.asyncio
    async def test_repair_file_test_count_decrease_rollback(self, tmp_path):
        """修复后测试函数减少应回滚"""
        test_file = tmp_path / "test_ui.py"
        test_file.write_text(ORIGINAL_TEST_CODE, encoding="utf-8")

        repairer = self._make_repairer()
        repairer.llm.chat = AsyncMock(return_value="def test_only_one(): pass")
        repairer.validator.validate = MagicMock(return_value=(True, ""))
        # 原文件 2 个函数，修复后只有 1 个
        repairer.validator.count_test_functions = MagicMock(side_effect=[2, 1])

        with patch("aitest.generator.repairer.extract_python_code",
                    return_value="def test_only_one(): pass"):
            failures = [{"name": "test_x", "error_type": "Timeout", "message": "timeout"}]
            result = await repairer._repair_file(test_file, failures)

        assert result.fixed_count == 0

    @pytest.mark.asyncio
    async def test_repair_file_llm_failure(self, tmp_path):
        """LLM 调用失败应保持原样"""
        test_file = tmp_path / "test_ui.py"
        test_file.write_text(ORIGINAL_TEST_CODE, encoding="utf-8")

        repairer = self._make_repairer()
        repairer.llm.chat = AsyncMock(side_effect=Exception("API error"))

        failures = [{"name": "test_x", "error_type": "Timeout", "message": "timeout"}]
        result = await repairer._repair_file(test_file, failures)

        assert result.fixed_count == 0
        assert result.remaining_failures == 1

    @pytest.mark.asyncio
    async def test_repair_loop_all_pass(self, tmp_path):
        """初始全部通过时不修复"""
        all_pass = RunResult(
            success=True, total=3, passed=3, failed=0, error=0,
            duration=1.0, test_cases=[],
        )
        repairer = self._make_repairer()

        with patch("aitest.generator.repairer.run_tests", return_value=all_pass):
            report = await repairer.repair_loop(tmp_path, max_rounds=3)

        assert report.initial_failed == 0
        assert report.final_passed == 3
        assert report.rounds_completed == 0

    @pytest.mark.asyncio
    async def test_repair_loop_improves(self, tmp_path):
        """修复循环应提升通过率"""
        test_file = tmp_path / "test_ui.py"
        test_file.write_text(ORIGINAL_TEST_CODE, encoding="utf-8")

        # 第一次: 1 passed, 1 failed; 第二次: 2 passed, 0 failed
        run1 = _make_run_result(passed=1, failed=1)
        run2 = RunResult(
            success=True, total=2, passed=2, failed=0, error=0,
            duration=2.0, test_cases=[
                TestCaseResult(nodeid="test_ui.py::test_page_loads", outcome="passed"),
                TestCaseResult(nodeid="test_ui.py::test_form_submit", outcome="passed"),
            ],
        )

        repairer = self._make_repairer()
        repairer.llm.chat = AsyncMock(return_value=REPAIRED_TEST_CODE)
        repairer.validator.validate = MagicMock(return_value=(True, ""))
        repairer.validator.count_test_functions = MagicMock(return_value=2)

        with patch("aitest.generator.repairer.run_tests", side_effect=[run1, run2]):
            report = await repairer.repair_loop(tmp_path, max_rounds=3)

        assert report.initial_passed == 1
        assert report.initial_failed == 1
        assert report.final_passed == 2
        assert report.final_failed == 0
        assert report.total_fixed == 1

    @pytest.mark.asyncio
    async def test_repair_loop_no_improvement_stops(self, tmp_path):
        """无改善时提前停止"""
        test_file = tmp_path / "test_ui.py"
        test_file.write_text(ORIGINAL_TEST_CODE, encoding="utf-8")

        # 两轮结果相同: 都是 1 passed, 1 failed
        run_same = _make_run_result(passed=1, failed=1)

        repairer = self._make_repairer()
        repairer.llm.chat = AsyncMock(return_value=REPAIRED_TEST_CODE)
        repairer.validator.validate = MagicMock(return_value=(True, ""))
        repairer.validator.count_test_functions = MagicMock(return_value=2)

        with patch("aitest.generator.repairer.run_tests", return_value=run_same):
            report = await repairer.repair_loop(tmp_path, max_rounds=5)

        # 应该在 2 轮后停止（第 1 轮修复 + 重跑发现没改善）
        assert report.rounds_completed <= 2


class TestRepairReport:
    """测试修复报告模型"""

    def test_pass_rate(self):
        report = RepairReport(final_passed=7, final_failed=3, final_total=10)
        assert report.pass_rate == 0.7

    def test_total_fixed(self):
        report = RepairReport(initial_failed=5, final_failed=2, final_total=10)
        assert report.total_fixed == 3

    def test_empty_report(self):
        report = RepairReport()
        assert report.pass_rate == 0.0
        assert report.total_fixed == 0
