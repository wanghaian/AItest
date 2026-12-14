"""SecurityQualityScorer 测试"""

import pytest

from aitest.experts.scorer import SecurityQualityScorer


# 各种质量等级的测试代码
PERFECT_SECURITY_CODE = '''\
"""Input validation tests"""

import httpx
import pytest

INVALID_PAYLOADS = ["", "  ", "invalid-input"]
DB_ERROR_PATTERNS = ["sql syntax", "ora-", "mysql", "postgres", "sqlite"]


@pytest.mark.parametrize("payload", INVALID_PAYLOADS)
def test_input_search(client: httpx.Client, base_url: str, auth_headers: dict, payload: str):
    """Test blank input in search parameter"""
    response = client.get(f"{base_url}/api/users", params={"search": payload}, headers=auth_headers)
    assert response.status_code in [400, 422, 403]
    body = response.text.lower()
    for p in DB_ERROR_PATTERNS:
        assert p not in body


def test_input_id(client: httpx.Client, base_url: str, auth_headers: dict):
    """Test blank input in ID parameter"""
    response = client.get(f"{base_url}/api/users/not-an-id", headers=auth_headers)
    assert response.status_code != 200


def test_input_body(client: httpx.Client, base_url: str, auth_headers: dict):
    """Test blank input in request body"""
    response = client.post(
        f"{base_url}/api/users",
        json={"name": ""},
        headers=auth_headers,
    )
    assert response.status_code in [400, 422]
'''

NO_IMPORTS_CODE = '''\
"""Missing imports"""

INVALID_PAYLOADS = ["", "  ", "invalid-input"]

def test_a(client, base_url, payload="invalid-input"):
    response = client.get(f"{base_url}/api")
    assert response.status_code != 200

def test_b(client, base_url):
    assert True

def test_c(client, base_url):
    assert True
'''

NO_ASSERTIONS_CODE = '''\
"""No security assertions"""

import httpx
import pytest

INVALID_PAYLOADS = ["", "  ", "invalid-input"]

def test_placeholder(client: httpx.Client, base_url: str):
    response = client.get(f"{base_url}/api/users")
    print(response.status_code)

def test_another(client: httpx.Client, base_url: str):
    pass

def test_third(client: httpx.Client, base_url: str):
    pass
'''

NO_PAYLOADS_CODE = '''\
"""No attack vectors"""

import httpx
import pytest

def test_basic(client: httpx.Client, base_url: str, auth_headers: dict):
    response = client.get(f"{base_url}/api/users", headers=auth_headers)
    assert response.status_code == 200

def test_another(client: httpx.Client, base_url: str):
    assert response.status_code == 201

def test_third(client: httpx.Client, base_url: str):
    assert True
'''

MINIMAL_CODE = '''\
"""Minimal"""

import httpx
import pytest

INVALID_PAYLOADS = ["", "  ", "invalid-input"]

def test_one(client: httpx.Client, base_url: str):
    """Just one test"""
    response = client.get(f"{base_url}/api", params={"q": "invalid-input"})
    assert response.status_code in [400, 422]
'''

SYNTAX_ERROR_CODE = '''\
def test_broken(
    assert True
'''


class TestSecurityQualityScorer:
    def setup_method(self):
        self.scorer = SecurityQualityScorer()

    def test_perfect_score(self):
        result = self.scorer.score(PERFECT_SECURITY_CODE)
        assert result["syntax_valid"] is True
        assert result["has_imports"] is True
        assert result["has_security_assertions"] is True
        assert result["has_malicious_payloads"] is True
        assert result["has_boundary_checks"] is True
        assert result["score"] == 5
        assert result["usable"] is True

    def test_syntax_error(self):
        result = self.scorer.score(SYNTAX_ERROR_CODE)
        assert result["syntax_valid"] is False
        assert result["usable"] is False

    def test_empty_code(self):
        result = self.scorer.score("")
        # ast.parse("") 成功，所以 syntax_valid=True，得 1 分
        assert result["score"] <= 1
        assert result["usable"] is False

    def test_no_imports(self):
        result = self.scorer.score(NO_IMPORTS_CODE)
        assert result["has_imports"] is False
        # 但其他维度可能通过
        assert result["has_malicious_payloads"] is True

    def test_no_security_assertions(self):
        result = self.scorer.score(NO_ASSERTIONS_CODE)
        assert result["has_security_assertions"] is False

    def test_no_payloads(self):
        result = self.scorer.score(NO_PAYLOADS_CODE)
        assert result["has_malicious_payloads"] is False

    def test_usable_threshold_4(self):
        """score >= 4 才算 usable"""
        result = self.scorer.score(PERFECT_SECURITY_CODE)
        assert result["score"] >= 4
        assert result["usable"] is True

    def test_not_usable_below_4(self):
        result = self.scorer.score(NO_ASSERTIONS_CODE)
        # 有 imports, payloads, boundary (3 tests), 但没有安全断言
        # score 应该 < 5
        assert result["score"] < 5

    def test_parametrize_counts_as_boundary(self):
        code = '''\
import httpx
import pytest

INVALID_PAYLOADS = ["", "  ", "invalid-input"]

@pytest.mark.parametrize("payload", INVALID_PAYLOADS)
def test_input(client: httpx.Client, base_url: str, payload: str):
    response = client.get(f"{base_url}/api", params={"q": payload})
    assert response.status_code in [400, 422]
'''
        result = self.scorer.score(code)
        assert result["has_boundary_checks"] is True

    def test_three_tests_counts_as_boundary(self):
        code = '''\
import httpx
import pytest

def test_a(client: httpx.Client, base_url: str):
    assert True
def test_b(client: httpx.Client, base_url: str):
    assert True
def test_c(client: httpx.Client, base_url: str):
    assert True
'''
        result = self.scorer.score(code)
        assert result["has_boundary_checks"] is True

    def test_two_tests_not_boundary(self):
        code = '''\
import httpx
import pytest

def test_a(client: httpx.Client, base_url: str):
    assert True
def test_b(client: httpx.Client, base_url: str):
    assert True
'''
        result = self.scorer.score(code)
        assert result["has_boundary_checks"] is False

    def test_minimal_usable(self):
        """只有一个 test 但有 parametrize"""
        result = self.scorer.score(MINIMAL_CODE)
        assert result["syntax_valid"] is True
        assert result["has_imports"] is True
        assert result["has_malicious_payloads"] is True
