"""OpenAI 兼容客户端

通过 OpenAI SDK 调用阿里云百炼（DashScope）、DeepSeek、GPT-4 等兼容接口。
"""

import json
import logging

import httpx
from openai import AsyncOpenAI

from aitest.llm.base import BaseLLMClient

logger = logging.getLogger(__name__)


class OpenAICompatClient(BaseLLMClient):
    """OpenAI 兼容协议客户端"""

    def __init__(
        self,
        api_key: str,
        base_url: str,
        model: str,
        max_tokens: int = 4096,
        max_retries: int = 2,
    ) -> None:
        self.model = model
        self.max_tokens = max_tokens
        self._client = AsyncOpenAI(
            api_key=api_key,
            base_url=base_url,
            max_retries=max_retries,
            timeout=httpx.Timeout(60.0, connect=10.0),
        )

    async def chat(self, system_prompt: str, user_prompt: str, temperature: float = 0.3) -> str:
        """发送对话请求"""
        logger.debug("LLM 请求: model=%s, temperature=%.1f", self.model, temperature)
        response = await self._client.chat.completions.create(
            model=self.model,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            temperature=temperature,
            max_tokens=self.max_tokens,
        )
        if not response.choices:
            raise ValueError(f"LLM 返回空响应 (model={self.model})，可能是内容审核或限流")
        content = response.choices[0].message.content or ""
        logger.debug("LLM 响应长度: %d 字符", len(content))
        return content

    async def chat_json(self, system_prompt: str, user_prompt: str, temperature: float = 0.1) -> dict:
        """发送对话请求，解析 JSON 响应"""
        raw = await self.chat(system_prompt, user_prompt, temperature)
        # 尝试从 markdown 代码块中提取 JSON
        return self._extract_json(raw)

    @staticmethod
    def _extract_json(text: str) -> dict:
        """从 LLM 响应中提取 JSON（支持 markdown 代码块）"""
        # 先尝试直接解析
        text = text.strip()
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            pass

        # 尝试提取 ```json ... ``` 代码块
        if "```" in text:
            blocks = text.split("```")
            for i, block in enumerate(blocks):
                if i % 2 == 1:  # 奇数索引是代码块内容
                    content = block.strip()
                    # 去掉语言标记（如 json）
                    if content.startswith("json"):
                        content = content[4:].strip()
                    try:
                        return json.loads(content)
                    except json.JSONDecodeError:
                        continue

        # 最后尝试找到第一个 { 和最后一个 }
        start = text.find("{")
        end = text.rfind("}")
        if start != -1 and end != -1 and end > start:
            try:
                return json.loads(text[start:end + 1])
            except json.JSONDecodeError:
                pass

        raise ValueError(f"无法从 LLM 响应中解析 JSON:\n{text[:500]}")
