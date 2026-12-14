"""Execute reviewed local tests and load their structured results."""

from dataclasses import dataclass, field
from pathlib import Path
import subprocess, sys, json
from tempfile import TemporaryDirectory


@dataclass
class TestCaseResult:
    __test__ = False
    nodeid: str
    outcome: str
    duration: float = 0
    message: str = ""
    longrepr: str = ""


@dataclass
class RunResult:
    success: bool = True
    total: int = 0
    passed: int = 0
    failed: int = 0
    error: int = 0
    skipped: int = 0
    duration: float = 0
    test_cases: list[TestCaseResult] = field(default_factory=list)
    raw_output: str = ""


def _parse_json_report(path: Path) -> RunResult:
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
        info = doc["summary"]
        cases = []
        for item in doc["tests"]:
            parts = [item.get(stage, {}) for stage in ("setup", "call", "teardown")]
            bad = next(
                (part for part in parts if part.get("crash") or part.get("longrepr")),
                parts[1],
            )
            details = str(bad.get("longrepr", ""))
            message = bad.get("crash", {}).get("message") or details
            cases.append(
                TestCaseResult(
                    item["nodeid"],
                    item["outcome"],
                    sum(x.get("duration", 0) for x in parts),
                    message,
                    details,
                )
            )
        counts = {
            key: int(info.get(key, 0))
            for key in ("passed", "failed", "error", "skipped")
        }
        ok = not (counts["failed"] or counts["error"] or doc.get("exitcode", 0))
        return RunResult(
            success=ok,
            total=int(info.get("total", len(cases))),
            duration=float(doc.get("duration", 0)),
            test_cases=cases,
            **counts,
        )
    except (ValueError, TypeError, KeyError, AttributeError, OSError) as exc:
        return RunResult(success=False, error=1, raw_output=f"无法读取测试报告 {exc}")


def run_tests(test_dir: Path, timeout: int = 300) -> RunResult:
    root = Path(test_dir).resolve()
    if not root.is_dir():
        return RunResult(success=False, error=1, raw_output="测试目录不存在")
    with TemporaryDirectory() as tmp:
        report = Path(tmp) / "report.json"
        try:
            proc = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "pytest",
                    "-q",
                    "--json-report",
                    f"--json-report-file={report}",
                    ".",
                ],
                cwd=root,
                timeout=timeout,
                capture_output=True,
                text=True,
                errors="replace",
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            return RunResult(success=False, error=1, raw_output=str(exc))
        result = _parse_json_report(report)
        result.success = result.success and proc.returncode == 0
        if proc.returncode and not result.failed:
            result.error = max(1, result.error)
        result.raw_output += "\n" + proc.stdout + proc.stderr
        return result
