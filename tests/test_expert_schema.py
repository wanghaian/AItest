"""Expert 数据模型测试"""

from pathlib import Path

import pytest

from aitest.models.expert_schema import (
    ExpertCategory,
    ExpertFinding,
    ExpertGenerationRequest,
    ExpertTestCaseSpec,
    ExpertTestPlan,
    SecurityCheckType,
)


# ── ExpertCategory 枚举 ──────────────────────────────────


class TestExpertCategory:
    def test_values(self):
        assert ExpertCategory.SECURITY == "security"
        assert ExpertCategory.ACCESSIBILITY == "accessibility"
        assert ExpertCategory.PERFORMANCE == "performance"

    def test_from_string(self):
        assert ExpertCategory("security") == ExpertCategory.SECURITY


# ── SecurityCheckType 枚举 ────────────────────────────────


class TestSecurityCheckType:
    def test_values(self):
        assert SecurityCheckType.SQL_INJECTION == "sql_injection"
        assert SecurityCheckType.XSS == "xss"
        assert SecurityCheckType.CSRF == "csrf"
        assert SecurityCheckType.AUTH_BYPASS == "auth_bypass"
        assert SecurityCheckType.PARAMETER_TAMPERING == "parameter_tampering"

    def test_from_string(self):
        assert SecurityCheckType("xss") == SecurityCheckType.XSS


# ── ExpertFinding ─────────────────────────────────────────


class TestExpertFinding:
    def test_create_minimal(self):
        f = ExpertFinding(
            check_type=SecurityCheckType.SQL_INJECTION,
            target="GET /api/users?search=",
        )
        assert f.check_type == SecurityCheckType.SQL_INJECTION
        assert f.risk_level == "medium"
        assert f.attack_vectors == []

    def test_create_full(self):
        f = ExpertFinding(
            check_type=SecurityCheckType.XSS,
            target="POST /api/comments",
            risk_level="high",
            description="User input reflected in response",
            attack_vectors=["sample-one", "sample-two"],
        )
        assert f.risk_level == "high"
        assert len(f.attack_vectors) == 2


# ── ExpertTestCaseSpec ────────────────────────────────────


class TestExpertTestCaseSpec:
    def test_create_with_defaults(self):
        tc = ExpertTestCaseSpec(
            name="test_sql_injection_search",
            description="Test SQL injection in search",
            check_type=SecurityCheckType.SQL_INJECTION,
            target_path="/api/users",
        )
        assert tc.target_method == "GET"
        assert tc.payloads == []
        assert tc.assertions == []

    def test_create_full(self):
        tc = ExpertTestCaseSpec(
            name="test_xss_comment",
            description="Test XSS in comment field",
            check_type=SecurityCheckType.XSS,
            target_path="/api/comments",
            target_method="POST",
            payloads=["sample-one"],
            expected_behavior="Server should sanitize input",
            assertions=["Response should not echo script tag"],
        )
        assert tc.target_method == "POST"
        assert len(tc.payloads) == 1


# ── ExpertTestPlan ────────────────────────────────────────


class TestExpertTestPlan:
    def test_empty_plan(self):
        plan = ExpertTestPlan(category=ExpertCategory.SECURITY)
        assert plan.total_cases == 0
        assert plan.findings == []

    def test_total_cases(self):
        plan = ExpertTestPlan(
            category=ExpertCategory.SECURITY,
            test_cases=[
                ExpertTestCaseSpec(
                    name="test_a",
                    description="A",
                    check_type=SecurityCheckType.SQL_INJECTION,
                    target_path="/api/a",
                ),
                ExpertTestCaseSpec(
                    name="test_b",
                    description="B",
                    check_type=SecurityCheckType.XSS,
                    target_path="/api/b",
                ),
            ],
        )
        assert plan.total_cases == 2


# ── ExpertGenerationRequest ───────────────────────────────


class TestExpertGenerationRequest:
    def test_defaults(self):
        req = ExpertGenerationRequest(input_file=Path("api.yaml"))
        assert req.output_dir == Path("output_security")
        assert req.base_url == ""
        assert req.model == ""
        assert len(req.check_types) == 1
        assert req.check_types[0] == SecurityCheckType.SQL_INJECTION

    def test_custom_check_types(self):
        req = ExpertGenerationRequest(
            input_file=Path("api.yaml"),
            check_types=[SecurityCheckType.SQL_INJECTION, SecurityCheckType.XSS],
        )
        assert len(req.check_types) == 2
