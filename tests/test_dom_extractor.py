"""测试 DOM 抓取器 (DOMExtractor)

使用 mock Playwright 测试元素提取和选择器构建逻辑。
"""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from aitest.crawlers.dom_extractor import (
    DOMExtractor,
    _build_selectors,
    _classify_element,
    _raw_to_ui_element,
)
from aitest.models.ui_schema import ElementType


class TestClassifyElement:
    """测试元素类型分类"""

    def test_link(self):
        assert _classify_element("a", {}) == ElementType.LINK

    def test_button_tag(self):
        assert _classify_element("button", {}) == ElementType.BUTTON

    def test_button_role(self):
        assert _classify_element("div", {"role": "button"}) == ElementType.BUTTON

    def test_input_text(self):
        assert _classify_element("input", {"type": "text"}) == ElementType.INPUT

    def test_input_default(self):
        assert _classify_element("input", {}) == ElementType.INPUT

    def test_checkbox(self):
        assert _classify_element("input", {"type": "checkbox"}) == ElementType.CHECKBOX

    def test_radio(self):
        assert _classify_element("input", {"type": "radio"}) == ElementType.RADIO

    def test_input_submit(self):
        assert _classify_element("input", {"type": "submit"}) == ElementType.BUTTON

    def test_select(self):
        assert _classify_element("select", {}) == ElementType.SELECT

    def test_textarea(self):
        assert _classify_element("textarea", {}) == ElementType.TEXTAREA

    def test_other(self):
        assert _classify_element("div", {}) == ElementType.OTHER


class TestBuildSelectors:
    """测试选择器构建"""

    def test_data_testid(self):
        selectors = _build_selectors("button", "Click", {"data-testid": "submit-btn"})
        assert any(s.method == "test_id" for s in selectors)
        testid = next(s for s in selectors if s.method == "test_id")
        assert testid.confidence == 0.95
        assert 'data-testid="submit-btn"' in testid.value

    def test_aria_label(self):
        selectors = _build_selectors("button", "", {"aria-label": "Close"})
        assert any(s.method == "role" for s in selectors)

    def test_id_selector(self):
        selectors = _build_selectors("input", "", {"id": "email"})
        assert any(s.value == "#email" for s in selectors)

    def test_name_selector(self):
        selectors = _build_selectors("input", "", {"name": "username"})
        assert any('name="username"' in s.value for s in selectors)

    def test_text_for_button(self):
        selectors = _build_selectors("button", "Submit", {})
        assert any(s.method == "text" for s in selectors)

    def test_no_text_for_input(self):
        """input 标签不生成 text 选择器"""
        selectors = _build_selectors("input", "some text", {})
        assert not any(s.method == "text" for s in selectors)

    def test_empty_attrs(self):
        selectors = _build_selectors("div", "", {})
        assert len(selectors) == 0

    def test_priority_order(self):
        """选择器按稳定性降序排列"""
        selectors = _build_selectors("button", "OK", {
            "data-testid": "ok-btn",
            "id": "ok",
            "aria-label": "OK",
        })
        confidences = [s.confidence for s in selectors]
        assert confidences == sorted(confidences, reverse=True)


class TestRawToUIElement:
    """测试原始数据转 UIElement"""

    def test_basic_conversion(self):
        raw = {
            "tag": "button",
            "text": "Login",
            "attrs": {"id": "login-btn", "type": "submit"},
            "visible": True,
        }
        elem = _raw_to_ui_element(raw)
        assert elem.tag == "button"
        assert elem.element_type == ElementType.BUTTON
        assert elem.text == "Login"
        assert elem.is_visible is True
        assert "id" in elem.attributes

    def test_input_conversion(self):
        raw = {
            "tag": "input",
            "text": "",
            "attrs": {"name": "email", "type": "email", "placeholder": "Enter email"},
            "visible": True,
        }
        elem = _raw_to_ui_element(raw)
        assert elem.element_type == ElementType.INPUT
        assert len(elem.selectors) > 0

    def test_missing_fields(self):
        raw = {"tag": "span"}
        elem = _raw_to_ui_element(raw)
        assert elem.tag == "span"
        assert elem.text == ""


