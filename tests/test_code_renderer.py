"""测试 code_renderer 模块"""

from aitest.generator.code_renderer import extract_python_code


class TestExtractPythonCode:
    """测试从 LLM 响应中提取 Python 代码"""

    def test_pure_python_code(self):
        """纯 Python 代码直接返回"""
        code = 'import pytest\n\ndef test_foo():\n    assert 1 == 1\n'
        assert extract_python_code(code) == code.strip()

    def test_markdown_python_block(self):
        """提取 ```python 代码块"""
        text = (
            "这是测试代码：\n\n"
            "```python\n"
            "import pytest\n\n"
            "def test_foo():\n"
            "    assert 1 == 1\n"
            "```\n\n"
            "以上是完整代码。"
        )
        result = extract_python_code(text)
        assert "import pytest" in result
        assert "def test_foo" in result
        assert "```" not in result

    def test_markdown_plain_block(self):
        """提取 ``` 代码块（无语言标记）"""
        text = (
            "```\n"
            "import httpx\n\n"
            "def test_api():\n"
            "    pass\n"
            "```"
        )
        result = extract_python_code(text)
        assert "import httpx" in result
        assert "```" not in result

    def test_multiple_code_blocks(self):
        """多个代码块合并"""
        text = (
            "```python\nimport pytest\n```\n\n"
            "```python\ndef test_a():\n    pass\n```"
        )
        result = extract_python_code(text)
        assert "import pytest" in result
        assert "def test_a" in result

    def test_empty_input(self):
        """空输入返回空字符串"""
        assert extract_python_code("") == ""
        assert extract_python_code("   ") == ""

    def test_non_python_text(self):
        """非 Python 文本原样返回"""
        text = "这只是一段描述文字，没有代码。"
        result = extract_python_code(text)
        assert result == text
