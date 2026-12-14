"""UI 测试代码质量评分器

对生成的 Playwright 测试代码进行多维度质量评分。
与 API 测试评分器 (QualityScorer) 结构一致，维度适配 Playwright。
"""

import ast
import logging
import re

logger = logging.getLogger(__name__)


class UIQualityScorer:
    """Playwright UI 测试代码质量评分器

    评分维度（每项 1 分，满分 5 分）：
    1. syntax_valid          — ast.parse 通过
    2. has_playwright_imports — 包含 playwright/pytest 相关导入
    3. has_page_navigation   — 包含 page.goto()
    4. has_element_interaction — 包含 click/fill/type/press 等操作
    5. has_assertions         — 包含 expect() 或 assert 断言

    usable = score >= 4（至少 4/5 维度通过）
    """

    # playwright/pytest 导入
    _IMPORT_PATTERN = re.compile(
        r"^\s*(?:import|from)\s+(?:playwright|pytest)",
        re.MULTILINE,
    )

    # page.goto() 导航调用
    _PAGE_GOTO_PATTERN = re.compile(
        r"page\.goto\s*\(",
    )

    # 元素交互操作
    _INTERACTION_PATTERN = re.compile(
        r"\.(?:click|fill|type|press|select_option|check|uncheck|hover|"
        r"dblclick|drag_to|focus|scroll_into_view_if_needed)\s*\(",
    )

    # 断言（Playwright expect 或 pytest assert）
    _ASSERTION_PATTERN = re.compile(
        r"(?:expect\s*\(|"
        r"assert\s+|"
        r"to_be_visible|to_have_text|to_have_value|to_have_url|"
        r"to_have_title|to_be_checked|to_be_enabled|to_be_disabled|"
        r"to_contain_text|to_have_attribute|to_have_count)",
    )

    def score(self, code: str, page_url: str = "") -> dict[str, object]:
        """对生成的 UI 测试代码进行质量评分

        Args:
            code: 生成的 Python 测试代码
            page_url: 页面 URL（用于日志）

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

        # 2. Playwright 导入检查
        has_playwright_imports = bool(self._IMPORT_PATTERN.search(code))

        # 3. 页面导航检查
        has_page_navigation = bool(self._PAGE_GOTO_PATTERN.search(code))

        # 4. 元素交互检查
        has_element_interaction = bool(self._INTERACTION_PATTERN.search(code))

        # 5. 断言检查
        has_assertions = bool(self._ASSERTION_PATTERN.search(code))

        # 计算总分
        checks = [
            syntax_valid,
            has_playwright_imports,
            has_page_navigation,
            has_element_interaction,
            has_assertions,
        ]
        total = sum(1 for c in checks if c)

        result = {
            "syntax_valid": syntax_valid,
            "has_playwright_imports": has_playwright_imports,
            "has_page_navigation": has_page_navigation,
            "has_element_interaction": has_element_interaction,
            "has_assertions": has_assertions,
            "score": total,
            "usable": total >= 4,
        }

        if page_url:
            logger.debug(
                "UI quality score for %s: %d/5 (usable=%s)",
                page_url, total, result["usable"],
            )

        return result
