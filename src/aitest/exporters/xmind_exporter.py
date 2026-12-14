"""XMind 思维导图导出器

将测试用例导出为 XMind 2024 兼容格式（.xmind = zip 包含 content.json）。
"""

import json
import logging
import uuid
import zipfile
from datetime import datetime, timezone
from io import BytesIO
from pathlib import Path

from aitest.exporters.test_case_designer import TestCase

logger = logging.getLogger(__name__)


class XMindExporter:
    """将测试用例列表导出为 XMind 思维导图文件"""

    @staticmethod
    def export(
        cases: list[TestCase],
        output_path: Path,
        project_name: str = "测试用例",
    ) -> Path:
        """导出 XMind 文件

        Args:
            cases: 测试用例列表
            output_path: 输出文件路径（.xmind）
            project_name: 根节点名称

        Returns:
            实际写入的文件路径
        """
        output_path = Path(output_path)
        output_path.parent.mkdir(parents=True, exist_ok=True)

        buffer = BytesIO()
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as zf:
            # content.json - 主要内容
            content = XMindExporter._build_content(cases, project_name)
            zf.writestr("content.json", content.encode("utf-8"))

            # manifest.json
            manifest = json.dumps(
                {"file-entries": {"content.json": {}, "metadata.json": {}}},
                ensure_ascii=False,
            )
            zf.writestr("manifest.json", manifest.encode("utf-8"))

            # metadata.json
            metadata = json.dumps(
                {
                    "creator": {"name": "AItest", "version": "1.0.0"},
                    "created": datetime.now(timezone.utc).strftime(
                        "%Y-%m-%dT%H:%M:%SZ"
                    ),
                    "version": "2.0",
                },
                ensure_ascii=False,
            )
            zf.writestr("metadata.json", metadata.encode("utf-8"))

        output_path.write_bytes(buffer.getvalue())
        logger.info("XMind 文件已导出: %s (%d 用例)", output_path, len(cases))
        return output_path

    @staticmethod
    def _build_content(cases: list[TestCase], project_name: str) -> str:
        """构建 XMind content.json"""
        # 按模块分组
        modules: dict[str, list[TestCase]] = {}
        for case in cases:
            module = case.module or "未分类"
            if module not in modules:
                modules[module] = []
            modules[module].append(case)

        # 构建根主题
        root_topic = XMindExporter._build_topic(project_name)
        module_children = []

        for module_name, module_cases in modules.items():
            module_topic = XMindExporter._build_topic(module_name)
            case_children = []

            for case in module_cases:
                # 用例节点
                case_topic = XMindExporter._build_topic(
                    f"[{case.priority}] {case.id} {case.name}"
                )
                # 步骤子节点
                detail_children = []
                if case.preconditions:
                    detail_children.append(
                        XMindExporter._build_topic(f"前置条件: {case.preconditions}")
                    )
                if case.steps:
                    detail_children.append(
                        XMindExporter._build_topic(f"步骤: {case.steps}")
                    )
                if case.expected_result:
                    detail_children.append(
                        XMindExporter._build_topic(
                            f"预期: {case.expected_result}"
                        )
                    )
                if detail_children:
                    case_topic["children"] = {"attached": detail_children}

                case_children.append(case_topic)

            if case_children:
                module_topic["children"] = {"attached": case_children}
            module_children.append(module_topic)

        if module_children:
            root_topic["children"] = {"attached": module_children}

        content = [
            {
                "id": XMindExporter._gen_id(),
                "class": "sheet",
                "title": "测试用例",
                "rootTopic": root_topic,
            }
        ]
        return json.dumps(content, ensure_ascii=False, indent=2)

    @staticmethod
    def _build_topic(title: str) -> dict:
        """构建单个 XMind 主题节点"""
        return {
            "id": XMindExporter._gen_id(),
            "class": "topic",
            "title": title,
        }

    @staticmethod
    def _gen_id() -> str:
        """生成 XMind 主题 ID"""
        return uuid.uuid4().hex[:22]
