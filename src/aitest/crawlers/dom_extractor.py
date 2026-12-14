"""Playwright DOM 抓取器

使用 Playwright 无头浏览器抓取页面，提取可交互元素，
为每个元素生成多种选择器策略（自愈选择器）。
"""

import json
import logging
from pathlib import Path

from aitest.models.ui_schema import (
    ElementType,
    SelectorStrategy,
    UIElement,
    UIFormInfo,
    UIPageSnapshot,
)

logger = logging.getLogger(__name__)

# 最大提取元素数
MAX_ELEMENTS = 100

# 在浏览器中执行的 JS：提取所有可交互元素信息
_EXTRACT_ELEMENTS_JS = """
() => {
    const INTERACTIVE = 'a[href], button, input, select, textarea, ' +
        '[role="button"], [role="link"], [onclick], [tabindex]';
    const elements = document.querySelectorAll(INTERACTIVE);
    const results = [];

    for (const el of elements) {
        // 跳过隐藏元素
        const style = window.getComputedStyle(el);
        if (style.display === 'none' || style.visibility === 'hidden') continue;
        const rect = el.getBoundingClientRect();
        if (rect.width === 0 && rect.height === 0) continue;

        const tag = el.tagName.toLowerCase();
        const text = (el.innerText || el.textContent || '').trim().substring(0, 100);
        const attrs = {};
        for (const attr of ['id', 'name', 'type', 'href', 'value', 'placeholder',
                            'data-testid', 'aria-label', 'role', 'class', 'action',
                            'method', 'for']) {
            const v = el.getAttribute(attr);
            if (v) attrs[attr] = v.substring(0, 200);
        }

        results.push({ tag, text, attrs, visible: true });
        if (results.length >= 200) break;
    }
    return results;
}
"""

# 在浏览器中执行的 JS：提取表单结构
_EXTRACT_FORMS_JS = """
() => {
    const forms = document.querySelectorAll('form');
    const results = [];
    for (const form of forms) {
        const action = form.getAttribute('action') || '';
        const method = (form.getAttribute('method') || 'GET').toUpperCase();
        const fields = [];
        const inputs = form.querySelectorAll('input, select, textarea');
        for (const inp of inputs) {
            const tag = inp.tagName.toLowerCase();
            const text = (inp.placeholder || inp.getAttribute('aria-label') || '').trim();
            const attrs = {};
            for (const attr of ['id', 'name', 'type', 'placeholder',
                                'data-testid', 'aria-label', 'required', 'value']) {
                const v = inp.getAttribute(attr);
                if (v) attrs[attr] = v.substring(0, 200);
            }
            fields.push({ tag, text, attrs, visible: true });
        }
        // 查找提交按钮
        let submitBtn = form.querySelector('button[type="submit"], input[type="submit"]');
        if (!submitBtn) submitBtn = form.querySelector('button');
        let submit = null;
        if (submitBtn) {
            const stag = submitBtn.tagName.toLowerCase();
            const stext = (submitBtn.innerText || submitBtn.value || '').trim();
            const sattrs = {};
            for (const attr of ['id', 'name', 'type', 'data-testid', 'aria-label']) {
                const v = submitBtn.getAttribute(attr);
                if (v) sattrs[attr] = v;
            }
            submit = { tag: stag, text: stext, attrs: sattrs, visible: true };
        }
        results.push({ action, method, fields, submit });
    }
    return results;
}
"""

# 获取页面文本摘要
_PAGE_TEXT_JS = """
() => {
    return (document.body.innerText || '').substring(0, 2000);
}
"""


def _classify_element(tag: str, attrs: dict[str, str]) -> ElementType:
    """根据标签和属性判断元素类型"""
    if tag == "a":
        return ElementType.LINK
    if tag == "button" or attrs.get("role") == "button":
        return ElementType.BUTTON
    if tag == "select":
        return ElementType.SELECT
    if tag == "textarea":
        return ElementType.TEXTAREA
    if tag == "input":
        input_type = attrs.get("type", "text").lower()
        if input_type == "checkbox":
            return ElementType.CHECKBOX
        if input_type == "radio":
            return ElementType.RADIO
        if input_type in ("submit", "button"):
            return ElementType.BUTTON
        return ElementType.INPUT
    if tag == "form":
        return ElementType.FORM
    return ElementType.OTHER


