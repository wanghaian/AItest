"""PRD 文本预处理器

从 Markdown/文本/HTML 格式的 PRD 中读取原始文本，
预处理后供 LLM 分析。结构化理解由 LLM 完成，解析器只负责清洗。
"""

import re
from pathlib import Path


# HTML 标签去除正则
_HTML_TAG_RE = re.compile(r"<[^>]+>")

# Markdown 标题正则
_HEADING_RE = re.compile(r"^(#{1,6})\s+(.+)$", re.MULTILINE)


class PRDParser:
    """PRD 文本预处理器"""

    MAX_LENGTH = 15000  # 最大字符数，防止超出 LLM context

    SUPPORTED_EXTENSIONS = {".md", ".markdown", ".txt", ".text", ".html", ".htm"}

    def parse(self, file_path: Path) -> str:
        """读取并预处理 PRD 文件

        Args:
            file_path: PRD 文件路径

        Returns:
            清洗后的文本内容

        Raises:
            FileNotFoundError: 文件不存在
            ValueError: 不支持的文件格式或空文件
        """
        if not file_path.exists():
            raise FileNotFoundError(f"PRD 文件不存在: {file_path}")

        suffix = file_path.suffix.lower()
        if suffix not in self.SUPPORTED_EXTENSIONS:
            raise ValueError(
                f"不支持的文件格式: {suffix}，"
                f"支持: {', '.join(sorted(self.SUPPORTED_EXTENSIONS))}"
            )

        content = file_path.read_text(encoding="utf-8")

        if not content.strip():
            raise ValueError(f"PRD 文件为空: {file_path}")

        # HTML 去标签
        if suffix in (".html", ".htm"):
            content = self._strip_html(content)

        # 清理多余空行
        content = self._normalize_whitespace(content)

        # 截断
        if len(content) > self.MAX_LENGTH:
            content = content[: self.MAX_LENGTH] + "\n\n[... 内容已截断 ...]"

        return content

    def extract_sections(self, text: str) -> dict[str, str]:
        """按 Markdown 标题分段

        Args:
            text: Markdown 文本

        Returns:
            {标题: 内容} 字典，按出现顺序排列
        """
        sections: dict[str, str] = {}
        current_title = ""
        current_lines: list[str] = []

        for line in text.split("\n"):
            match = _HEADING_RE.match(line)
            if match:
                # 保存前一段
                if current_title or current_lines:
                    key = current_title or "_preamble"
                    sections[key] = "\n".join(current_lines).strip()
                current_title = match.group(2).strip()
                current_lines = []
            else:
                current_lines.append(line)

        # 保存最后一段
        if current_title or current_lines:
            key = current_title or "_preamble"
            sections[key] = "\n".join(current_lines).strip()

        return sections

    @staticmethod
    def _strip_html(text: str) -> str:
        """去除 HTML 标签"""
        return _HTML_TAG_RE.sub("", text)

    @staticmethod
    def _normalize_whitespace(text: str) -> str:
        """将连续 3+ 空行压缩为 2 个空行"""
        return re.sub(r"\n{3,}", "\n\n", text)
