"""PRD prompt 渲染测试"""

import pytest

from aitest.prompts.prd_prompts import (
    PRD_ANALYZE_SYSTEM,
    PRD_GENERATE_SYSTEM,
    PRD_MAP_SYSTEM,
    render_prd_analyze_prompt,
    render_prd_generate_prompt,
    render_prd_map_prompt,
)


class TestPRDPrompts:
    def test_system_prompts_not_empty(self):
        assert len(PRD_ANALYZE_SYSTEM) > 20
        assert len(PRD_MAP_SYSTEM) > 20
        assert len(PRD_GENERATE_SYSTEM) > 20

    def test_render_analyze(self):
        result = render_prd_analyze_prompt(
            prd_text="用户可以搜索商品",
            base_url="http://localhost:3000",
        )
        assert "用户可以搜索商品" in result
        assert "http://localhost:3000" in result
        assert "test_scenarios" in result  # JSON 格式示例

    def test_render_map(self):
        result = render_prd_map_prompt(
            scenario_json='{"name": "test_search"}',
            page_snapshots={
                "http://localhost/": "Button: 搜索\nInput: search",
            },
        )
        assert "test_search" in result
        assert "http://localhost/" in result
        assert "resolved_steps" in result

    def test_render_generate(self):
        result = render_prd_generate_prompt(
            resolved_scenario_json='{"name": "test_search", "steps": []}',
            page_elements={"http://localhost/": "Button: 搜索"},
        )
        assert "test_search" in result
        assert "Playwright" in result

    def test_templates_exist(self):
        """模板文件应存在且可正常加载"""
        # 如果模板不存在，render 函数会抛出 TemplateNotFound
        render_prd_analyze_prompt("test", "http://test")
        render_prd_map_prompt("{}", {})
        render_prd_generate_prompt("{}", {})
