"""带自动 fallback 的 LLM 客户端包装器

接收多个 LLM 客户端，依次尝试调用。当主模型失败时自动切换到下一个备选模型。
"""

import logging
import time
from typing import Optional

from aitest.llm.base import BaseLLMClient
from aitest.models.router_schema import ModelStats

logger = logging.getLogger(__name__)


class FallbackLLMClient(BaseLLMClient):
    """带 fallback 机制的 LLM 客户端

    封装多个 BaseLLMClient 实例，按顺序尝试调用。
    第一个成功返回结果的客户端将作为本次调用的最终选择。
    """

    def __init__(
        self,
        clients: list[BaseLLMClient],
        model_names: Optional[list[str]] = None,
        stats_tracker: Optional[dict[str, ModelStats]] = None,
    ) -> None:
        """初始化 FallbackLLMClient

        Args:
            clients: LLM 客户端列表，按优先级排序
            model_names: 对应每个客户端的模型名称（用于日志）
            stats_tracker: 共享的统计追踪字典（由 ModelRouter 传入）
        """
        if not clients:
            raise ValueError("至少需要一个 LLM 客户端")
        self.clients = clients
        self.model_names = model_names or [
            getattr(c, "model", f"model-{i}") for i, c in enumerate(clients)
        ]
        self._stats = stats_tracker or {}
        # 确保每个模型都有统计记录
        for name in self.model_names:
            if name not in self._stats:
                self._stats[name] = ModelStats(model_name=name)

    async def chat(
        self, system_prompt: str, user_prompt: str, temperature: float = 0.3
    ) -> str:
        """依次尝试每个客户端发送对话请求"""
        return await self._call_with_fallback("chat", system_prompt, user_prompt, temperature)

    async def chat_json(
        self, system_prompt: str, user_prompt: str, temperature: float = 0.1
    ) -> dict:
        """依次尝试每个客户端发送 JSON 对话请求"""
        return await self._call_with_fallback("chat_json", system_prompt, user_prompt, temperature)

    async def _call_with_fallback(
        self,
        method_name: str,
        system_prompt: str,
        user_prompt: str,
        temperature: float,
    ):
        """通用的 fallback 调用逻辑

        按顺序尝试每个客户端，记录调用统计。
        """
        last_error: Optional[Exception] = None

        for i, client in enumerate(self.clients):
            model_name = self.model_names[i]
            stats = self._stats.get(model_name)

            start_time = time.monotonic()
            try:
                logger.debug(
                    "尝试调用模型 %s (%s), 第 %d/%d 个",
                    model_name, method_name, i + 1, len(self.clients),
                )

                method = getattr(client, method_name)
                result = await method(system_prompt, user_prompt, temperature)

                # 记录成功
                elapsed_ms = (time.monotonic() - start_time) * 1000
                if stats:
                    stats.total_calls += 1
                    stats.successes += 1
                    stats.total_latency_ms += elapsed_ms

                if i > 0:
                    logger.info(
                        "Fallback 成功: 使用备选模型 %s (第 %d 个)", model_name, i + 1
                    )

                return result

            except Exception as e:
                elapsed_ms = (time.monotonic() - start_time) * 1000
                last_error = e

                # 记录失败
                if stats:
                    stats.total_calls += 1
                    stats.failures += 1

                logger.warning(
                    "模型 %s 调用失败 (%.0fms): %s", model_name, elapsed_ms, str(e)
                )

                # 如果还有下一个模型，继续尝试
                if i < len(self.clients) - 1:
                    logger.info("切换到下一个备选模型...")
                    continue

        # 所有模型都失败了
        raise RuntimeError(
            f"所有 {len(self.clients)} 个模型均调用失败, "
            f"最后一个错误: {last_error}"
        ) from last_error
