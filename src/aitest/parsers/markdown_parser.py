"""Markdown / 自由文本 API 文档解析器

从 Markdown 或纯文本文件中提取 API 端点信息。
支持多种常见格式：
- 标题行中的 HTTP 方法 + 路径（如 ## GET /api/users）
- 表格形式（| 方法 | 路径 | 描述 |）
- 键值对形式（Method: GET, Path: /api/users）
"""

import logging
import re
from pathlib import Path

from aitest.models.api_schema import (
    APIDocument,
    AuthType,
    EndpointInfo,
    FieldSchema,
    FieldType,
    HTTPMethod,
    ParameterInfo,
    ParameterLocation,
)
from aitest.parsers.base import BaseParser

logger = logging.getLogger(__name__)

# 支持的 HTTP 方法
_HTTP_METHODS = {"GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"}

# 匹配标题行中的 HTTP 方法 + 路径
# 例如：## GET /api/users 或 ### POST /items/{id}
_HEADING_ENDPOINT_RE = re.compile(
    r"^#+\s+"
    r"(?:(\d+)\.\s+)?"                    # 可选编号
    r"(GET|POST|PUT|PATCH|DELETE|HEAD|OPTIONS)"
    r"\s+"
    r"(/\S+)",                             # 路径
    re.MULTILINE | re.IGNORECASE,
)

# 匹配独立行中的 HTTP 方法 + 路径（无标题标记）
# 例如：GET /api/users - 获取用户列表
_LINE_ENDPOINT_RE = re.compile(
    r"^\s*"
    r"(GET|POST|PUT|PATCH|DELETE|HEAD|OPTIONS)"
    r"\s+"
    r"(/\S+)"
    r"(?:\s*[-–—:]\s*(.+))?$",            # 可选描述
    re.MULTILINE | re.IGNORECASE,
)

# 匹配表格行中的端点
# | GET | /api/users | 获取用户列表 |
_TABLE_ENDPOINT_RE = re.compile(
    r"\|\s*(GET|POST|PUT|PATCH|DELETE|HEAD|OPTIONS)\s*\|"
    r"\s*(/\S+)\s*\|"
    r"(?:\s*(.+?)\s*\|)?",
    re.IGNORECASE,
)

# 匹配路径中的参数（如 {id}、{userId}、:id）
_PATH_PARAM_RE = re.compile(r"\{(\w+)\}|:(\w+)")

# 匹配认证相关关键词
_AUTH_KEYWORDS = {
    "bearer": AuthType.BEARER,
    "token": AuthType.BEARER,
    "jwt": AuthType.BEARER,
    "basic auth": AuthType.BASIC,
    "api key": AuthType.API_KEY,
    "apikey": AuthType.API_KEY,
    "x-api-key": AuthType.API_KEY,
    "oauth": AuthType.OAUTH2,
    "oauth2": AuthType.OAUTH2,
}


