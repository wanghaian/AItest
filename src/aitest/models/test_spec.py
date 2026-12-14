"""测试用例规格模型

LLM 分析端点后输出的结构化测试计划。
"""

from enum import Enum

from pydantic import BaseModel, Field


class TestCategory(str, Enum):
    """测试用例类别"""
    HAPPY_PATH = "happy_path"       # 正常场景
    ERROR_HANDLING = "error"        # 错误处理
    BOUNDARY = "boundary"           # 边界条件
    AUTH = "auth"                   # 认证相关
    VALIDATION = "validation"       # 参数校验


class TestCaseSpec(BaseModel):
    """单个测试用例的规格"""
    name: str                       # 测试函数名，如 test_search_flights_success
    description: str                # 测试意图描述
    category: TestCategory = TestCategory.HAPPY_PATH
    method: str                     # HTTP 方法
    path: str                       # 请求路径
    headers: dict[str, object] = Field(default_factory=dict)
    query_params: dict[str, object] = Field(default_factory=dict)
    request_body: dict[str, object] | None = None
    expected_status: int = 200
    expected_response_fields: list[str] = Field(default_factory=list)
    assertions: list[str] = Field(default_factory=list)  # 自然语言描述的断言


class EndpointTestPlan(BaseModel):
    """单个端点的测试计划"""
    endpoint_path: str
    endpoint_method: str
    test_cases: list[TestCaseSpec] = Field(default_factory=list)

    @property
    def case_count(self) -> int:
        return len(self.test_cases)


class FullTestPlan(BaseModel):
    """完整的测试计划"""
    api_title: str = ""
    endpoint_plans: list[EndpointTestPlan] = Field(default_factory=list)

    @property
    def total_cases(self) -> int:
        return sum(p.case_count for p in self.endpoint_plans)
