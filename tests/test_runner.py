"""测试执行器 runner + report"""

import json
from pathlib import Path
from unittest.mock import patch, MagicMock

import pytest

from aitest.executor.runner import RunResult, TestCaseResult, run_tests, _parse_json_report
from aitest.executor.report import generate_html_report


# ── RunResult 模型测试 ────────────────────────────────────


class TestRunResult:
    def test_defaults(self):
        r = RunResult()
        assert r.success is True
        assert r.total == 0
        assert r.test_cases == []

    def test_with_cases(self):
        r = RunResult(
            total=2, passed=1, failed=1,
            test_cases=[
                TestCaseResult(nodeid="test_a", outcome="passed"),
                TestCaseResult(nodeid="test_b", outcome="failed", message="AssertionError"),
            ],
        )
        assert len(r.test_cases) == 2
        assert r.test_cases[1].message == "AssertionError"


# ── _parse_json_report 测试 ──────────────────────────────


class TestParseJsonReport:
    def test_parses_valid_report(self, tmp_path):
        report = tmp_path / "report.json"
        report.write_text(json.dumps({
            "summary": {"total": 3, "passed": 2, "failed": 1},
            "duration": 1.5,
            "tests": [
                {"nodeid": "test_a", "outcome": "passed", "call": {"duration": 0.1}},
                {"nodeid": "test_b", "outcome": "passed", "call": {"duration": 0.2}},
                {"nodeid": "test_c", "outcome": "failed", "call": {
                    "duration": 0.3,
                    "crash": {"message": "assert 1 == 2"},
                }},
            ],
        }), encoding="utf-8")

        result = _parse_json_report(report)
        assert result.total == 3
        assert result.passed == 2
        assert result.failed == 1
        assert result.success is False
        assert len(result.test_cases) == 3
        assert result.test_cases[2].message == "assert 1 == 2"

    def test_handles_invalid_json(self, tmp_path):
        report = tmp_path / "bad.json"
        report.write_text("not json", encoding="utf-8")
        result = _parse_json_report(report)
        assert result.success is False

    def test_handles_missing_fields(self, tmp_path):
        report = tmp_path / "minimal.json"
        report.write_text(json.dumps({"summary": {}, "tests": []}), encoding="utf-8")
        result = _parse_json_report(report)
        assert result.total == 0
        assert result.success is True


# ── run_tests 测试 ───────────────────────────────────────


class TestRunTests:
    def test_nonexistent_dir(self, tmp_path):
        result = run_tests(tmp_path / "nope")
        assert result.success is False
        assert "不存在" in result.raw_output

    def test_subprocess_called(self, tmp_path):
        """验证 subprocess 正确调用"""
        test_dir = tmp_path / "tests"
        test_dir.mkdir()

        # mock subprocess.run 和 json 报告
        mock_proc = MagicMock()
        mock_proc.stdout = "collected 1 item\n"
        mock_proc.stderr = ""
        mock_proc.returncode = 0

        json_report = test_dir / ".report.json"
        report_data = {
            "summary": {"total": 1, "passed": 1},
            "duration": 0.5,
            "tests": [{"nodeid": "test_ok", "outcome": "passed", "call": {"duration": 0.1}}],
        }
        json_report.write_text(json.dumps(report_data), encoding="utf-8")

        def fake_pytest(args, **kwargs):
            dest = next(arg.split("=",1)[1] for arg in args if arg.startswith("--json-report-file="))
            Path(dest).write_bytes(json_report.read_bytes())
            return mock_proc

        with patch("aitest.executor.runner.subprocess.run", side_effect=fake_pytest):
            result = run_tests(test_dir)

        assert result.success is True
        assert result.passed == 1


# ── generate_html_report 测试 ────────────────────────────


class TestGenerateHtmlReport:
    def test_generates_html_file(self, tmp_path):
        result = RunResult(
            total=3, passed=2, failed=1, duration=1.2,
            test_cases=[
                TestCaseResult(nodeid="test_a", outcome="passed", duration=0.1),
                TestCaseResult(nodeid="test_b", outcome="passed", duration=0.2),
                TestCaseResult(nodeid="test_c", outcome="failed", duration=0.3,
                               message="assert False"),
            ],
        )
        out = tmp_path / "report.html"
        path = generate_html_report(result, out, open_browser=False)

        assert path.exists()
        html = path.read_text(encoding="utf-8")
        assert "AItest Report" in html
        assert "test_a" in html
        assert "test_c" in html
        assert "assert False" in html
        assert "66.7%" in html  # 2/3 pass rate

    def test_empty_result(self, tmp_path):
        result = RunResult()
        out = tmp_path / "empty.html"
        path = generate_html_report(result, out, open_browser=False)

        assert path.exists()
        html = path.read_text(encoding="utf-8")
        assert "0.0%" in html

    def test_all_passed(self, tmp_path):
        result = RunResult(
            total=2, passed=2, duration=0.5,
            test_cases=[
                TestCaseResult(nodeid="t1", outcome="passed", duration=0.1),
                TestCaseResult(nodeid="t2", outcome="passed", duration=0.2),
            ],
        )
        out = tmp_path / "all_pass.html"
        path = generate_html_report(result, out, open_browser=False)
        html = path.read_text(encoding="utf-8")
        assert "100.0%" in html
        assert "FAIL" not in html


def test_real_report(tmp_path):
    (tmp_path/'test_sample.py').write_text('def test_pass(): assert 2+3==5\ndef test_fail(): assert 1==2\n')
    result=run_tests(tmp_path)
    assert (result.total,result.passed,result.failed,result.success)==(2,1,1,False)
    assert result.test_cases[1].message
