"""知识库相关数据模型"""

from datetime import datetime

from pydantic import BaseModel, Field


class TestRecord(BaseModel):
    """测试记录 - 保存单次测试执行的完整信息"""

    id: int = 0
    test_id: str = ""  # 测试用例唯一标识
    endpoint: str = ""  # API 端点路径
    method: str = ""  # HTTP 方法
    outcome: str = ""  # passed / failed / error / skipped
    duration: float = 0.0  # 执行耗时（秒）
    message: str = ""  # 失败/错误信息
    metadata: dict = Field(default_factory=dict)  # 额外元数据
    created_at: str = ""  # 记录创建时间 ISO 格式


class DefectRecord(BaseModel):
    """缺陷记录 - 保存发现的缺陷信息"""

    id: int = 0
    endpoint: str = ""  # 相关 API 端点
    method: str = ""  # HTTP 方法
    defect_type: str = ""  # 缺陷类型（如 status_code_mismatch, timeout, assertion_error）
    description: str = ""  # 缺陷描述
    test_id: str = ""  # 关联的测试用例 ID
    severity: str = "medium"  # 严重级别: low / medium / high / critical
    metadata: dict = Field(default_factory=dict)
    created_at: str = ""


class QualityTrend(BaseModel):
    """质量趋势 - 按天汇总的测试质量数据"""

    date: str = ""  # 日期 YYYY-MM-DD
    total: int = 0  # 总测试数
    passed: int = 0
    failed: int = 0
    error: int = 0
    skipped: int = 0
    pass_rate: float = 0.0  # 通过率
    avg_duration: float = 0.0  # 平均耗时


class LearningInsight(BaseModel):
    """学习洞察 - 从历史数据中提取的规律"""

    endpoint: str = ""
    method: str = ""
    insight_type: str = ""  # pattern / suggestion / warning
    content: str = ""  # 洞察内容描述
    confidence: float = 0.0  # 置信度 0.0 ~ 1.0
    sample_count: int = 0  # 基于多少条数据得出
    created_at: str = ""
