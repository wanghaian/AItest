"""路由器相关数据模型

定义多模型路由所需的配置、统计、决策等数据结构。
"""

from enum import Enum
from typing import Optional

from pydantic import BaseModel, Field


class TaskType(str, Enum):
    """任务类型枚举，用于模型路由选择"""

    ANALYZE = "analyze"        # API/代码分析
    GENERATE = "generate"      # 测试代码生成
    SECURITY = "security"      # 安全测试
    UI = "ui"                  # UI 测试生成
    REPAIR = "repair"          # 测试修复
    PRD = "prd"                # PRD 文档解析


class ModelConfig(BaseModel):
    """单个模型的配置"""

    name: str = Field(..., description="模型名称，如 qwen-plus")
    provider: str = Field(default="openai_compat", description="提供商类型")
    api_key: str = Field(default="", description="API 密钥，空则使用全局配置")
    base_url: str = Field(default="", description="API 地址，空则使用全局配置")
    max_tokens: int = Field(default=4096, description="最大输出 token 数")
    max_retries: int = Field(default=2, description="最大重试次数")
    cost_per_1k: float = Field(default=0.0, description="每 1k token 费用（用于成本优化）")
    task_types: list[str] = Field(
        default_factory=lambda: [t.value for t in TaskType],
        description="支持的任务类型列表",
    )
    priority: int = Field(default=0, description="优先级，数字越大优先级越高")
    enabled: bool = Field(default=True, description="是否启用")


class ModelStats(BaseModel):
    """模型使用统计"""

    model_name: str = Field(..., description="模型名称")
    total_calls: int = Field(default=0, description="总调用次数")
    successes: int = Field(default=0, description="成功次数")
    failures: int = Field(default=0, description="失败次数")
    total_latency_ms: float = Field(default=0.0, description="累计延迟（毫秒）")

    @property
    def success_rate(self) -> float:
        """成功率"""
        if self.total_calls == 0:
            return 1.0
        return self.successes / self.total_calls

    @property
    def avg_latency_ms(self) -> float:
        """平均延迟（毫秒）"""
        if self.successes == 0:
            return 0.0
        return self.total_latency_ms / self.successes


class RoutingDecision(BaseModel):
    """路由决策记录"""

    task_type: str = Field(..., description="任务类型")
    selected_model: str = Field(..., description="选中的模型")
    fallback_models: list[str] = Field(default_factory=list, description="备选模型列表")
    reason: str = Field(default="", description="选择原因")
    attempt: int = Field(default=1, description="当前尝试次数")
    final_model: Optional[str] = Field(default=None, description="最终使用的模型（fallback 后）")
    success: bool = Field(default=True, description="是否成功")
