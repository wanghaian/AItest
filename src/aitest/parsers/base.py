"""解析器抽象基类"""

from abc import ABC, abstractmethod
from pathlib import Path

from aitest.models.api_schema import APIDocument


class BaseParser(ABC):
    """API 文档解析器基类"""

    @abstractmethod
    def can_parse(self, file_path: Path) -> bool:
        """判断是否能解析该文件"""
        ...

    @abstractmethod
    def parse(self, file_path: Path) -> APIDocument:
        """解析文件，返回标准化的 APIDocument"""
        ...