class MarkdownParser(BaseParser):
    """Markdown / 自由文本 API 文档解析器"""

    def can_parse(self, file_path: Path) -> bool:
        """支持 .md, .txt, .text 以及无法被 OpenAPI 解析器处理的 YAML/JSON"""
        suffix = file_path.suffix.lower()
        if suffix in (".md", ".markdown", ".txt", ".text", ".rst"):
            return True
        # 对于其他文件，尝试读取看是否包含 HTTP 端点信息
        if suffix in (".yaml", ".yml", ".json"):
            return False  # 让 OpenAPI 解析器优先
        return False

    def parse(self, file_path: Path) -> APIDocument:
        """解析文件"""
        content = file_path.read_text(encoding="utf-8")
        return self.parse_text(content, source_name=file_path.stem)

    def parse_text(self, content: str, source_name: str = "API") -> APIDocument:
        """从文本内容中解析 API 文档"""
        # 提取标题
        title = self._extract_title(content) or source_name

        # 提取基本 URL
        base_url = self._extract_base_url(content) or ""

        # 提取认证类型
        auth_type = self._detect_auth_type(content)

        # 提取所有端点
        endpoints = self._extract_endpoints(content)

        if not endpoints:
            logger.warning("未从文档中提取到任何 API 端点")

        logger.info(
            "Markdown 解析完成: %s, %d 个端点", title, len(endpoints)
        )

        return APIDocument(
            title=title,
            version="1.0.0",
            description="",
            base_url=base_url,
            auth_type=auth_type,
            auth_details={},
            endpoints=endpoints,
        )

    def _extract_title(self, content: str) -> str:
        """提取文档标题（第一个一级标题）"""
        match = re.search(r"^#\s+(.+)$", content, re.MULTILINE)
        if match:
            return match.group(1).strip()
        # 尝试匹配第一行非空文本作为标题
        for line in content.split("\n"):
            line = line.strip()
            if line and not line.startswith("|") and not line.startswith("-"):
                return line[:100]
        return ""

    def _extract_base_url(self, content: str) -> str:
        """提取基础 URL"""
        # 匹配常见的 base URL 声明
        patterns = [
            r"(?:base\s*url|基础?\s*地址|host|服务器?)\s*[:：]\s*(https?://\S+)",
            r"(https?://[\w.-]+(?::\d+)?(?:/api)?(?:/v\d+)?)\s",
        ]
        for pattern in patterns:
            match = re.search(pattern, content, re.IGNORECASE)
            if match:
                url = match.group(1).rstrip("/.,;")
                return url
        return ""

    def _detect_auth_type(self, content: str) -> AuthType:
        """从文档内容中检测认证类型"""
        content_lower = content.lower()
        for keyword, auth_type in _AUTH_KEYWORDS.items():
            if keyword in content_lower:
                # 确认是在认证相关上下文中（不只是随机出现）
                auth_context_re = re.compile(
                    r"(?:auth|认证|鉴权|安全|header|authorization|token)[^.]*"
                    + re.escape(keyword),
                    re.IGNORECASE,
                )
                if auth_context_re.search(content) or keyword in ("bearer", "jwt", "oauth2"):
                    return auth_type
        return AuthType.NONE

    def _extract_endpoints(self, content: str) -> list[EndpointInfo]:
        """从文档中提取所有 API 端点"""
        endpoints: list[EndpointInfo] = []
        seen: set = set()  # 去重用

        # 策略 1: 标题行格式（## GET /path）
        for match in _HEADING_ENDPOINT_RE.finditer(content):
            method = match.group(2).upper()
            path = match.group(3)
            key = (method, path)
            if key not in seen:
                seen.add(key)
                # 在该标题之后查找描述
                start = match.end()
                desc = self._extract_section_description(content, start)
                endpoints.append(self._build_endpoint(method, path, desc))

        # 策略 2: 表格行格式
        for match in _TABLE_ENDPOINT_RE.finditer(content):
            method = match.group(1).upper()
            path = match.group(2)
            desc = (match.group(3) or "").strip()
            key = (method, path)
            if key not in seen:
                seen.add(key)
                endpoints.append(self._build_endpoint(method, path, desc))

        # 策略 3: 独立行格式（GET /path - 描述）
        for match in _LINE_ENDPOINT_RE.finditer(content):
            method = match.group(1).upper()
            path = match.group(2)
            desc = (match.group(3) or "").strip()
            key = (method, path)
            if key not in seen:
                seen.add(key)
                endpoints.append(self._build_endpoint(method, path, desc))

        return endpoints

    def _build_endpoint(
        self, method: str, path: str, description: str = ""
    ) -> EndpointInfo:
        """构建 EndpointInfo 对象"""
        # 标准化路径：将 :id 格式转为 {id}
        normalized_path = re.sub(r":(\w+)", r"{\1}", path)

        # 从路径中提取参数
        parameters = self._extract_path_params(normalized_path)

        return EndpointInfo(
            path=normalized_path,
            method=HTTPMethod(method),
            operation_id="",
            summary=description,
            description=description,
            tags=[],
            parameters=parameters,
            request_body=self._guess_request_body(method),
            request_content_type="application/json",
            responses={},
            auth_required=True,  # 默认需要认证，更安全
        )

    def _extract_path_params(self, path: str) -> list[ParameterInfo]:
        """从路径中提取路径参数"""
        params: list[ParameterInfo] = []
        for match in _PATH_PARAM_RE.finditer(path):
            name = match.group(1) or match.group(2)
            params.append(
                ParameterInfo(
                    name=name,
                    location=ParameterLocation.PATH,
                    required=True,
                    description=f"路径参数 {name}",
                    field_schema=FieldSchema(
                        name=name,
                        field_type=FieldType.STRING,
                    ),
                )
            )
        return params

    def _guess_request_body(self, method: str) -> FieldSchema | None:
        """根据 HTTP 方法猜测是否有请求体"""
        if method in ("POST", "PUT", "PATCH"):
            return FieldSchema(
                name="request_body",
                field_type=FieldType.OBJECT,
                description="请求体（从文档推断）",
            )
        return None

    def _extract_section_description(self, content: str, start: int) -> str:
        """提取标题后的描述文字（到下一个标题前）"""
        remaining = content[start:]
        # 找下一个标题
        next_heading = re.search(r"\n#+\s+", remaining)
        section = remaining[: next_heading.start()] if next_heading else remaining

        # 取第一段非空文字
        for line in section.split("\n"):
            line = line.strip()
            if line and not line.startswith("|") and not line.startswith("-") and not line.startswith("```"):
                return line[:200]
        return ""
