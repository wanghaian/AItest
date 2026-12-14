"""测试 UI 数据模型 (ui_schema.py)"""

from pathlib import Path

from aitest.models.ui_schema import (
    ElementType,
    SelectorStrategy,
    UIElement,
    UIFormInfo,
    UIGenerationRequest,
    UIPageSnapshot,
    UITestCaseSpec,
    UITestCategory,
    UITestPlan,
)


class TestSelectorStrategy:
    """测试选择器策略"""

    def test_basic_creation(self):
        s = SelectorStrategy(method="test_id", value='[data-testid="btn"]', confidence=0.95)
        assert s.method == "test_id"
        assert s.confidence == 0.95

    def test_serialization(self):
        s = SelectorStrategy(method="css", value="#login", confidence=0.8)
        data = s.model_dump()
        assert data["method"] == "css"
        assert data["value"] == "#login"


class TestUIElement:
    """测试 UI 元素模型"""

    def test_basic_creation(self):
        elem = UIElement(
            tag="button",
            element_type=ElementType.BUTTON,
            text="Submit",
            selectors=[SelectorStrategy(method="text", value='text="Submit"', confidence=0.5)],
            attributes={"id": "submit-btn", "type": "submit"},
        )
        assert elem.tag == "button"
        assert elem.element_type == ElementType.BUTTON
        assert elem.text == "Submit"

    def test_best_selector_exists(self):
        elem = UIElement(
            tag="input",
            selectors=[
                SelectorStrategy(method="test_id", value='[data-testid="email"]', confidence=0.95),
                SelectorStrategy(method="css", value="#email", confidence=0.8),
            ],
        )
        assert elem.best_selector == '[data-testid="email"]'

    def test_best_selector_empty(self):
        elem = UIElement(tag="div")
        assert elem.best_selector == ""

    def test_to_prompt_str(self):
        elem = UIElement(
            tag="button",
            text="Login",
            attributes={"id": "login-btn", "data-testid": "login"},
            selectors=[SelectorStrategy(method="test_id", value='[data-testid="login"]', confidence=0.95)],
        )
        prompt = elem.to_prompt_str()
        assert "<button>" in prompt
        assert 'text="Login"' in prompt
        assert "id=" in prompt

    def test_defaults(self):
        elem = UIElement(tag="span")
        assert elem.element_type == ElementType.OTHER
        assert elem.text == ""
        assert elem.is_visible is True
        assert elem.selectors == []


class TestUIFormInfo:
    """测试表单模型"""

    def test_form_with_fields(self):
        form = UIFormInfo(
            action="/login",
            method="POST",
            fields=[
                UIElement(tag="input", attributes={"name": "username"}),
                UIElement(tag="input", attributes={"name": "password", "type": "password"}),
            ],
            submit_button=UIElement(tag="button", text="Login"),
        )
        assert form.action == "/login"
        assert form.method == "POST"
        assert form.field_count == 2
        assert form.submit_button is not None

    def test_empty_form(self):
        form = UIFormInfo()
        assert form.field_count == 0
        assert form.submit_button is None


class TestUIPageSnapshot:
    """测试页面快照"""

    def _make_snapshot(self) -> UIPageSnapshot:
        return UIPageSnapshot(
            url="https://example.com",
            title="Example Page",
            elements=[
                UIElement(tag="button", element_type=ElementType.BUTTON, text="Click"),
                UIElement(tag="a", element_type=ElementType.LINK, text="Home"),
            ],
            forms=[UIFormInfo(action="/search", method="GET")],
            navigation_links=[
                UIElement(tag="a", element_type=ElementType.LINK, text="About"),
            ],
            page_text_summary="Welcome to example",
        )

    def test_element_count(self):
        s = self._make_snapshot()
        assert s.element_count == 2

    def test_to_prompt_str(self):
        s = self._make_snapshot()
        prompt = s.to_prompt_str()
        assert "Example Page" in prompt
        assert "https://example.com" in prompt
        assert "GET /search" in prompt

    def test_empty_snapshot(self):
        s = UIPageSnapshot(url="https://empty.com")
        assert s.element_count == 0
        assert s.title == ""


class TestUITestPlan:
    """测试 UI 测试计划"""

    def test_total_cases(self):
        plan = UITestPlan(
            page_url="https://example.com",
            page_title="Test",
            test_cases=[
                UITestCaseSpec(name="test_a", description="A"),
                UITestCaseSpec(name="test_b", description="B"),
            ],
        )
        assert plan.total_cases == 2

    def test_empty_plan(self):
        plan = UITestPlan(page_url="https://example.com")
        assert plan.total_cases == 0

    def test_category_enum(self):
        tc = UITestCaseSpec(
            name="test_nav",
            description="Navigation test",
            category=UITestCategory.NAVIGATION,
        )
        assert tc.category == UITestCategory.NAVIGATION
        assert tc.category.value == "navigation"


class TestUIGenerationRequest:
    """测试生成请求"""

    def test_defaults(self):
        req = UIGenerationRequest(url="https://example.com")
        assert req.output_dir == Path("output_ui")
        assert req.timeout == 30000
        assert req.cookies_file is None
        assert req.wait_for == ""

    def test_custom_values(self):
        req = UIGenerationRequest(
            url="https://example.com",
            output_dir=Path("/tmp/tests"),
            timeout=60000,
            wait_for="#app",
        )
        assert req.output_dir == Path("/tmp/tests")
        assert req.timeout == 60000
        assert req.wait_for == "#app"
