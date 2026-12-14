"""代码语法校验器 + 质量评分器

使用 ast.parse 检查生成的 Python 代码是否有语法错误。
QualityScorer 对生成的测试代码进行多维度质量评分。
"""

import ast
import logging
import re

logger = logging.getLogger(__name__)


class CodeValidator:
    """Python 代码语法校验"""

    @staticmethod
    def validate(code: str) -> tuple[bool, str]:
        """校验代码语法

        Returns:
            (是否有效, 错误信息)
        """
        try:
            ast.parse(code)
            return True, ""
        except SyntaxError as e:
            error_msg = f"语法错误 (行 {e.lineno}): {e.msg}"
            logger.warning("代码校验失败: %s", error_msg)
            return False, error_msg

    @staticmethod
    def count_test_functions(code: str) -> int:
        """统计代码中的测试函数数量"""
        try:
            tree = ast.parse(code)
        except SyntaxError:
            return 0

        count = 0
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef) and node.name.startswith("test_"):
                count += 1
        return count

    @staticmethod
    def build_fix_prompt(code: str, error: str) -> str:
        """构建让 LLM 修复代码的 prompt"""
        return (
            f"以下 Python 测试代码有语法错误，请修复并返回完整的正确代码。\n"
            f"只输出纯 Python 代码，不要有 markdown 标记。\n\n"
            f"错误信息: {error}\n\n"
            f"原始代码:\n{code}"
        )


class QualityScorer:
    """测试代码质量评分器

    评分维度（每项 1 分，满分 5 分）：
    1. syntax_valid   — ast.parse 通过
    2. has_imports     — 包含 httpx/pytest/requests 等测试相关导入
    3. has_assertions  — 包含 assert 语句
    4. has_http_method — 使用了正确的 HTTP 方法调用（get/post/put/delete/patch）
    5. has_response_check — 检查了响应状态码或响应体

    usable = score >= 4（至少 4/5 维度通过）
    """

    # 测试常用导入
    _IMPORT_PATTERNS = re.compile(
        r"^\s*(?:import|from)\s+(?:httpx|pytest|requests|json)",
        re.MULTILINE,
    )

    # HTTP 方法调用
    _HTTP_METHOD_PATTERNS = re.compile(
        r"\.\s*(?:get|post|put|patch|delete|head|options)\s*\(",
        re.IGNORECASE,
    )

    # assert 语句
    _ASSERT_PATTERN = re.compile(r"^\s*assert\s+", re.MULTILINE)

    # 响应检查：status_code 或 response.json() 或 .text
    _RESPONSE_CHECK_PATTERN = re.compile(
        r"(?:status_code|\.json\(\)|\.text|\.content|response\.headers)",
    )

    def score(self, code: str, endpoint_path: str = "") -> dict[str, object]:
        """对生成的测试代码进行质量评分

        Args:
            code: 生成的 Python 测试代码
            endpoint_path: 端点路径（用于日志）

        Returns:
            包含各维度得分和总分的字典
        """
        # 1. 语法校验
        syntax_valid = False
        try:
            ast.parse(code)
            syntax_valid = True
        except SyntaxError:
            pass

        # 2. 导入检查
        has_imports = bool(self._IMPORT_PATTERNS.search(code))

        # 3. 断言检查
        has_assertions = bool(self._ASSERT_PATTERN.search(code))

        # 4. HTTP 方法调用检查
        has_http_method = bool(self._HTTP_METHOD_PATTERNS.search(code))

        # 5. 响应体/状态码检查
        has_response_check = bool(self._RESPONSE_CHECK_PATTERN.search(code))

        # 计算总分
        checks = [
            syntax_valid,
            has_imports,
            has_assertions,
            has_http_method,
            has_response_check,
        ]
        total = sum(1 for c in checks if c)

        result = {
            "syntax_valid": syntax_valid,
            "has_imports": has_imports,
            "has_assertions": has_assertions,
            "has_http_method": has_http_method,
            "has_response_check": has_response_check,
            "score": total,
            "usable": total >= 4,
        }

        if endpoint_path:
            logger.debug(
                "Quality score for %s: %d/5 (usable=%s)",
                endpoint_path, total, result["usable"],
            )

        return result
