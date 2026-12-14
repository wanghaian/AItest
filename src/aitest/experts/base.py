"""专家测试器基类

定义所有专家测试器的通用接口。
"""

from abc import ABC, abstractmethod

from aitest.models.api_schema import APIDocument
from aitest.models.expert_schema import (
    ExpertCategory,
    ExpertFinding,
    ExpertGenerationRequest,
)
from aitest.models.generation import GeneratedFile, GenerationResult


class ExpertTester(ABC):
    """专家测试器抽象基类"""

    @property
    @abstractmethod
    def category(self) -> ExpertCategory:
        """专家类别"""
        ...

    @property
    @abstractmethod
    def name(self) -> str:
        """专家名称"""
        ...

    @abstractmethod
    async def analyze(self, api_doc: APIDocument) -> list[ExpertFinding]:
        """分析 API 文档，发现安全/性能/无障碍问题"""
        ...

    @abstractmethod
    async def generate_tests(
        self,
        findings: list[ExpertFinding],
        api_doc: APIDocument,
        base_url: str,
    ) -> list[GeneratedFile]:
        """根据分析结果生成专项测试代码"""
        ...

    @abstractmethod
    async def run(
        self,
        request: ExpertGenerationRequest,
        dry_run: bool = False,
    ) -> GenerationResult:
        """完整的编排流程：解析 → 分析 → 生成 → 评分 → 输出"""
        ...
