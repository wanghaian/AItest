"""测试 LLM JSON 提取逻辑"""

import pytest

from aitest.llm.openai_compat import OpenAICompatClient


class TestExtractJson:
    """测试 _extract_json 方法的各种 LLM 响应格式"""

    def test_pure_json(self):
        """纯 JSON 字符串"""
        text = '{"test_cases": [{"name": "test_1"}]}'
        result = OpenAICompatClient._extract_json(text)
        assert result == {"test_cases": [{"name": "test_1"}]}

    def test_json_code_block(self):
        """```json 代码块"""
        text = '这是分析结果：\n```json\n{"test_cases": []}\n```\n请查看。'
        result = OpenAICompatClient._extract_json(text)
        assert result == {"test_cases": []}

    def test_plain_code_block(self):
        """无语言标记的代码块"""
        text = '```\n{"key": "value"}\n```'
        result = OpenAICompatClient._extract_json(text)
        assert result == {"key": "value"}

    def test_json_with_surrounding_text(self):
        """JSON 前后有文字说明"""
        text = '以下是测试计划：\n{"test_cases": [{"name": "test_ok"}]}\n以上就是全部。'
        result = OpenAICompatClient._extract_json(text)
        assert result == {"test_cases": [{"name": "test_ok"}]}

    def test_nested_json(self):
        """嵌套的 JSON 结构"""
        text = '{"outer": {"inner": {"deep": true}}, "list": [1, 2, 3]}'
        result = OpenAICompatClient._extract_json(text)
        assert result["outer"]["inner"]["deep"] is True
        assert result["list"] == [1, 2, 3]

    def test_json_with_whitespace(self):
        """带空白的 JSON"""
        text = '  \n  {"key": "value"}  \n  '
        result = OpenAICompatClient._extract_json(text)
        assert result == {"key": "value"}

    def test_invalid_json_raises(self):
        """无效 JSON 应抛出 ValueError"""
        text = "这不是 JSON，只是普通文本。没有花括号。"
        with pytest.raises(ValueError, match="无法从 LLM 响应中解析 JSON"):
            OpenAICompatClient._extract_json(text)

    def test_multiple_code_blocks_first_valid(self):
        """多个代码块，取第一个有效的"""
        text = '```\ninvalid not json\n```\n```json\n{"valid": true}\n```'
        result = OpenAICompatClient._extract_json(text)
        assert result == {"valid": True}
