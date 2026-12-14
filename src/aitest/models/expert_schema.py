"""专家测试模块数据模型

定义安全/无障碍/性能等专家测试的数据结构。
"""

from enum import Enum
from pathlib import Path

from pydantic import BaseModel, Field


class ExpertCategory(str, Enum):
    """专家类别"""
    SECURITY = "security"
    ACCESSIBILITY = "accessibility"
    PERFORMANCE = "performance"


class SecurityCheckType(str, Enum):
    """安全检查类型"""
    SQL_INJECTION = "sql_injection"
    XSS = "xss"
    CSRF = "csrf"
    AUTH_BYPASS = "auth_bypass"
    PARAMETER_TAMPERING = "parameter_tampering"


class ExpertFinding(BaseModel):
    """专家分析发现 -- LLM 分析阶段输出"""
    check_type: SecurityCheckType
    target: str
    risk_level: str = "medium"
    description: str = ""
    attack_vectors: list[str] = Field(default_factory=list)


class ExpertTestCaseSpec(BaseModel):
    """专家测试用例规格"""
    name: str
    description: str
    check_type: SecurityCheckType
    target_path: str
    target_method: str = "GET"
    payloads: list[str] = Field(default_factory=list)
    expected_behavior: str = ""
    assertions: list[str] = Field(default_factory=list)


class ExpertTestPlan(BaseModel):
    """专家测试计划"""
    category: ExpertCategory
    findings: list[ExpertFinding] = Field(default_factory=list)
    test_cases: list[ExpertTestCaseSpec] = Field(default_factory=list)

    @property
    def total_cases(self) -> int:
        return len(self.test_cases)


class ExpertGenerationRequest(BaseModel):
    """专家测试生成请求"""
    input_file: Path
    output_dir: Path = Path("output_security")
    base_url: str = ""
    model: str = ""
    check_types: list[SecurityCheckType] = Field(
        default_factory=lambda: [SecurityCheckType.SQL_INJECTION]
    )
