"""测试增强器 - 基于知识库经验增强测试生成"""

import logging

from aitest.knowledge.learner import LearningEngine
from aitest.knowledge.store import KnowledgeStore

logger = logging.getLogger(__name__)


class TestEnhancer:
    """测试增强器

    利用知识库积累的历史经验来增强 LLM 提示词、
    推荐边界用例、预估测试质量。
    """

    def __init__(
        self,
        store: KnowledgeStore | None = None,
        learner: LearningEngine | None = None,
    ) -> None:
        self.store = store or KnowledgeStore()
        self.learner = learner or LearningEngine(self.store)

    async def enhance_prompt(
        self, base_prompt: str, endpoint: str, method: str = ""
    ) -> str:
        """基于知识库增强 LLM 提示词

        将历史测试经验注入到 base_prompt 中，帮助 LLM 生成更高质量的测试。

        Args:
            base_prompt: 原始提示词
            endpoint: API 端点路径
            method: HTTP 方法

        Returns:
            增强后的提示词
        """
        enhancements: list[str] = []

        # 1. 注入历史失败经验
        defects = await self.store.query_defect_patterns(endpoint)
        if defects:
            defect_types = list({d.defect_type for d in defects[:10]})
            defect_descs = [d.description for d in defects[:5] if d.description]
            enhancements.append(
                "[历史缺陷经验]\n"
                f"该端点曾发现以下类型的缺陷: {', '.join(defect_types)}\n"
                "请在生成测试时重点覆盖这些场景。"
            )
            if defect_descs:
                enhancements.append(
                    "典型缺陷描述:\n" + "\n".join(f"- {d[:200]}" for d in defect_descs)
                )

        # 2. 注入历史测试建议
        suggestions = await self.learner.get_suggestions(endpoint, method)
        if suggestions:
            enhancements.append(
                "[历史数据建议]\n" + "\n".join(f"- {s}" for s in suggestions)
            )

        # 3. 注入成功率信息
        records = await self.store.query_similar_tests(endpoint, method)
        if records:
            total = len(records)
            passed = sum(1 for r in records if r.outcome == "passed")
            pass_rate = passed / total if total > 0 else 0.0
            enhancements.append(
                f"[历史统计] 该端点共执行 {total} 次测试，通过率 {pass_rate:.0%}。"
            )

        # 组合增强内容
        if not enhancements:
            return base_prompt

        enhanced = base_prompt + "\n\n" + "=" * 40 + "\n"
        enhanced += "以下是基于历史测试经验的额外上下文，请参考:\n\n"
        enhanced += "\n\n".join(enhancements)
        enhanced += "\n" + "=" * 40

        logger.debug("提示词已增强，添加了 %d 条历史经验", len(enhancements))
        return enhanced

    async def suggest_edge_cases(
        self, endpoint: str, method: str = ""
    ) -> list[str]:
        """基于缺陷历史推荐边界测试用例

        分析历史缺陷数据，生成针对性的边界测试建议。

        Args:
            endpoint: API 端点路径
            method: HTTP 方法

        Returns:
            边界测试用例建议列表
        """
        edge_cases: list[str] = []

        # 基于缺陷类型推荐边界用例
        defects = await self.store.query_defect_patterns(endpoint)
        seen_types: set[str] = set()

        for defect in defects:
            dt = defect.defect_type
            if dt in seen_types:
                continue
            seen_types.add(dt)

            # 根据缺陷类型生成对应的边界测试建议
            suggestions = self._defect_type_to_edge_cases(dt)
            edge_cases.extend(suggestions)

        # 基于历史失败记录推荐
        records = await self.store.query_similar_tests(endpoint, method)
        failed_records = [r for r in records if r.outcome in ("failed", "error")]

        if failed_records:
            # 检查是否有超时问题
            has_timeout = any("timeout" in r.message.lower() for r in failed_records)
            if has_timeout:
                edge_cases.append("测试大数据量请求的响应时间（性能边界）")

            # 检查是否有认证问题
            has_auth = any(
                any(kw in r.message.lower() for kw in ("401", "403", "unauthorized"))
                for r in failed_records
            )
            if has_auth:
                edge_cases.append("测试过期/无效/空的认证令牌")
                edge_cases.append("测试不同权限角色的访问控制")

        # 通用边界建议（如果历史数据不足）
        if not edge_cases:
            edge_cases = self._get_generic_edge_cases(method)

        # 去重
        return list(dict.fromkeys(edge_cases))

    async def estimate_quality(
        self, endpoint: str, method: str = ""
    ) -> float:
        """基于历史数据预估测试质量

        综合考虑历史通过率、缺陷数量、测试覆盖情况。

        Args:
            endpoint: API 端点路径
            method: HTTP 方法

        Returns:
            预估质量分数 0.0 ~ 1.0
        """
        records = await self.store.query_similar_tests(endpoint, method)
        defects = await self.store.query_defect_patterns(endpoint)

        if not records:
            # 无历史数据，返回中等估计
            return 0.5

        total = len(records)
        passed = sum(1 for r in records if r.outcome == "passed")
        pass_rate = passed / total if total > 0 else 0.0

        # 综合评分：通过率权重 0.6，缺陷发现能力权重 0.2，数据量权重 0.2
        # 通过率分
        rate_score = pass_rate

        # 缺陷发现能力分：有缺陷记录说明测试有效
        defect_score = min(len(defects) / 10, 1.0) if defects else 0.0

        # 数据量分：样本越多越可靠
        volume_score = min(total / 20, 1.0)

        quality = rate_score * 0.6 + defect_score * 0.2 + volume_score * 0.2

        logger.debug(
            "端点 %s %s 质量预估: %.2f (通过率=%.2f, 缺陷=%.2f, 数据量=%.2f)",
            method, endpoint, quality, rate_score, defect_score, volume_score,
        )
        return round(quality, 3)

    # ── 内部工具方法 ──────────────────────────────────────────────

    @staticmethod
    def _defect_type_to_edge_cases(defect_type: str) -> list[str]:
        """根据缺陷类型生成边界测试建议"""
        mapping = {
            "status_code_mismatch": [
                "验证各种 HTTP 状态码的正确返回",
                "测试请求参数缺失时的错误状态码",
            ],
            "timeout": [
                "测试大数据量请求的超时处理",
                "测试并发请求下的响应时间",
            ],
            "connection_error": [
                "测试服务不可用时的错误处理",
                "测试网络中断后的重试机制",
            ],
            "assertion_error": [
                "验证响应体结构是否符合文档定义",
                "测试响应字段类型的正确性",
            ],
            "json_decode_error": [
                "测试非 JSON 格式的错误响应",
                "测试空响应体的处理",
            ],
            "authentication_error": [
                "测试无认证信息的请求",
                "测试过期令牌的处理",
                "测试权限不足的场景",
            ],
            "not_found": [
                "测试不存在的资源 ID",
                "测试已删除资源的访问",
            ],
            "server_error": [
                "测试异常输入是否导致服务端错误",
                "测试极端参数值（超大、超小、特殊字符）",
            ],
            "validation_error": [
                "测试各字段的类型校验（字符串传数字等）",
                "测试必填字段缺失的场景",
                "测试字段长度超限的场景",
            ],
        }
        return mapping.get(defect_type, [])

    @staticmethod
    def _get_generic_edge_cases(method: str = "") -> list[str]:
        """获取通用的边界测试建议"""
        generic = [
            "测试空请求体",
            "测试超长字符串输入",
            "测试特殊字符输入（SQL注入、XSS payload）",
            "测试并发请求的一致性",
        ]

        method_upper = method.upper()
        if method_upper in ("POST", "PUT", "PATCH"):
            generic.extend([
                "测试重复提交（幂等性）",
                "测试请求体字段类型错误",
                "测试必填字段逐个缺失",
            ])
        elif method_upper == "GET":
            generic.extend([
                "测试分页参数的边界值（0、负数、超大页码）",
                "测试排序参数的各种组合",
            ])
        elif method_upper == "DELETE":
            generic.extend([
                "测试删除不存在的资源",
                "测试重复删除同一资源",
            ])

        return generic