class TestDOMExtractor:
    """测试 DOMExtractor（mock Playwright）"""

    @pytest.mark.asyncio
    async def test_extract_basic(self):
        """测试基本抓取流程"""
        # 模拟 Playwright 返回数据
        mock_elements = [
            {"tag": "button", "text": "Submit", "attrs": {"id": "submit"}, "visible": True},
            {"tag": "a", "text": "Home", "attrs": {"href": "/"}, "visible": True},
        ]
        mock_forms = [
            {
                "action": "/login",
                "method": "POST",
                "fields": [
                    {"tag": "input", "text": "", "attrs": {"name": "user"}, "visible": True},
                ],
                "submit": {"tag": "button", "text": "Login", "attrs": {}, "visible": True},
            },
        ]
        mock_page_text = "Welcome to the test page"

        # 创建 mock page
        mock_page = AsyncMock()
        mock_page.title = AsyncMock(return_value="Test Page")
        mock_page.evaluate = AsyncMock(side_effect=[
            mock_elements,  # 第一次: 提取元素
            mock_forms,     # 第二次: 提取表单
            mock_page_text, # 第三次: 页面文本
        ])
        mock_page.goto = AsyncMock()
        mock_page.set_default_timeout = MagicMock()
        mock_page.wait_for_selector = AsyncMock()

        # 创建 mock context
        mock_context = AsyncMock()
        mock_context.new_page = AsyncMock(return_value=mock_page)
        mock_context.add_cookies = AsyncMock()

        # 创建 mock browser
        mock_browser = AsyncMock()
        mock_browser.new_context = AsyncMock(return_value=mock_context)
        mock_browser.close = AsyncMock()

        # 创建 mock launcher
        mock_launcher = AsyncMock()
        mock_launcher.launch = AsyncMock(return_value=mock_browser)

        # 创建 mock playwright
        mock_pw = MagicMock()
        mock_pw.chromium = mock_launcher

        # patch async_playwright (延迟导入，需要 create=True)
        with patch("aitest.crawlers.dom_extractor.async_playwright", create=True) as mock_apw:
            mock_cm = AsyncMock()
            mock_cm.__aenter__ = AsyncMock(return_value=mock_pw)
            mock_cm.__aexit__ = AsyncMock(return_value=False)
            mock_apw.return_value = mock_cm

            # 同时 patch extract 方法内的 from 导入
            with patch.dict("sys.modules", {"playwright.async_api": MagicMock(async_playwright=mock_apw)}):
                extractor = DOMExtractor()
                snapshot = await extractor.extract("https://example.com")

        assert snapshot.url == "https://example.com"
        assert snapshot.title == "Test Page"
        assert snapshot.element_count == 2
        assert len(snapshot.forms) == 1
        assert snapshot.forms[0].action == "/login"
        assert snapshot.page_text_summary == "Welcome to the test page"

    @pytest.mark.asyncio
    async def test_extract_empty_page(self):
        """空页面应返回空快照"""
        mock_page = AsyncMock()
        mock_page.title = AsyncMock(return_value="")
        mock_page.evaluate = AsyncMock(side_effect=[[], [], ""])
        mock_page.goto = AsyncMock()
        mock_page.set_default_timeout = MagicMock()

        mock_context = AsyncMock()
        mock_context.new_page = AsyncMock(return_value=mock_page)
        mock_browser = AsyncMock()
        mock_browser.new_context = AsyncMock(return_value=mock_context)
        mock_browser.close = AsyncMock()
        mock_launcher = AsyncMock()
        mock_launcher.launch = AsyncMock(return_value=mock_browser)
        mock_pw = MagicMock()
        mock_pw.chromium = mock_launcher

        with patch("aitest.crawlers.dom_extractor.async_playwright", create=True) as mock_apw:
            mock_cm = AsyncMock()
            mock_cm.__aenter__ = AsyncMock(return_value=mock_pw)
            mock_cm.__aexit__ = AsyncMock(return_value=False)
            mock_apw.return_value = mock_cm

            with patch.dict("sys.modules", {"playwright.async_api": MagicMock(async_playwright=mock_apw)}):
                extractor = DOMExtractor()
                snapshot = await extractor.extract("https://empty.com")

        assert snapshot.element_count == 0
        assert len(snapshot.forms) == 0
