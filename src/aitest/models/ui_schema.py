"""UI 测试相关数据模型

定义页面元素、选择器策略、页面快照、测试计划等结构，
供 DOM 抓取器和 UI 测试生成器使用。
"""

from enum import Enum
from pathlib import Path

from pydantic import BaseModel, Field


class ElementType(str, Enum):
    """UI 元素类型"""
    BUTTON = "button"
    LINK = "link"
    INPUT = "input"
    SELECT = "select"
    TEXTAREA = "textarea"
    CHECKBOX = "checkbox"
    RADIO = "radio"
    FORM = "form"
    OTHER = "other"


class UITestCategory(str, Enum):
    """UI 测试类别"""
    NAVIGATION = "navigation"
    FORM_SUBMIT = "form_submit"
    INTERACTION = "interaction"
    VISIBILITY = "visibility"
    ERROR = "error"


class SelectorStrategy(BaseModel):
    """单个选择器策略"""
    method: str          # "test_id" | "role" | "text" | "css" | "xpath"
    value: str           # 实际选择器值
    confidence: float    # 0.0-1.0, 预估稳定性


class UIElement(BaseModel):
    """页面上的可交互元素"""
    tag: str                                        # input, button, a, select ...
    element_type: ElementType = ElementType.OTHER
    text: str = ""                                  # 可见文本
    selectors: list[SelectorStrategy] = Field(default_factory=list)
    attributes: dict[str, str] = Field(default_factory=dict)
    is_visible: bool = True
    parent_context: str = ""                        # 父级上下文描述

    @property
    def best_selector(self) -> str:
        """返回最优选择器值"""
        if not self.selectors:
            return ""
        return self.selectors[0].value

    def to_prompt_str(self) -> str:
        """转为 prompt 友好的字符串"""
        parts = [f"<{self.tag}>"]
        if self.text:
            parts.append(f'text="{self.text[:80]}"')
        for key in ("id", "name", "data-testid", "aria-label", "placeholder", "type"):
            if key in self.attributes:
                parts.append(f'{key}="{self.attributes[key]}"')
        if self.selectors:
            parts.append(f'selector="{self.best_selector}"')
        return " ".join(parts)


class UIFormInfo(BaseModel):
    """表单结构信息"""
    action: str = ""
    method: str = "GET"
    fields: list[UIElement] = Field(default_factory=list)
    submit_button: UIElement | None = None

    @property
    def field_count(self) -> int:
        return len(self.fields)


class UIPageSnapshot(BaseModel):
    """页面快照 -- 爬取结果"""
    url: str
    title: str = ""
    elements: list[UIElement] = Field(default_factory=list)
    forms: list[UIFormInfo] = Field(default_factory=list)
    navigation_links: list[UIElement] = Field(default_factory=list)
    page_text_summary: str = ""  # 截断的页面文本

    @property
    def element_count(self) -> int:
        return len(self.elements)

    def to_prompt_str(self) -> str:
        """转为 prompt 友好的页面摘要"""
        lines = [
            f"# 页面: {self.title}",
            f"URL: {self.url}",
            "",
        ]

        # 表单
        if self.forms:
            lines.append(f"## 表单 ({len(self.forms)} 个)")
            for i, form in enumerate(self.forms, 1):
                lines.append(f"### 表单 {i}: {form.method} {form.action}")
                for field in form.fields:
                    lines.append(f"  - {field.to_prompt_str()}")
                if form.submit_button:
                    lines.append(f"  - [提交] {form.submit_button.to_prompt_str()}")
            lines.append("")

        # 导航链接
        if self.navigation_links:
            lines.append(f"## 导航链接 ({len(self.navigation_links)} 个)")
            for link in self.navigation_links[:20]:
                lines.append(f"  - {link.to_prompt_str()}")
            lines.append("")

        # 其他可交互元素
        other = [e for e in self.elements
                 if e.element_type not in (ElementType.LINK, ElementType.FORM)]
        if other:
            lines.append(f"## 可交互元素 ({len(other)} 个)")
            for elem in other[:30]:
                lines.append(f"  - {elem.to_prompt_str()}")
            lines.append("")

        # 页面文本摘要
        if self.page_text_summary:
            lines.append("## 页面文本摘要")
            lines.append(self.page_text_summary[:1500])

        return "\n".join(lines)


class UITestCaseSpec(BaseModel):
    """UI 测试用例规格 (LLM 分析阶段输出)"""
    name: str
    description: str
    category: UITestCategory = UITestCategory.INTERACTION
    steps: list[str] = Field(default_factory=list)
    target_elements: list[str] = Field(default_factory=list)
    assertions: list[str] = Field(default_factory=list)


class UITestPlan(BaseModel):
    """UI 测试计划"""
    page_url: str
    page_title: str = ""
    test_cases: list[UITestCaseSpec] = Field(default_factory=list)

    @property
    def total_cases(self) -> int:
        return len(self.test_cases)


class UIGenerationRequest(BaseModel):
    """UI 测试生成请求"""
    url: str
    output_dir: Path = Path("output_ui")
    model: str = ""
    cookies_file: Path | None = None
    storage_state: Path | None = None
    wait_for: str = ""        # CSS selector to wait for
    timeout: int = 30000      # navigation timeout (ms)
