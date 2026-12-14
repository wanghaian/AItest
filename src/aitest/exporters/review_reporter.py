"""用例评审报告生成器

对测试用例进行自动评审，检查覆盖度、优先级分布、步骤完整性等，
输出 Markdown 格式评审报告。
"""

import logging
from datetime import datetime
from pathlib import Path

from pydantic import BaseModel, Field

from aitest.exporters.test_case_designer import TestCase
from aitest.models.prd_schema import PRDAnalysisResult

logger = logging.getLogger(__name__)


class ReviewItem(BaseModel):
    """单条评审问题"""

    level: str = "info"  # error / warning / info
    category: str = ""
    message: str = ""


class ReviewResult(BaseModel):
    """评审结果"""

    total_cases: int = 0
    priority_distribution: dict[str, int] = Field(default_factory=dict)
    module_distribution: dict[str, int] = Field(default_factory=dict)
    issues: list[ReviewItem] = Field(default_factory=list)
    score: int = 100  # 满分 100
    passed: bool = True

    @property
    def error_count(self) -> int:
        return sum(1 for i in self.issues if i.level == "error")

    @property
    def warning_count(self) -> int:
        return sum(1 for i in self.issues if i.level == "warning")


class ReviewReporter:
    """测试用例自动评审器"""

    @staticmethod
    def review(
        cases: list[TestCase],
        analysis: PRDAnalysisResult | None = None,
    ) -> ReviewResult:
        """对测试用例列表进行自动评审

        Args:
            cases: 待评审的测试用例列表
            analysis: PRD 分析结果（可选，用于覆盖度检查）

        Returns:
            ReviewResult 评审结果
        """
        result = ReviewResult(total_cases=len(cases))
        issues: list[ReviewItem] = []

        if not cases:
            issues.append(ReviewItem(
                level="error", category="覆盖度", message="没有生成任何测试用例"
            ))
            result.issues = issues
            result.score = 0
            result.passed = False
            return result

        # 优先级分布
        for case in cases:
            p = case.priority
            result.priority_distribution[p] = result.priority_distribution.get(p, 0) + 1

        # 模块分布
        for case in cases:
            m = case.module or "未分类"
            result.module_distribution[m] = result.module_distribution.get(m, 0) + 1

        # 检查 1：缺少 P0 用例
        if result.priority_distribution.get("P0", 0) == 0:
            issues.append(ReviewItem(
                level="warning", category="优先级",
                message="没有 P0 级（最高优先级）用例，建议检查是否有遗漏的核心场景",
            ))

        # 检查 2：步骤为空
        empty_steps = [c for c in cases if not c.steps.strip()]
        if empty_steps:
            issues.append(ReviewItem(
                level="error", category="完整性",
                message=f"{len(empty_steps)} 个用例缺少测试步骤: "
                        + ", ".join(c.id for c in empty_steps),
            ))

        # 检查 3：预期结果为空
        empty_expected = [c for c in cases if not c.expected_result.strip()]
        if empty_expected:
            issues.append(ReviewItem(
                level="warning", category="完整性",
                message=f"{len(empty_expected)} 个用例缺少预期结果",
            ))

        # 检查 4：用例数量 vs 场景数量
        if analysis and analysis.total_scenarios > 0:
            coverage = len(cases) / analysis.total_scenarios
            if coverage < 1.0:
                issues.append(ReviewItem(
                    level="warning", category="覆盖度",
                    message=f"用例覆盖率 {coverage:.0%}（{len(cases)}/{analysis.total_scenarios} 场景）",
                ))

        # 检查 5：重复用例名
        names = [c.name for c in cases]
        dup_names = [n for n in set(names) if names.count(n) > 1]
        if dup_names:
            issues.append(ReviewItem(
                level="warning", category="规范性",
                message=f"存在重复用例名称: {', '.join(dup_names)}",
            ))

        # 计算评分
        score = 100
        for item in issues:
            if item.level == "error":
                score -= 20
            elif item.level == "warning":
                score -= 5
        score = max(0, score)

        result.issues = issues
        result.score = score
        result.passed = score >= 60

        return result

    @staticmethod
    def to_markdown(
        result: ReviewResult,
        project_name: str = "",
    ) -> str:
        """将评审结果渲染为 Markdown 报告"""
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        status = "PASS" if result.passed else "FAIL"
        status_icon = "[PASS]" if result.passed else "[FAIL]"

        lines = [
            f"# 测试用例评审报告",
            "",
        ]
        if project_name:
            lines.append(f"**项目**: {project_name}  ")
        lines.extend([
            f"**评审时间**: {now}  ",
            f"**用例总数**: {result.total_cases}  ",
            f"**评审得分**: {result.score}/100  ",
            f"**评审结论**: {status_icon} {status}",
            "",
            "## 优先级分布",
            "",
            "| 优先级 | 数量 |",
            "|--------|------|",
        ])
        for p in ["P0", "P1", "P2"]:
            count = result.priority_distribution.get(p, 0)
            lines.append(f"| {p} | {count} |")

        lines.extend([
            "",
            "## 模块分布",
            "",
            "| 模块 | 用例数 |",
            "|------|--------|",
        ])
        for m, count in sorted(result.module_distribution.items()):
            lines.append(f"| {m} | {count} |")

        if result.issues:
            lines.extend([
                "",
                "## 评审发现",
                "",
            ])
            for item in result.issues:
                level_tag = {"error": "[ERROR]", "warning": "[WARN]", "info": "[INFO]"}.get(
                    item.level, "[INFO]"
                )
                lines.append(f"- {level_tag} **{item.category}**: {item.message}")
        else:
            lines.extend([
                "",
                "## 评审发现",
                "",
                "无问题，用例设计规范完整。",
            ])

        lines.extend([
            "",
            "---",
            "*由 AItest 自动生成*",
        ])

        return "\n".join(lines)

    @staticmethod
    def save_report(
        result: ReviewResult,
        output_path: Path,
        project_name: str = "",
    ) -> Path:
        """将评审报告保存为 Markdown 文件"""
        output_path = Path(output_path)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        content = ReviewReporter.to_markdown(result, project_name)
        output_path.write_text(content, encoding="utf-8")
        logger.info("评审报告已保存: %s", output_path)
        return output_path
