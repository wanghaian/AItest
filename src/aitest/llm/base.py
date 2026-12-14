"""LLM 客户端抽象基类"""

from abc import ABC, abstractmethod


class BaseLLMClient(ABC):
    """LLM 客户端基类"""

    @abstractmethod
    async def chat(self, system_prompt: str, user_prompt: str, temperature: float = 0.3) -> str:
        """发送对话请求，返回文本响应"""
        ...

    @abstractmethod
    async def chat_json(self, system_prompt: str, user_prompt: str, temperature: float = 0.1) -> dict:
        """发送对话请求，期望返回 JSON"""
        ...
