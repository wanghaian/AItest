"""专家注册表

管理所有已注册的专家测试器。
"""

from aitest.models.expert_schema import ExpertCategory
from aitest.experts.base import ExpertTester


class ExpertRegistry:
    """专家注册表"""

    _experts: dict[ExpertCategory, type[ExpertTester]] = {}

    @classmethod
    def register(cls, expert_class: type[ExpertTester]) -> type[ExpertTester]:
        """注册专家（可用作类装饰器）"""
        # 创建临时实例获取 category
        instance = expert_class.__new__(expert_class)
        cls._experts[instance.category] = expert_class
        return expert_class

    @classmethod
    def get_expert(
        cls, category: ExpertCategory, model: str = ""
    ) -> ExpertTester:
        """获取指定类别的专家实例"""
        if category not in cls._experts:
            raise ValueError(f"Unknown expert category: {category}")
        return cls._experts[category](model=model)

    @classmethod
    def list_experts(cls) -> list[str]:
        """列出所有已注册的专家类别"""
        return [cat.value for cat in cls._experts]

    @classmethod
    def has_expert(cls, category: ExpertCategory) -> bool:
        """检查是否有指定类别的专家"""
        return category in cls._experts
