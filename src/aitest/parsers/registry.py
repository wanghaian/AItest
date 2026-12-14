"""解析器注册与自动选择"""

from pathlib import Path

from aitest.models.api_schema import APIDocument
from aitest.parsers.base import BaseParser
from aitest.parsers.markdown_parser import MarkdownParser
from aitest.parsers.openapi_parser import OpenAPIParser


class ParserRegistry:
    """解析器注册表，自动检测并选择合适的解析器"""

    def __init__(self) -> None:
        self._parsers: list = []
        # 注册内置解析器（顺序决定优先级）
        self.register(OpenAPIParser())
        self.register(MarkdownParser())

    def register(self, parser: BaseParser) -> None:
        """注册新的解析器"""
        self._parsers.append(parser)

    def detect_and_parse(self, file_path: Path) -> APIDocument:
        """自动检测格式并解析"""
        file_path = Path(file_path)
        if not file_path.exists():
            raise FileNotFoundError(f"文件不存在: {file_path}")

        for parser in self._parsers:
            if parser.can_parse(file_path):
                return parser.parse(file_path)

        raise ValueError(
            f"无法识别文件格式: {file_path.name}。"
            f"当前支持: OpenAPI 3.x (YAML/JSON), Markdown (.md), 纯文本 (.txt)"
        )


# 全局单例
registry = ParserRegistry()
