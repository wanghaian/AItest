"""持续学习引擎 - 从测试结果中提取模式和改进建议"""

import logging
from collections import defaultdict
from datetime import datetime, timedelta

from pydantic import BaseModel, Field

from aitest.executor.runner import RunResult
from aitest.knowledge.store import KnowledgeStore
from aitest.models.knowledge_schema import LearningInsight, QualityTrend

logger = logging.getLogger(__name__)


class TestPattern(BaseModel):
    """测试模式 - 从历史数据中提炼的端点测试规律"""

    endpoint_pattern: str = ""  # 端点路径模式
    common_assertions: list[str] = Field(default_factory=list)  # 常见断言
    failure_reasons: list[str] = Field(default_factory=list)  # 常见失败原因
    success_rate: float = 0.0  # 历史成功率


class LearningEngine:
    """持续学习引擎

    从测试执行结果中学习，积累测试经验，提供改进建议。
    """

    def __init__(self, store: KnowledgeStore | None = None) -> None:
        self.store = store or KnowledgeStore()

    async def learn_from_result(self, run_result: RunResult) -> int:
        """从测试执行结果中学习

        将 RunResult 中的每个测试用例保存到知识库，
        对失败用例自动提取缺陷信息。

        Args:
            run_result: pytest 执行结果

        Returns:
            本次学习保存的记录数
        """
        saved = 0
        for tc in run_result.test_cases:
            # 从 nodeid 中尝试解析端点信息
            endpoint, method = self._parse_endpoint_from_nodeid(tc.nodeid)

            # 保存测试结果
            await self.store.save_test_result(
                test_id=tc.nodeid,
                endpoint=endpoint,
                result=tc.outcome,
                method=method,
                duration=tc.duration,
                message=tc.message,
                metadata={"nodeid": tc.nodeid},
            )
            saved += 1

            # 对失败/错误用例，自动生成缺陷记录
            if tc.outcome in ("failed", "error"):
                defect_type = self._classify_defect(tc.message)
                await self.store.save_defect({
                    "endpoint": endpoint,
                    "method": method,
                    "defect_type": defect_type,
                    "description": tc.message[:500],  # 截断过长信息
                    "test_id": tc.nodeid,
                    "severity": self._estimate_severity(defect_type, tc.message),
                })

        logger.info("从执行结果中学习了 %d 条测试记录", saved)
        return saved

    async def get_suggestions(self, endpoint: str, method: str = "") -> list[str]:
        """基于历史数据提供测试改进建议

        分析该端点的历史测试情况，给出针对性建议。

        Args:
            endpoint: API 端点路径
            method: HTTP 方法

        Returns:
            建议列表
        """
        suggestions: list[str] = []

        # 查询历史测试记录
        records = await self.store.query_similar_tests(endpoint, method)
        if not records:
            suggestions.append("该端点无历史测试数据，建议先执行一轮基准测试")
            return suggestions

        # 统计通过率
        total = len(records)
        passed = sum(1 for r in records if r.outcome == "passed")
        pass_rate = passed / total if total > 0 else 0.0

        if pass_rate < 0.5:
            suggestions.append(
                f"该端点历史通过率较低 ({pass_rate:.0%})，"
                "建议重点检查接口实现或测试用例是否匹配当前版本"
            )
        elif pass_rate < 0.8:
            suggestions.append(
                f"该端点通过率为 {pass_rate:.0%}，仍有改进空间，"
                "建议分析失败用例的共性"
            )

        # 分析常见失败原因
        failure_msgs = [r.message for r in records if r.outcome == "failed" and r.message]
        if failure_msgs:
            # 提取高频关键词
            keywords = self._extract_failure_keywords(failure_msgs)
            if keywords:
                suggestions.append(
                    f"常见失败关键词: {', '.join(keywords[:5])}，建议针对这些场景加强测试"
                )

        # 查询缺陷模式
        defects = await self.store.query_defect_patterns(endpoint)
        if defects:
            defect_types = list({d.defect_type for d in defects})
            suggestions.append(
                f"历史缺陷类型: {', '.join(defect_types[:5])}，建议在新测试中覆盖这些场景"
            )

        # 检查测试覆盖度
        if total < 5:
            suggestions.append("历史测试样本较少，建议增加更多测试用例以提高统计可靠性")

        return suggestions

    async def get_quality_trend(self, days: int = 30) -> list[QualityTrend]:
        """获取最近 N 天的质量趋势

        Args:
            days: 查询天数，默认 30 天

        Returns:
            按天汇总的质量趋势数据
        """
        db = await self.store._ensure_db()
        cutoff = (datetime.now() - timedelta(days=days)).isoformat()

        rows = await db.execute_fetchall(
            """SELECT
                DATE(created_at) as date,
                COUNT(*) as total,
                SUM(CASE WHEN outcome='passed' THEN 1 ELSE 0 END) as passed,
                SUM(CASE WHEN outcome='failed' THEN 1 ELSE 0 END) as failed,
                SUM(CASE WHEN outcome='error' THEN 1 ELSE 0 END) as error,
                SUM(CASE WHEN outcome='skipped' THEN 1 ELSE 0 END) as skipped,
                AVG(duration) as avg_duration
               FROM test_records
               WHERE created_at >= ?
               GROUP BY DATE(created_at)
               ORDER BY date ASC""",
            (cutoff,),
        )

        trends = []
        for row in rows:
            d = dict(row)
            total = d.get("total", 0) or 0
            passed = d.get("passed", 0) or 0
            trends.append(QualityTrend(
                date=d.get("date", ""),
                total=total,
                passed=passed,
                failed=d.get("failed", 0) or 0,
                error=d.get("error", 0) or 0,
                skipped=d.get("skipped", 0) or 0,
                pass_rate=passed / total if total > 0 else 0.0,
                avg_duration=d.get("avg_duration", 0.0) or 0.0,
            ))

        return trends

    async def get_failure_patterns(self) -> list[TestPattern]:
        """获取常见失败模式

        按端点聚合，统计各端点的失败原因和成功率。

        Returns:
            按成功率升序排列的测试模式列表
        """
        db = await self.store._ensure_db()

        # 按端点聚合统计
        rows = await db.execute_fetchall(
            """SELECT
                endpoint,
                COUNT(*) as total,
                SUM(CASE WHEN outcome='passed' THEN 1 ELSE 0 END) as passed
               FROM test_records
               WHERE endpoint != ''
               GROUP BY endpoint
               HAVING total >= 2
               ORDER BY (CAST(passed AS REAL) / total) ASC"""
        )

        patterns = []
        for row in rows:
            d = dict(row)
            endpoint = d.get("endpoint", "")
            total = d.get("total", 0) or 0
            passed = d.get("passed", 0) or 0
            success_rate = passed / total if total > 0 else 0.0

            # 获取该端点的失败原因
            fail_rows = await db.execute_fetchall(
                """SELECT DISTINCT message FROM test_records
                   WHERE endpoint = ? AND outcome IN ('failed', 'error')
                     AND message != ''
                   LIMIT 10""",
                (endpoint,),
            )
            failure_reasons = [dict(r).get("message", "") for r in fail_rows]

            # 获取关联的缺陷类型作为 common_assertions
            defect_rows = await db.execute_fetchall(
                """SELECT DISTINCT defect_type FROM defect_records
                   WHERE endpoint = ?
                   LIMIT 10""",
                (endpoint,),
            )
            common_assertions = [dict(r).get("defect_type", "") for r in defect_rows]

            patterns.append(TestPattern(
                endpoint_pattern=endpoint,
                common_assertions=common_assertions,
                failure_reasons=failure_reasons,
                success_rate=success_rate,
            ))

        return patterns

    # ── 内部工具方法 ──────────────────────────────────────────────

    @staticmethod
    def _parse_endpoint_from_nodeid(nodeid: str) -> tuple[str, str]:
        """从 pytest nodeid 中尝试解析端点和方法信息

        例: test_users_get.py::test_get_users -> (/users, GET)

        Args:
            nodeid: pytest 的测试用例标识

        Returns:
            (endpoint, method) 元组
        """
        # 提取文件名部分
        filename = nodeid.split("::")[0] if "::" in nodeid else nodeid
        # 去掉 test_ 前缀和 .py 后缀
        name = filename.replace("test_", "").replace(".py", "")

        # 尝试解析 HTTP 方法（文件名通常以 _get, _post 等结尾）
        method = ""
        for m in ("get", "post", "put", "delete", "patch", "head", "options"):
            if name.endswith(f"_{m}"):
                method = m.upper()
                name = name[: -(len(m) + 1)]
                break

        # 将下划线转换回路径
        endpoint = "/" + name.replace("_", "/") if name else ""

        return endpoint, method

    @staticmethod
    def _classify_defect(message: str) -> str:
        """根据错误信息对缺陷进行分类

        Args:
            message: 错误信息文本

        Returns:
            缺陷类型字符串
        """
        msg_lower = message.lower()

        # 按关键词匹配缺陷类型
        classifiers = {
            "status_code_mismatch": ["assert", "status_code", "status code", "expected 2", "expected 4"],
            "timeout": ["timeout", "timed out", "timeouterror"],
            "connection_error": ["connection", "refused", "connectionerror", "unreachable"],
            "assertion_error": ["assertionerror", "assert "],
            "json_decode_error": ["json", "decode", "jsondecodeerror"],
            "authentication_error": ["401", "unauthorized", "forbidden", "403"],
            "not_found": ["404", "not found"],
            "server_error": ["500", "502", "503", "internal server error"],
            "validation_error": ["422", "validation", "pydantic"],
        }

        for defect_type, keywords in classifiers.items():
            if any(kw in msg_lower for kw in keywords):
                return defect_type

        return "unknown"

    @staticmethod
    def _estimate_severity(defect_type: str, message: str) -> str:
        """根据缺陷类型估算严重级别

        Args:
            defect_type: 缺陷类型
            message: 错误信息

        Returns:
            严重级别: low / medium / high / critical
        """
        severity_map = {
            "server_error": "critical",
            "authentication_error": "high",
            "connection_error": "high",
            "timeout": "high",
            "status_code_mismatch": "medium",
            "assertion_error": "medium",
            "validation_error": "medium",
            "json_decode_error": "low",
            "not_found": "low",
        }
        return severity_map.get(defect_type, "medium")

    @staticmethod
    def _extract_failure_keywords(messages: list[str]) -> list[str]:
        """从失败信息中提取高频关键词

        Args:
            messages: 失败信息列表

        Returns:
            按频率降序的关键词列表
        """
        # 简单的关键词提取：统计有意义的词语出现频率
        stop_words = {
            "the", "is", "at", "in", "of", "and", "or", "a", "an",
            "to", "for", "not", "assert", "error", "test", "expected",
            "true", "false", "none",
        }
        word_counts: dict[str, int] = defaultdict(int)

        for msg in messages:
            words = msg.lower().split()
            for word in words:
                # 清理标点
                clean = word.strip("()[]{}:,.'\"<>!=")
                if len(clean) > 2 and clean not in stop_words and not clean.isdigit():
                    word_counts[clean] += 1

        # 按频率降序排列
        sorted_words = sorted(word_counts.items(), key=lambda x: x[1], reverse=True)
        return [w for w, _ in sorted_words]
