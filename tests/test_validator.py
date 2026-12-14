"""测试 validator 模块（CodeValidator + QualityScorer）"""

from aitest.generator.validator import CodeValidator, QualityScorer


class TestCodeValidator:
    """测试语法校验"""

    def test_valid_code(self):
        """合法代码通过校验"""
        code = "import pytest\n\ndef test_foo():\n    assert True\n"
        valid, error = CodeValidator.validate(code)
        assert valid is True
        assert error == ""

    def test_syntax_error(self):
        """语法错误被检测"""
        code = "def test_bad(\n    assert True\n"
        valid, error = CodeValidator.validate(code)
        assert valid is False
        assert "语法错误" in error

    def test_empty_code(self):
        """空代码通过校验（空模块合法）"""
        valid, error = CodeValidator.validate("")
        assert valid is True

    def test_count_test_functions(self):
        """正确统计 test_ 函数数量"""
        code = (
            "def test_a(): pass\n"
            "def test_b(): pass\n"
            "def helper(): pass\n"
            "def test_c(): pass\n"
        )
        assert CodeValidator.count_test_functions(code) == 3

    def test_count_zero_when_syntax_error(self):
        """语法错误时返回 0"""
        code = "def test_bad(\n"
        assert CodeValidator.count_test_functions(code) == 0

    def test_count_zero_no_tests(self):
        """没有测试函数时返回 0"""
        code = "def helper(): pass\n"
        assert CodeValidator.count_test_functions(code) == 0

    def test_build_fix_prompt(self):
        """修复 prompt 包含代码和错误信息"""
        prompt = CodeValidator.build_fix_prompt("bad code", "SyntaxError line 1")
        assert "bad code" in prompt
        assert "SyntaxError line 1" in prompt


class TestQualityScorer:
    """测试质量评分器"""

    def setup_method(self):
        self.scorer = QualityScorer()

    def test_perfect_score(self):
        """高质量代码获得满分"""
        code = (
            'import httpx\nimport pytest\n\n'
            'def test_get_users(client: httpx.Client):\n'
            '    response = client.get("/users")\n'
            '    assert response.status_code == 200\n'
            '    data = response.json()\n'
            '    assert isinstance(data, list)\n'
        )
        result = self.scorer.score(code)
        assert result["syntax_valid"] is True
        assert result["has_imports"] is True
        assert result["has_assertions"] is True
        assert result["has_http_method"] is True
        assert result["has_response_check"] is True
        assert result["score"] == 5
        assert result["usable"] is True

    def test_no_imports_score(self):
        """缺少导入扣分"""
        code = (
            'def test_foo():\n'
            '    response = client.get("/api")\n'
            '    assert response.status_code == 200\n'
        )
        result = self.scorer.score(code)
        assert result["has_imports"] is False
        assert result["score"] <= 4

    def test_no_assertions_score(self):
        """缺少断言扣分"""
        code = (
            'import httpx\n\n'
            'def test_foo(client: httpx.Client):\n'
            '    response = client.get("/api")\n'
            '    print(response.status_code)\n'
        )
        result = self.scorer.score(code)
        assert result["has_assertions"] is False

    def test_no_http_method_score(self):
        """没有 HTTP 方法调用扣分"""
        code = (
            'import pytest\n\n'
            'def test_foo():\n'
            '    result = calculate(1, 2)\n'
            '    assert result == 3\n'
        )
        result = self.scorer.score(code)
        assert result["has_http_method"] is False
        assert result["has_response_check"] is False

    def test_syntax_error_score(self):
        """语法错误代码"""
        code = "def test_bad(\n    assert True\n"
        result = self.scorer.score(code)
        assert result["syntax_valid"] is False
        assert result["score"] <= 4
        # 语法错误 + 缺少导入 = 不可用
        assert result["usable"] is False

    def test_empty_code_score(self):
        """空代码评分很低"""
        result = self.scorer.score("")
        assert result["score"] <= 2
        assert result["usable"] is False

    def test_usable_threshold(self):
        """可用阈值为 >= 4 分"""
        # 4 分 = 可用
        code = (
            'import httpx\n\n'
            'def test_foo(client: httpx.Client):\n'
            '    response = client.get("/api")\n'
            '    assert response.status_code == 200\n'
        )
        result = self.scorer.score(code)
        assert result["score"] >= 4
        assert result["usable"] is True

    def test_score_with_endpoint_path(self):
        """传入 endpoint_path 不影响评分"""
        code = (
            'import httpx\nimport pytest\n\n'
            'def test_get():\n'
            '    response = client.get("/api")\n'
            '    assert response.status_code == 200\n'
        )
        r1 = self.scorer.score(code)
        r2 = self.scorer.score(code, endpoint_path="/api/users")
        assert r1["score"] == r2["score"]
