"""智能多模型路由器

根据任务类型、模型优先级、历史成功率等因素选择最优 LLM 模型。
支持自动 fallback、使用统计追踪、多模型配置。
"""

import logging
from pathlib import Path
from typing import Optional

import yaml

from aitest.llm.base import BaseLLMClient
from aitest.llm.fallback_client import FallbackLLMClient
from aitest.llm.openai_compat import OpenAICompatClient
from aitest.models.router_schema import (
    ModelConfig,
    ModelStats,
    RoutingDecision,
    TaskType,
)

logger = logging.getLogger(__name__)


class ModelRouter:
    """智能多模型路由器

    管理多个 LLM 模型配置，根据任务类型和模型状态选择最优模型。
    支持自动 fallback、成功率追踪和路由决策记录。
    """

    def __init__(self) -> None:
        # 已注册的模型配置，key 为模型名称
        self._models: dict[str, ModelConfig] = {}
        # 模型使用统计
        self._stats: dict[str, ModelStats] = {}
        # 路由决策历史（最近 100 条）
        self._history: list[RoutingDecision] = []
        self._history_limit = 100
        # 全局默认配置（从 Settings 中读取）
        self._default_api_key: str = ""
        self._default_base_url: str = ""
        self._default_max_retries: int = 2
        # fallback 开关
        self.fallback_enabled: bool = True

    def register_model(self, config: ModelConfig) -> None:
        """注册一个模型配置

        Args:
            config: 模型配置对象
        """
        self._models[config.name] = config
        if config.name not in self._stats:
            self._stats[config.name] = ModelStats(model_name=config.name)
        logger.info("注册模型: %s (优先级=%d, 任务类型=%s)", config.name, config.priority, config.task_types)

    def unregister_model(self, name: str) -> None:
        """移除一个模型配置"""
        self._models.pop(name, None)
        logger.info("移除模型: %s", name)

    def load_from_yaml(self, path: Path) -> int:
        """从 YAML 文件加载多模型配置

        Args:
            path: YAML 配置文件路径

        Returns:
            加载的模型数量
        """
        if not path.exists():
            logger.warning("模型配置文件不存在: %s", path)
            return 0

        with open(path, "r", encoding="utf-8") as f:
            data = yaml.safe_load(f) or {}

        models_data = data.get("models", [])
        count = 0
        for item in models_data:
            try:
                config = ModelConfig(**item)
                self.register_model(config)
                count += 1
            except Exception as e:
                logger.warning("解析模型配置失败: %s, 错误: %s", item.get("name", "unknown"), e)

        logger.info("从 %s 加载了 %d 个模型配置", path, count)
        return count

    def _get_candidates(self, task_type: str) -> list[ModelConfig]:
        """获取支持指定任务类型的候选模型，按优先级和成功率排序

        Args:
            task_type: 任务类型

        Returns:
            排序后的候选模型列表
        """
        candidates = []
        for config in self._models.values():
            if not config.enabled:
                continue
            if task_type in config.task_types:
                candidates.append(config)

        # 排序逻辑：优先级高的在前，优先级相同时按成功率排序
        def sort_key(cfg: ModelConfig) -> tuple:
            stats = self._stats.get(cfg.name)
            success_rate = stats.success_rate if stats else 1.0
            return (-cfg.priority, -success_rate)

        candidates.sort(key=sort_key)
        return candidates

    def select_model(self, task_type: str) -> Optional[ModelConfig]:
        """选择最优模型

        Args:
            task_type: 任务类型

        Returns:
            最优模型配置，无候选时返回 None
        """
        candidates = self._get_candidates(task_type)
        if not candidates:
            return None
        return candidates[0]

    def _create_client(self, config: ModelConfig) -> BaseLLMClient:
        """根据模型配置创建 LLM 客户端实例

        Args:
            config: 模型配置

        Returns:
            LLM 客户端实例
        """
        api_key = config.api_key or self._default_api_key
        base_url = config.base_url or self._default_base_url
        max_retries = config.max_retries if config.max_retries else self._default_max_retries

        if config.provider == "openai_compat":
            return OpenAICompatClient(
                api_key=api_key,
                base_url=base_url,
                model=config.name,
                max_tokens=config.max_tokens,
                max_retries=max_retries,
            )
        else:
            # 默认使用 OpenAI 兼容协议
            logger.warning("未知 provider '%s'，回退到 openai_compat", config.provider)
            return OpenAICompatClient(
                api_key=api_key,
                base_url=base_url,
                model=config.name,
                max_tokens=config.max_tokens,
                max_retries=max_retries,
            )

    def get_client(self, task_type: str = "") -> BaseLLMClient:
        """获取指定任务类型的最优客户端

        Args:
            task_type: 任务类型，空字符串表示通用

        Returns:
            LLM 客户端实例

        Raises:
            ValueError: 无可用模型
        """
        if not self._models:
            raise ValueError("未注册任何模型，请先调用 register_model() 或 load_from_yaml()")

        # 如果没指定任务类型，选择优先级最高的
        if not task_type:
            task_type = TaskType.GENERATE.value

        config = self.select_model(task_type)
        if config is None:
            raise ValueError(f"没有支持任务类型 '{task_type}' 的可用模型")

        # 记录路由决策
        decision = RoutingDecision(
            task_type=task_type,
            selected_model=config.name,
            reason=f"优先级={config.priority}",
        )
        self._record_decision(decision)

        return self._create_client(config)

    def get_client_with_fallback(self, task_type: str = "") -> BaseLLMClient:
        """获取带自动 fallback 的客户端

        返回一个 FallbackLLMClient，它封装了所有候选模型，
        当主模型失败时自动切换到备选模型。

        Args:
            task_type: 任务类型

        Returns:
            FallbackLLMClient 实例
        """
        if not self._models:
            raise ValueError("未注册任何模型，请先调用 register_model() 或 load_from_yaml()")

        if not task_type:
            task_type = TaskType.GENERATE.value

        candidates = self._get_candidates(task_type)
        if not candidates:
            raise ValueError(f"没有支持任务类型 '{task_type}' 的可用模型")

        clients = []
        model_names = []
        fallback_names = []

        for config in candidates:
            clients.append(self._create_client(config))
            model_names.append(config.name)
            if len(clients) > 1:
                fallback_names.append(config.name)

        # 记录路由决策
        decision = RoutingDecision(
            task_type=task_type,
            selected_model=model_names[0],
            fallback_models=fallback_names,
            reason=f"fallback 链: {' -> '.join(model_names)}",
        )
        self._record_decision(decision)

        logger.debug(
            "创建 fallback 客户端: 任务=%s, 模型链=%s",
            task_type, " -> ".join(model_names),
        )

        return FallbackLLMClient(
            clients=clients,
            model_names=model_names,
            stats_tracker=self._stats,
        )

    def get_stats(self, model_name: Optional[str] = None) -> dict[str, ModelStats]:
        """获取模型使用统计

        Args:
            model_name: 指定模型名称，None 返回所有

        Returns:
            模型名 -> 统计数据 的字典
        """
        if model_name:
            stats = self._stats.get(model_name)
            return {model_name: stats} if stats else {}
        return dict(self._stats)

    def get_history(self, limit: int = 20) -> list[RoutingDecision]:
        """获取最近的路由决策记录

        Args:
            limit: 返回条数

        Returns:
            路由决策列表
        """
        return list(self._history[-limit:])

    def _record_decision(self, decision: RoutingDecision) -> None:
        """记录路由决策"""
        self._history.append(decision)
        if len(self._history) > self._history_limit:
            self._history = self._history[-self._history_limit:]

    @classmethod
    def from_settings(cls) -> "ModelRouter":
        """从项目 Settings 创建路由器，自动注册默认模型

        读取 config.settings 中的 LLM 配置，注册主模型和 fallback 模型。
        如果存在 models.yaml 配置文件，也会加载其中的模型。

        Returns:
            初始化好的 ModelRouter 实例
        """
        from aitest.config import settings

        router = cls()
        router._default_api_key = settings.llm_api_key
        router._default_base_url = settings.llm_base_url
        router._default_max_retries = settings.llm_max_retries
        router.fallback_enabled = settings.llm_fallback_enabled

        # 注册主模型（最高优先级）
        primary = ModelConfig(
            name=settings.llm_model,
            provider="openai_compat",
            api_key=settings.llm_api_key,
            base_url=settings.llm_base_url,
            max_tokens=settings.llm_max_tokens,
            max_retries=settings.llm_max_retries,
            priority=100,
            task_types=[t.value for t in TaskType],
        )
        router.register_model(primary)

        # 注册 fallback 模型（较低优先级）
        if settings.llm_fallback_model and settings.llm_fallback_model != settings.llm_model:
            fallback = ModelConfig(
                name=settings.llm_fallback_model,
                provider="openai_compat",
                api_key=settings.llm_api_key,
                base_url=settings.llm_base_url,
                max_tokens=settings.llm_max_tokens,
                max_retries=settings.llm_max_retries,
                priority=50,
                task_types=[t.value for t in TaskType],
            )
            router.register_model(fallback)

        # 尝试加载外部多模型配置
        models_config_path = Path(settings.llm_models_config)
        if not models_config_path.is_absolute():
            models_config_path = Path.cwd() / models_config_path
        if models_config_path.exists():
            router.load_from_yaml(models_config_path)

        return router


