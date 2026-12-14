"""测试用例设计器 - 将 PRD 分析结果转换为结构化测试用例

从 PRDAnalysisResult 提取测试用例，输出标准 JSON 格式，
兼容 test-case-workflow 的用例结构。
"""

import json
import logging
from pathlib import Path

from pydantic import BaseModel, Field

from aitest.models.prd_schema import PRDAnalysisResult, FlowScenarioSpec

logger = logging.getLogger(__name__)

# 优先级映射：PRD 分析的 high/medium/low → P0/P1/P2
_PRIORITY_MAP = {
    "high": "P0",
    "medium": "P1",
    "low": "P2",
}


class TestCase(BaseModel):
    """标准测试用例（兼容 test-case-workflow JSON 格式）"""

    id: str = ""
    name: str = ""
    module: str = ""
    preconditions: str = ""
    steps: str = ""
    expected_result: str = ""
    priority: str = "P1"
    test_type: str = "功能测试"


class TestCaseDesigner:
    """将 PRD 分析结果转换为结构化测试用例列表"""

    @staticmethod
    def from_analysis(analysis: PRDAnalysisResult) -> list[TestCase]:
        """从 PRDAnalysisResult 生成测试用例列表"""
        cases: list[TestCase] = []
        idx = 1

        for scenario in analysis.test_scenarios:
            case = TestCaseDesigner._scenario_to_case(scenario, idx)
            cases.append(case)
            idx += 1

        return cases

    @staticmethod
    def _scenario_to_case(scenario: FlowScenarioSpec, idx: int) -> TestCase:
        """将单个场景转为 TestCase"""
        # 步骤文本
        step_lines = []
        expected_lines = []
        for i, step in enumerate(scenario.steps, 1):
            step_lines.append(f"{i}. [{step.page_hint}] {step.action}")
            if step.expected:
                expected_lines.append(f"{i}. {step.expected}")

        # 前置条件
        preconditions = "；".join(scenario.preconditions) if scenario.preconditions else "系统可访问"

        # 优先级映射
        priority = _PRIORITY_MAP.get(scenario.priority, "P1")

        # 所属模块：从场景名推断
        module = TestCaseDesigner._infer_module(scenario.name)

        return TestCase(
            id=f"TC{idx:04d}",
            name=scenario.description or scenario.name,
            module=module,
            preconditions=preconditions,
            steps="\n".join(step_lines),
            expected_result="\n".join(expected_lines) if expected_lines else "操作成功，页面状态符合预期",
            priority=priority,
            test_type="端到端测试",
        )

    @staticmethod
    def _infer_module(name: str) -> str:
        """从场景名推断所属模块"""
        # 去掉 test_ 前缀，取第一个词作为模块名
        clean = name.removeprefix("test_")
        parts = clean.split("_")
        if parts:
            return parts[0].capitalize()
        return "通用"

    @staticmethod
    def to_json(cases: list[TestCase], pretty: bool = True) -> str:
        """将用例列表序列化为 JSON 字符串"""
        data = [c.model_dump() for c in cases]
        return json.dumps(data, ensure_ascii=False, indent=2 if pretty else None)

    @staticmethod
    def save_json(cases: list[TestCase], output_path: Path) -> Path:
        """将用例列表保存为 JSON 文件"""
        output_path = Path(output_path)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        content = TestCaseDesigner.to_json(cases)
        output_path.write_text(content, encoding="utf-8")
        logger.info("测试用例 JSON 已保存: %s (%d 条)", output_path, len(cases))
        return output_path