def _build_selectors(tag: str, text: str, attrs: dict[str, str]) -> list[SelectorStrategy]:
    """为元素构建多种选择器策略，按稳定性降序排列"""
    selectors = []

    # 1. data-testid（最稳定）
    if "data-testid" in attrs:
        selectors.append(SelectorStrategy(
            method="test_id",
            value=f'[data-testid="{attrs["data-testid"]}"]',
            confidence=0.95,
        ))

    # 2. aria-label + role
    if "aria-label" in attrs:
        role = attrs.get("role", tag)
        selectors.append(SelectorStrategy(
            method="role",
            value=f'role={role}[name="{attrs["aria-label"]}"]',
            confidence=0.85,
        ))

    # 3. id（通常稳定）
    if "id" in attrs:
        selectors.append(SelectorStrategy(
            method="css",
            value=f'#{attrs["id"]}',
            confidence=0.80,
        ))

    # 4. name 属性
    if "name" in attrs:
        selectors.append(SelectorStrategy(
            method="css",
            value=f'{tag}[name="{attrs["name"]}"]',
            confidence=0.70,
        ))

    # 5. placeholder
    if "placeholder" in attrs:
        selectors.append(SelectorStrategy(
            method="css",
            value=f'{tag}[placeholder="{attrs["placeholder"]}"]',
            confidence=0.60,
        ))

    # 6. 文本内容（适用于按钮和链接）
    if text and tag in ("button", "a") and len(text) < 50:
        selectors.append(SelectorStrategy(
            method="text",
            value=f'text="{text}"',
            confidence=0.50,
        ))

    # 7. CSS 类（稳定性最低）
    if "class" in attrs and "id" not in attrs:
        cls = attrs["class"].split()[0] if attrs["class"] else ""
        if cls and len(cls) < 40:
            selectors.append(SelectorStrategy(
                method="css",
                value=f'{tag}.{cls}',
                confidence=0.30,
            ))

    return selectors


def _raw_to_ui_element(raw: dict) -> UIElement:
    """将 JS 提取的原始数据转为 UIElement"""
    tag = raw.get("tag", "")
    text = raw.get("text", "")
    attrs = raw.get("attrs", {})
    visible = raw.get("visible", True)

    return UIElement(
        tag=tag,
        element_type=_classify_element(tag, attrs),
        text=text,
        selectors=_build_selectors(tag, text, attrs),
        attributes=attrs,
        is_visible=visible,
    )


class DOMExtractor:
    """Playwright DOM 抓取器

    使用无头浏览器访问页面，提取可交互元素并构建 UIPageSnapshot。
    支持 cookies 和 storage state 用于认证页面。
    """

    def __init__(
        self,
        browser_type: str = "chromium",
        headless: bool = True,
    ) -> None:
        self.browser_type = browser_type
        self.headless = headless

    async def extract(
        self,
        url: str,
        timeout: int = 30000,
        cookies_file: Path | None = None,
        storage_state: Path | None = None,
        wait_for: str = "",
    ) -> UIPageSnapshot:
        """抓取页面并提取可交互元素

        Args:
            url: 目标页面 URL
            timeout: 导航超时时间 (ms)
            cookies_file: cookies JSON 文件路径
            storage_state: Playwright storage state 文件路径
            wait_for: 等待指定 CSS 选择器出现后再提取

        Returns:
            UIPageSnapshot 页面快照
        """
        from playwright.async_api import async_playwright

        async with async_playwright() as p:
            browser_launcher = getattr(p, self.browser_type)
            browser = await browser_launcher.launch(headless=self.headless)

            # 创建上下文（支持 storage state）
            context_kwargs: dict = {}
            if storage_state and storage_state.exists():
                context_kwargs["storage_state"] = str(storage_state)

            context = await browser.new_context(**context_kwargs)

            # 注入 cookies
            if cookies_file and cookies_file.exists():
                cookies_data = json.loads(cookies_file.read_text(encoding="utf-8"))
                await context.add_cookies(cookies_data)

            page = await context.new_page()
            page.set_default_timeout(timeout)

            try:
                logger.info("Navigating to %s", url)
                # 先用 domcontentloaded 确保页面基本加载，
                # 再额外等待一小段时间让 SPA 渲染完成
                await page.goto(url, wait_until="domcontentloaded", timeout=timeout)
                # 给 SPA 框架时间渲染动态内容
                try:
                    await page.wait_for_load_state("networkidle", timeout=10000)
                except Exception:
                    logger.debug("networkidle timeout, proceeding with current state")

                # 等待指定元素
                if wait_for:
                    logger.info("Waiting for selector: %s", wait_for)
                    await page.wait_for_selector(wait_for, timeout=timeout)

                # 获取页面标题
                title = await page.title()
                logger.info("Page title: %s", title)

                # 提取元素
                raw_elements = await page.evaluate(_EXTRACT_ELEMENTS_JS)
                raw_forms = await page.evaluate(_EXTRACT_FORMS_JS)
                page_text = await page.evaluate(_PAGE_TEXT_JS)

            finally:
                await browser.close()

        # 转换为 UIElement
        all_elements = []
        for raw in raw_elements[:MAX_ELEMENTS]:
            all_elements.append(_raw_to_ui_element(raw))

        # 分类：导航链接 vs 其他
        nav_links = [e for e in all_elements if e.element_type == ElementType.LINK]

        # 转换表单
        forms = []
        for raw_form in raw_forms:
            fields = [_raw_to_ui_element(f) for f in raw_form.get("fields", [])]
            submit_raw = raw_form.get("submit")
            submit_btn = _raw_to_ui_element(submit_raw) if submit_raw else None
            forms.append(UIFormInfo(
                action=raw_form.get("action", ""),
                method=raw_form.get("method", "GET"),
                fields=fields,
                submit_button=submit_btn,
            ))

        snapshot = UIPageSnapshot(
            url=url,
            title=title,
            elements=all_elements,
            forms=forms,
            navigation_links=nav_links,
            page_text_summary=page_text,
        )

        logger.info(
            "Extracted %d elements, %d forms, %d nav links",
            len(all_elements), len(forms), len(nav_links),
        )

        return snapshot