# ============================================================
# 全局实例和兼容函数
# ============================================================

# 延迟初始化的全局路由器
_global_router: Optional[ModelRouter] = None


def get_router() -> ModelRouter:
    """获取全局 ModelRouter 实例（延迟初始化）"""
    global _global_router
    if _global_router is None:
        _global_router = ModelRouter.from_settings()
    return _global_router


def get_llm_client(model: str = "") -> BaseLLMClient:
    """获取 LLM 客户端实例（兼容旧代码）

    保留原有接口签名，内部通过路由器实现。

    Args:
        model: 指定模型名称，空则使用配置默认值
    """
    from aitest.config import settings

    if model:
        # 指定了具体模型名，直接创建客户端
        return OpenAICompatClient(
            api_key=settings.llm_api_key,
            base_url=settings.llm_base_url,
            model=model,
            max_tokens=settings.llm_max_tokens,
            max_retries=settings.llm_max_retries,
        )

    # 未指定模型时，尝试使用路由器（带 fallback）
    try:
        router = get_router()
        if router.fallback_enabled and len(router._models) > 1:
            return router.get_client_with_fallback()
        return router.get_client()
    except Exception:
        # 路由器初始化失败时回退到简单模式
        logger.debug("路由器不可用，回退到直接创建客户端")
        return OpenAICompatClient(
            api_key=settings.llm_api_key,
            base_url=settings.llm_base_url,
            model=settings.llm_model,
            max_tokens=settings.llm_max_tokens,
            max_retries=settings.llm_max_retries,
        )
