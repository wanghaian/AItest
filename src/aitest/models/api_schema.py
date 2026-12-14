"""标准化 API 结构模型

将不同格式的 API 文档统一为内部标准结构，供后续 LLM 分析使用。
"""

from enum import Enum

from pydantic import BaseModel, Field


class HTTPMethod(str, Enum):
    GET = "GET"
    POST = "POST"
    PUT = "PUT"
    PATCH = "PATCH"
    DELETE = "DELETE"
    HEAD = "HEAD"
    OPTIONS = "OPTIONS"


class FieldType(str, Enum):
    """字段数据类型"""
    STRING = "string"
    INTEGER = "integer"
    NUMBER = "number"
    BOOLEAN = "boolean"
    ARRAY = "array"
    OBJECT = "object"
    NULL = "null"


class ParameterLocation(str, Enum):
    """参数位置"""
    QUERY = "query"
    PATH = "path"
    HEADER = "header"
    COOKIE = "cookie"


class AuthType(str, Enum):
    """认证类型"""
    NONE = "none"
    API_KEY = "api_key"
    BEARER = "bearer"
    BASIC = "basic"
    OAUTH2 = "oauth2"


class FieldSchema(BaseModel):
    """字段 schema 定义"""
    name: str
    field_type: FieldType = FieldType.STRING
    description: str = ""
    required: bool = False
    default: object = None
    example: object = None
    enum: list[str] | None = None
    # 嵌套字段（用于 object/array 类型）
    children: list["FieldSchema"] = Field(default_factory=list)
    # array 的元素类型
    items_type: FieldType | None = None

    def to_prompt_str(self, indent: int = 0) -> str:
        """转为 prompt 友好的字符串"""
        prefix = "  " * indent
        req = "必填" if self.required else "可选"
        desc = f" - {self.description}" if self.description else ""
        line = f"{prefix}- {self.name} ({self.field_type.value}, {req}){desc}"
        if self.enum:
            line += f" [枚举: {', '.join(self.enum)}]"
        if self.example is not None:
            line += f" [示例: {self.example}]"
        lines = [line]
        for child in self.children:
            lines.append(child.to_prompt_str(indent + 1))
        return "\n".join(lines)


class ParameterInfo(BaseModel):
    """API 参数信息"""
    name: str
    location: ParameterLocation
    required: bool = False
    description: str = ""
    field_schema: FieldSchema | None = None


class EndpointInfo(BaseModel):
    """单个 API 端点的完整信息"""
    path: str
    method: HTTPMethod
    operation_id: str = ""
    summary: str = ""
    description: str = ""
    tags: list[str] = Field(default_factory=list)
    parameters: list[ParameterInfo] = Field(default_factory=list)
    request_body: FieldSchema | None = None
    request_content_type: str = "application/json"
    responses: dict[str, FieldSchema] = Field(default_factory=dict)
    auth_required: bool = False

    @property
    def display_name(self) -> str:
        """端点的可读名称"""
        if self.operation_id:
            return self.operation_id
        return f"{self.method.value} {self.path}"


class APIDocument(BaseModel):
    """完整的 API 文档结构"""
    title: str = ""
    version: str = ""
    description: str = ""
    base_url: str = ""
    auth_type: AuthType = AuthType.NONE
    auth_details: dict[str, str] = Field(default_factory=dict)
    endpoints: list[EndpointInfo] = Field(default_factory=list)

    @property
    def endpoint_count(self) -> int:
        return len(self.endpoints)
