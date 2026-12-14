"""测试 OpenAPI 解析器"""

import tempfile
from pathlib import Path

import yaml
import pytest

from aitest.parsers.openapi_parser import OpenAPIParser
from aitest.models.api_schema import AuthType, HTTPMethod, FieldType


# 最小可用的 OpenAPI 3.0 文档
MINIMAL_OPENAPI = {
    "openapi": "3.0.0",
    "info": {"title": "Test API", "version": "1.0.0"},
    "paths": {
        "/users": {
            "get": {
                "summary": "获取用户列表",
                "operationId": "getUsers",
                "responses": {
                    "200": {
                        "description": "成功",
                        "content": {
                            "application/json": {
                                "schema": {
                                    "type": "array",
                                    "items": {"type": "string"},
                                }
                            }
                        },
                    }
                },
            }
        }
    },
}


# 带 $ref 引用的 OpenAPI 文档
REF_OPENAPI = {
    "openapi": "3.0.0",
    "info": {"title": "Ref API", "version": "2.0.0"},
    "paths": {
        "/items": {
            "post": {
                "summary": "创建项目",
                "requestBody": {
                    "content": {
                        "application/json": {
                            "schema": {"$ref": "#/components/schemas/Item"}
                        }
                    }
                },
                "responses": {
                    "201": {
                        "description": "创建成功",
                        "content": {
                            "application/json": {
                                "schema": {"$ref": "#/components/schemas/Item"}
                            }
                        },
                    }
                },
            }
        }
    },
    "components": {
        "schemas": {
            "Item": {
                "type": "object",
                "required": ["name"],
                "properties": {
                    "name": {"type": "string", "description": "项目名称"},
                    "price": {"type": "number", "description": "价格"},
                },
            }
        }
    },
}


# 带认证的 OpenAPI 文档
AUTH_OPENAPI = {
    "openapi": "3.0.0",
    "info": {"title": "Auth API", "version": "1.0.0"},
    "security": [{"bearerAuth": []}],
    "paths": {
        "/secret": {
            "get": {
                "summary": "需要认证",
                "responses": {"200": {"description": "成功"}},
            }
        }
    },
    "components": {
        "securitySchemes": {
            "bearerAuth": {
                "type": "http",
                "scheme": "bearer",
            }
        }
    },
}


def _write_yaml(data: dict) -> Path:
    """写入临时 YAML 文件"""
    f = tempfile.NamedTemporaryFile(suffix=".yaml", delete=False, mode="w", encoding="utf-8")
    yaml.dump(data, f, allow_unicode=True)
    f.close()
    return Path(f.name)


