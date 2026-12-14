"""测试 UI 质量评分器 (UIQualityScorer)"""

from aitest.generator.ui_validator import UIQualityScorer


class TestUIQualityScorer:
    """测试 Playwright UI 测试代码质量评分"""

    def setup_method(self):
        self.scorer = UIQualityScorer()

    def test_perfect_score(self):
        """高质量 Playwright 测试获得满分"""
        code = (
            'from playwright.sync_api import Page, expect\n'
            'import pytest\n\n'
            'def test_login(page: Page, base_url: str):\n'
            '    page.goto(base_url)\n'
            '    page.locator("#username").fill("test")\n'
            '    page.locator("#password").fill("pass")\n'
            '    page.locator("button[type=submit]").click()\n'
            '    expect(page.locator(".welcome")).to_be_visible()\n'
        )
        result = self.scorer.score(code)
        assert result["syntax_valid"] is True
        assert result["has_playwright_imports"] is True
        assert result["has_page_navigation"] is True
        assert result["has_element_interaction"] is True
        assert result["has_assertions"] is True
        assert result["score"] == 5
        assert result["usable"] is True

    def test_no_imports(self):
        """缺少 Playwright 导入扣分"""
        code = (
            'def test_page(page):\n'
            '    page.goto("http://example.com")\n'
            '    page.locator("button").click()\n'
            '    assert page.title() == "Test"\n'
        )
        result = self.scorer.score(code)
        assert result["has_playwright_imports"] is False
        assert result["score"] <= 4

    def test_no_navigation(self):
        """没有 page.goto 扣分"""
        code = (
            'from playwright.sync_api import Page, expect\n\n'
            'def test_click(page: Page):\n'
            '    page.locator("button").click()\n'
            '    expect(page.locator(".result")).to_be_visible()\n'
        )
        result = self.scorer.score(code)
        assert result["has_page_navigation"] is False

    def test_no_interaction(self):
        """没有元素交互扣分"""
        code = (
            'from playwright.sync_api import Page, expect\n\n'
            'def test_title(page: Page):\n'
            '    page.goto("http://example.com")\n'
            '    expect(page).to_have_title("Example")\n'
        )
        result = self.scorer.score(code)
        assert result["has_element_interaction"] is False

    def test_no_assertions(self):
        """没有断言扣分"""
        code = (
            'from playwright.sync_api import Page\n\n'
            'def test_nav(page: Page):\n'
            '    page.goto("http://example.com")\n'
            '    page.locator("a").click()\n'
            '    page.wait_for_load_state("networkidle")\n'
        )
        result = self.scorer.score(code)
        assert result["has_assertions"] is False

    def test_syntax_error(self):
        """语法错误代码"""
        code = 'def test_bad(\n    page.goto("http://example.com")\n'
        result = self.scorer.score(code)
        assert result["syntax_valid"] is False
        assert result["usable"] is False

    def test_empty_code(self):
        """空代码评分很低"""
        result = self.scorer.score("")
        assert result["score"] <= 2
        assert result["usable"] is False

    def test_usable_threshold_4(self):
        """4 分即可用"""
        code = (
            'from playwright.sync_api import Page, expect\n\n'
            'def test_page_loads(page: Page):\n'
            '    page.goto("http://example.com")\n'
            '    page.locator("button").click()\n'
            '    expect(page).to_have_title("Example")\n'
        )
        result = self.scorer.score(code)
        assert result["score"] >= 4
        assert result["usable"] is True

    def test_assert_also_counts(self):
        """assert 语句也算断言"""
        code = (
            'import pytest\n\n'
            'def test_basic(page):\n'
            '    page.goto("http://example.com")\n'
            '    page.locator("input").fill("test")\n'
            '    assert page.title() == "Test"\n'
        )
        result = self.scorer.score(code)
        assert result["has_assertions"] is True

    def test_various_interactions(self):
        """各种交互操作都能被检测"""
        for method in ["click", "fill", "type", "press", "select_option",
                        "check", "uncheck", "hover", "dblclick"]:
            code = f'page.locator("el").{method}("arg")\n'
            result = self.scorer.score(code)
            assert result["has_element_interaction"] is True, f"{method} not detected"

    def test_score_with_page_url(self):
        """传入 page_url 不影响评分"""
        code = (
            'from playwright.sync_api import Page\n\n'
            'def test_x(page: Page):\n'
            '    page.goto("http://example.com")\n'
            '    page.locator("a").click()\n'
            '    assert True\n'
        )
        r1 = self.scorer.score(code)
        r2 = self.scorer.score(code, page_url="http://example.com")
        assert r1["score"] == r2["score"]
