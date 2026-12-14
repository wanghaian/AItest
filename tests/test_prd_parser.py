"""PRD 解析器测试"""

from pathlib import Path

import pytest

from aitest.parsers.prd_parser import PRDParser


class TestPRDParser:
    def setup_method(self):
        self.parser = PRDParser()

    def test_parse_markdown(self, tmp_path):
        prd = tmp_path / "prd.md"
        prd.write_text("# 需求文档\n\n## 功能1\n\n用户可以搜索商品\n", encoding="utf-8")
        text = self.parser.parse(prd)
        assert "需求文档" in text
        assert "搜索商品" in text

    def test_parse_txt(self, tmp_path):
        prd = tmp_path / "prd.txt"
        prd.write_text("功能需求：用户登录\n", encoding="utf-8")
        text = self.parser.parse(prd)
        assert "用户登录" in text

    def test_parse_html_strips_tags(self, tmp_path):
        prd = tmp_path / "prd.html"
        prd.write_text(
            "<html><body><h1>需求</h1><p>用户可以注册</p></body></html>",
            encoding="utf-8",
        )
        text = self.parser.parse(prd)
        assert "<html>" not in text
        assert "用户可以注册" in text

    def test_file_not_found(self):
        with pytest.raises(FileNotFoundError):
            self.parser.parse(Path("nonexistent.md"))

    def test_unsupported_format(self, tmp_path):
        prd = tmp_path / "prd.pdf"
        prd.write_text("content", encoding="utf-8")
        with pytest.raises(ValueError, match="不支持的文件格式"):
            self.parser.parse(prd)

    def test_empty_file(self, tmp_path):
        prd = tmp_path / "empty.md"
        prd.write_text("", encoding="utf-8")
        with pytest.raises(ValueError, match="文件为空"):
            self.parser.parse(prd)

    def test_truncation(self, tmp_path):
        prd = tmp_path / "long.md"
        prd.write_text("x" * 20000, encoding="utf-8")
        text = self.parser.parse(prd)
        assert len(text) < 20000
        assert "截断" in text

    def test_normalize_whitespace(self, tmp_path):
        prd = tmp_path / "spaces.md"
        prd.write_text("a\n\n\n\n\nb\n", encoding="utf-8")
        text = self.parser.parse(prd)
        assert "\n\n\n" not in text
        assert "a\n\nb" in text


class TestExtractSections:
    def setup_method(self):
        self.parser = PRDParser()

    def test_basic_sections(self):
        text = "## 功能1\n内容1\n## 功能2\n内容2"
        sections = self.parser.extract_sections(text)
        assert "功能1" in sections
        assert "功能2" in sections
        assert sections["功能1"] == "内容1"

    def test_preamble(self):
        text = "前言内容\n## 标题\n正文"
        sections = self.parser.extract_sections(text)
        assert "_preamble" in sections
        assert "前言内容" in sections["_preamble"]

    def test_empty_text(self):
        sections = self.parser.extract_sections("")
        # 空文本只有一个空的 _preamble
        assert len(sections) <= 1