class TestOpenAPIParser:
    """测试 OpenAPI 解析器"""

    def setup_method(self):
        self.parser = OpenAPIParser()

    def test_can_parse_yaml(self):
        """识别 YAML 格式的 OpenAPI 文件"""
        path = _write_yaml(MINIMAL_OPENAPI)
        assert self.parser.can_parse(path) is True

    def test_cannot_parse_non_openapi(self):
        """非 OpenAPI 文件返回 False"""
        f = tempfile.NamedTemporaryFile(suffix=".yaml", delete=False, mode="w", encoding="utf-8")
        yaml.dump({"name": "not openapi"}, f)
        f.close()
        assert self.parser.can_parse(Path(f.name)) is False

    def test_cannot_parse_txt(self):
        """非 YAML/JSON 后缀返回 False"""
        f = tempfile.NamedTemporaryFile(suffix=".txt", delete=False, mode="w")
        f.write("hello")
        f.close()
        assert self.parser.can_parse(Path(f.name)) is False

    def test_parse_minimal(self):
        """解析最小 OpenAPI 文档"""
        path = _write_yaml(MINIMAL_OPENAPI)
        doc = self.parser.parse(path)
        assert doc.title == "Test API"
        assert doc.version == "1.0.0"
        assert doc.endpoint_count == 1

        ep = doc.endpoints[0]
        assert ep.path == "/users"
        assert ep.method == HTTPMethod.GET
        assert ep.summary == "获取用户列表"

    def test_parse_with_ref(self):
        """$ref 引用正确解析"""
        path = _write_yaml(REF_OPENAPI)
        doc = self.parser.parse(path)
        assert doc.endpoint_count == 1

        ep = doc.endpoints[0]
        assert ep.method == HTTPMethod.POST
        # 请求体应该有子字段
        assert ep.request_body is not None
        child_names = [c.name for c in ep.request_body.children]
        assert "name" in child_names
        assert "price" in child_names

    def test_ref_required_fields(self):
        """$ref 解析保留 required 标记"""
        path = _write_yaml(REF_OPENAPI)
        doc = self.parser.parse(path)
        ep = doc.endpoints[0]
        name_field = next(c for c in ep.request_body.children if c.name == "name")
        price_field = next(c for c in ep.request_body.children if c.name == "price")
        assert name_field.required is True
        assert price_field.required is False

    def test_parse_auth_bearer(self):
        """Bearer 认证正确识别"""
        path = _write_yaml(AUTH_OPENAPI)
        doc = self.parser.parse(path)
        assert doc.auth_type == AuthType.BEARER

    def test_parse_auth_apikey(self):
        """API Key 认证正确识别"""
        data = {
            "openapi": "3.0.0",
            "info": {"title": "AK", "version": "1.0.0"},
            "paths": {},
            "components": {
                "securitySchemes": {
                    "apiKeyAuth": {
                        "type": "apiKey",
                        "in": "header",
                        "name": "X-API-Key",
                    }
                }
            },
        }
        path = _write_yaml(data)
        doc = self.parser.parse(path)
        assert doc.auth_type == AuthType.API_KEY

    def test_parse_no_auth(self):
        """无认证方案返回 NONE"""
        path = _write_yaml(MINIMAL_OPENAPI)
        doc = self.parser.parse(path)
        assert doc.auth_type == AuthType.NONE

    def test_parse_parameters(self):
        """解析查询参数"""
        data = {
            "openapi": "3.0.0",
            "info": {"title": "Params API", "version": "1.0.0"},
            "paths": {
                "/search": {
                    "get": {
                        "summary": "搜索",
                        "parameters": [
                            {
                                "name": "q",
                                "in": "query",
                                "required": True,
                                "description": "搜索关键词",
                                "schema": {"type": "string"},
                            },
                            {
                                "name": "page",
                                "in": "query",
                                "required": False,
                                "schema": {"type": "integer"},
                            },
                        ],
                        "responses": {"200": {"description": "ok"}},
                    }
                }
            },
        }
        path = _write_yaml(data)
        doc = self.parser.parse(path)
        ep = doc.endpoints[0]
        assert len(ep.parameters) == 2
        q_param = ep.parameters[0]
        assert q_param.name == "q"
        assert q_param.required is True
        page_param = ep.parameters[1]
        assert page_param.name == "page"
        assert page_param.required is False

    def test_parse_responses(self):
        """解析响应 schema"""
        path = _write_yaml(MINIMAL_OPENAPI)
        doc = self.parser.parse(path)
        ep = doc.endpoints[0]
        assert "200" in ep.responses
        resp_schema = ep.responses["200"]
        assert resp_schema.field_type == FieldType.ARRAY

    def test_empty_paths(self):
        """空 paths 返回 0 个端点"""
        data = {
            "openapi": "3.0.0",
            "info": {"title": "Empty", "version": "1.0.0"},
            "paths": {},
        }
        path = _write_yaml(data)
        doc = self.parser.parse(path)
        assert doc.endpoint_count == 0

    def test_sample_yaml(self):
        path = Path(__file__).resolve().parents[1]/"examples"/"library.yaml"
        doc = self.parser.parse(path)
        assert doc.endpoint_count == 8
        assert doc.auth_type == AuthType.BEARER
        paths = {(ep.method.value, ep.path) for ep in doc.endpoints}
        assert ("POST", "/books") in paths
        assert ("GET", "/authors") in paths
