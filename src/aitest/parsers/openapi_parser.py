"""OpenAPI 3.x 解析器

支持 JSON 和 YAML 格式，处理 $ref 递归引用。
"""

import json
from pathlib import Path
from typing import Any

import yaml

from aitest.models.api_schema import (
    APIDocument,
    AuthType,
    EndpointInfo,
    FieldSchema,
    FieldType,
    HTTPMethod,
    ParameterInfo,
    ParameterLocation,
)
from aitest.parsers.base import BaseParser

# OpenAPI 类型 → 内部类型映射
_TYPE_MAP: dict[str, FieldType] = {
    "string": FieldType.STRING,
    "integer": FieldType.INTEGER,
    "number": FieldType.NUMBER,
    "boolean": FieldType.BOOLEAN,
    "array": FieldType.ARRAY,
    "object": FieldType.OBJECT,
}


class OpenAPIParser(BaseParser):
    """OpenAPI 3.x 解析器"""

    def __init__(self) -> None:
        self._raw: dict[str, Any] = {}

    def can_parse(self, file_path: Path) -> bool:
        """检查是否为 OpenAPI 格式文件"""
        suffix = file_path.suffix.lower()
        if suffix not in (".yaml", ".yml", ".json"):
            return False
        try:
            data = self._load_file(file_path)
            ok = "openapi" in data or "swagger" in data
            if ok:
                self._raw = data  # 缓存，避免 parse() 重复加载
            return ok
        except Exception:
            return False

    def parse(self, file_path: Path) -> APIDocument:
        """解析 OpenAPI 文件"""
        if not self._raw:
            self._raw = self._load_file(file_path)

        # 基本信息
        info = self._raw.get("info", {})
        title = info.get("title", "")
        version = info.get("version", "")
        description = info.get("description", "")

        # 服务器地址
        servers = self._raw.get("servers", [])
        base_url = servers[0].get("url", "") if servers else ""

        # 认证信息
        auth_type, auth_details = self._parse_security()

        # 解析所有端点
        endpoints = self._parse_paths()

        return APIDocument(
            title=title,
            version=version,
            description=description,
            base_url=base_url,
            auth_type=auth_type,
            auth_details=auth_details,
            endpoints=endpoints,
        )

    def _load_file(self, file_path: Path) -> dict[str, Any]:
        """加载 YAML/JSON 文件"""
        content = file_path.read_text(encoding="utf-8")
        if file_path.suffix.lower() == ".json":
            return json.loads(content)
        return yaml.safe_load(content)

    def _resolve_ref(self, obj: Any) -> Any:
        """递归解析 $ref 引用"""
        if not isinstance(obj, dict):
            return obj

        if "$ref" in obj:
            ref_path = obj["$ref"]
            resolved = self._follow_ref(ref_path)
            # 递归解析（引用可能嵌套引用）
            return self._resolve_ref(resolved)

        # 递归处理所有子字段
        result = {}
        for key, value in obj.items():
            if isinstance(value, dict):
                result[key] = self._resolve_ref(value)
            elif isinstance(value, list):
                result[key] = [
                    self._resolve_ref(item) if isinstance(item, dict) else item
                    for item in value
                ]
            else:
                result[key] = value
        return result

    def _follow_ref(self, ref_path: str) -> dict:
        """根据 $ref 路径查找定义（如 #/components/schemas/Flight）"""
        if not ref_path.startswith("#/"):
            return {}
        parts = ref_path[2:].split("/")
        current: Any = self._raw
        for part in parts:
            if isinstance(current, dict):
                current = current.get(part, {})
            else:
                return {}
        return current if isinstance(current, dict) else {}

    def _parse_security(self) -> tuple[AuthType, dict[str, str]]:
        """解析全局认证配置"""
        schemes = self._raw.get("components", {}).get("securitySchemes", {})
        if not schemes:
            return AuthType.NONE, {}

        # 取第一个认证方案
        name, scheme = next(iter(schemes.items()))
        scheme_type = scheme.get("type", "")
        details: dict[str, str] = {"scheme_name": name}

        if scheme_type == "http":
            http_scheme = scheme.get("scheme", "").lower()
            if http_scheme == "bearer":
                return AuthType.BEARER, details
            if http_scheme == "basic":
                return AuthType.BASIC, details
        elif scheme_type == "apiKey":
            details["in"] = scheme.get("in", "header")
            details["param_name"] = scheme.get("name", "")
            return AuthType.API_KEY, details
        elif scheme_type == "oauth2":
            return AuthType.OAUTH2, details

        return AuthType.NONE, details

    def _parse_paths(self) -> list[EndpointInfo]:
        """解析所有路径和端点"""
        endpoints: list[EndpointInfo] = []
        paths = self._raw.get("paths", {})

        for path, path_item in paths.items():
            if not isinstance(path_item, dict):
                continue
            # 路径级参数
            path_params = path_item.get("parameters", [])

            for method_str in ("get", "post", "put", "patch", "delete", "head", "options"):
                if method_str not in path_item:
                    continue
                operation = path_item[method_str]
                if not isinstance(operation, dict):
                    continue

                endpoint = self._parse_operation(path, method_str, operation, path_params)
                endpoints.append(endpoint)

        return endpoints

    def _parse_operation(
        self,
        path: str,
        method_str: str,
        operation: dict,
        path_level_params: list,
    ) -> EndpointInfo:
        """解析单个操作"""
        method = HTTPMethod(method_str.upper())

        # 合并路径级和操作级参数
        all_params_raw = path_level_params + operation.get("parameters", [])
        parameters = [
            self._parse_parameter(self._resolve_ref(p))
            for p in all_params_raw
        ]

        # 请求体
        request_body = None
        request_content_type = "application/json"
        if "requestBody" in operation:
            rb = self._resolve_ref(operation["requestBody"])
            request_body, request_content_type = self._parse_request_body(rb)

        # 响应
        responses = self._parse_responses(operation.get("responses", {}))

        # 是否需要认证
        security = operation.get("security", self._raw.get("security", []))
        auth_required = bool(security)

        return EndpointInfo(
            path=path,
            method=method,
            operation_id=operation.get("operationId", ""),
            summary=operation.get("summary", ""),
            description=operation.get("description", ""),
            tags=operation.get("tags", []),
            parameters=parameters,
            request_body=request_body,
            request_content_type=request_content_type,
            responses=responses,
            auth_required=auth_required,
        )

    def _parse_parameter(self, param: dict) -> ParameterInfo:
        """解析参数"""
        schema_raw = self._resolve_ref(param.get("schema", {}))
        field_schema = self._parse_schema(param.get("name", ""), schema_raw)

        return ParameterInfo(
            name=param.get("name", ""),
            location=ParameterLocation(param.get("in", "query")),
            required=param.get("required", False),
            description=param.get("description", ""),
            field_schema=field_schema,
        )

    def _parse_request_body(self, rb: dict) -> tuple[FieldSchema | None, str]:
        """解析请求体"""
        content = rb.get("content", {})
        # 优先 JSON
        for ct in ("application/json", "application/x-www-form-urlencoded", "multipart/form-data"):
            if ct in content:
                schema_raw = self._resolve_ref(content[ct].get("schema", {}))
                return self._parse_schema("request_body", schema_raw), ct
        # 取第一个
        if content:
            ct, media = next(iter(content.items()))
            schema_raw = self._resolve_ref(media.get("schema", {}))
            return self._parse_schema("request_body", schema_raw), ct
        return None, "application/json"

    def _parse_responses(self, responses: dict) -> dict[str, FieldSchema]:
        """解析响应定义"""
        result: dict[str, FieldSchema] = {}
        for status_code, resp_obj in responses.items():
            resp = self._resolve_ref(resp_obj)
            content = resp.get("content", {})
            if "application/json" in content:
                schema_raw = self._resolve_ref(
                    content["application/json"].get("schema", {})
                )
                result[str(status_code)] = self._parse_schema(
                    f"response_{status_code}", schema_raw
                )
        return result

    def _parse_schema(self, name: str, schema: dict, _depth: int = 0) -> FieldSchema:
        """递归解析 schema 为 FieldSchema，防止无限递归"""
        if _depth > 10:
            return FieldSchema(name=name, field_type=FieldType.OBJECT)

        schema = self._resolve_ref(schema)
        schema_type = schema.get("type", "object")
        field_type = _TYPE_MAP.get(schema_type, FieldType.STRING)

        children: list[FieldSchema] = []
        items_type: FieldType | None = None
        required_fields = set(schema.get("required", []))

        # 处理 object 的 properties
        if field_type == FieldType.OBJECT and "properties" in schema:
            for prop_name, prop_schema in schema["properties"].items():
                child = self._parse_schema(prop_name, prop_schema, _depth + 1)
                child.required = prop_name in required_fields
                children.append(child)

        # 处理 array 的 items
        if field_type == FieldType.ARRAY and "items" in schema:
            items_schema = self._resolve_ref(schema["items"])
            items_type = _TYPE_MAP.get(items_schema.get("type", "object"), FieldType.OBJECT)
            if items_type == FieldType.OBJECT:
                item_field = self._parse_schema("item", items_schema, _depth + 1)
                children = item_field.children

        # allOf / oneOf / anyOf 合并
        for combine_key in ("allOf", "oneOf", "anyOf"):
            if combine_key in schema:
                for sub_schema in schema[combine_key]:
                    sub = self._parse_schema(name, sub_schema, _depth + 1)
                    children.extend(sub.children)

        return FieldSchema(
            name=name,
            field_type=field_type,
            description=schema.get("description", ""),
            required=False,  # 由父级设置
            default=schema.get("default"),
            example=schema.get("example"),
            enum=schema.get("enum"),
            children=children,
            items_type=items_type,
        )
