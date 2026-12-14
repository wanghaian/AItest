"""测试 Markdown 解析器"""

import tempfile
from pathlib import Path

import pytest

from aitest.parsers.markdown_parser import MarkdownParser
from aitest.models.api_schema import AuthType, HTTPMethod


def _write_md(content: str) -> Path:
    """写入临时 Markdown 文件"""
    f = tempfile.NamedTemporaryFile(suffix=".md", delete=False, mode="w", encoding="utf-8")
    f.write(content)
    f.close()
    return Path(f.name)


class TestMarkdownParser:
    """测试 Markdown 解析器"""

    def setup_method(self):
        self.parser = MarkdownParser()

    def test_can_parse_md(self):
        """识别 .md 文件"""
        path = _write_md("# API Doc")
        assert self.parser.can_parse(path) is True

    def test_can_parse_txt(self):
        """识别 .txt 文件"""
        f = tempfile.NamedTemporaryFile(suffix=".txt", delete=False, mode="w")
        f.write("some api doc")
        f.close()
        assert self.parser.can_parse(Path(f.name)) is True

    def test_cannot_parse_yaml(self):
        """不处理 .yaml 文件（留给 OpenAPI 解析器）"""
        f = tempfile.NamedTemporaryFile(suffix=".yaml", delete=False, mode="w")
        f.write("openapi: 3.0.0")
        f.close()
        assert self.parser.can_parse(Path(f.name)) is False

    def test_heading_endpoint(self):
        """从标题行提取端点"""
        md = "# My API\n\n## GET /users\n\n获取所有用户\n\n## POST /users\n\n创建用户\n"
        path = _write_md(md)
        doc = self.parser.parse(path)
        assert doc.endpoint_count == 2
        methods = {(ep.method, ep.path) for ep in doc.endpoints}
        assert (HTTPMethod.GET, "/users") in methods
        assert (HTTPMethod.POST, "/users") in methods

    def test_line_endpoint(self):
        """从独立行提取端点"""
        md = (
            "# API 文档\n\n"
            "GET /api/items - 获取项目列表\n"
            "POST /api/items - 创建项目\n"
            "DELETE /api/items/{id} - 删除项目\n"
        )
        path = _write_md(md)
        doc = self.parser.parse(path)
        assert doc.endpoint_count == 3

    def test_table_endpoint(self):
        """从表格行提取端点"""
        md = (
            "# API\n\n"
            "| 方法 | 路径 | 描述 |\n"
            "|------|------|------|\n"
            "| GET | /users | 获取用户列表 |\n"
            "| POST | /users | 创建用户 |\n"
        )
        path = _write_md(md)
        doc = self.parser.parse(path)
        assert doc.endpoint_count == 2

    def test_path_params_extraction(self):
        """路径参数正确提取"""
        md = "## GET /users/{userId}/orders/{orderId}\n"
        path = _write_md(md)
        doc = self.parser.parse(path)
        ep = doc.endpoints[0]
        param_names = {p.name for p in ep.parameters}
        assert "userId" in param_names
        assert "orderId" in param_names

    def test_colon_path_params(self):
        """:id 格式转为 {id}"""
        md = "GET /users/:id - 获取用户\n"
        path = _write_md(md)
        doc = self.parser.parse(path)
        ep = doc.endpoints[0]
        assert ep.path == "/users/{id}"

    def test_detect_bearer_auth(self):
        """检测 Bearer 认证"""
        md = (
            "# API\n\n"
            "## 认证\n"
            "使用 Bearer Token 进行身份认证。\n"
            "在 Authorization header 中携带 token。\n\n"
            "## GET /data\n"
        )
        path = _write_md(md)
        doc = self.parser.parse(path)
        assert doc.auth_type == AuthType.BEARER

    def test_extract_base_url(self):
        """提取基础 URL"""
        md = "# API\n\nBase URL: https://api.example.com/v1\n\n## GET /users\n"
        path = _write_md(md)
        doc = self.parser.parse(path)
        assert "api.example.com" in doc.base_url

    def test_extract_title(self):
        """提取文档标题"""
        md = "# 用户管理 API\n\n## GET /users\n"
        path = _write_md(md)
        doc = self.parser.parse(path)
        assert doc.title == "用户管理 API"

    def test_empty_document(self):
        """空文档返回 0 个端点"""
        path = _write_md("这是一段没有 API 信息的文字。\n")
        doc = self.parser.parse(path)
        assert doc.endpoint_count == 0

    def test_post_has_request_body(self):
        """POST 方法自动关联请求体"""
        md = "## POST /items\n\n创建新项目\n"
        path = _write_md(md)
        doc = self.parser.parse(path)
        ep = doc.endpoints[0]
        assert ep.request_body is not None

    def test_get_no_request_body(self):
        """GET 方法无请求体"""
        md = "## GET /items\n"
        path = _write_md(md)
        doc = self.parser.parse(path)
        ep = doc.endpoints[0]
        assert ep.request_body is None

    def test_dedup_endpoints(self):
        """重复的端点自动去重"""
        md = (
            "## GET /users\n\n获取用户\n\n"
            "GET /users - 获取用户列表\n"
        )
        path = _write_md(md)
        doc = self.parser.parse(path)
        assert doc.endpoint_count == 1
