"""Excel 导出器 - 将测试用例导出为 Excel 格式

支持表头样式、优先级颜色标记、自适应列宽。
openpyxl 为可选依赖，未安装时抛出 ImportError。
"""

import logging
from pathlib import Path

from aitest.exporters.test_case_designer import TestCase

logger = logging.getLogger(__name__)

# 优先级 → 单元格背景色
_PRIORITY_COLORS = {
    "P0": "FF4444",  # 红色
    "P1": "FF8C00",  # 橙色
    "P2": "4CAF50",  # 绿色
}


class ExcelExporter:
    """将测试用例列表导出为 Excel 文件"""

    HEADERS = [
        "用例编号",
        "所属模块",
        "用例名称",
        "前置条件",
        "测试步骤",
        "预期结果",
        "优先级",
        "测试类型",
    ]

    @staticmethod
    def export(cases: list[TestCase], output_path: Path) -> Path:
        """导出 Excel 文件

        Args:
            cases: 测试用例列表
            output_path: 输出文件路径（.xlsx）

        Returns:
            实际写入的文件路径

        Raises:
            ImportError: 未安装 openpyxl
        """
        try:
            import openpyxl
            from openpyxl.styles import Alignment, Font, PatternFill
        except ImportError:
            raise ImportError(
                "导出 Excel 需要安装 openpyxl: pip install openpyxl"
            )

        output_path = Path(output_path)
        output_path.parent.mkdir(parents=True, exist_ok=True)

        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "测试用例"

        # 表头样式
        header_fill = PatternFill(
            start_color="4472C4", end_color="4472C4", fill_type="solid"
        )
        header_font = Font(bold=True, color="FFFFFF", size=11)
        header_align = Alignment(horizontal="center", vertical="center")

        # 写入表头
        ws.append(ExcelExporter.HEADERS)
        for cell in ws[1]:
            cell.fill = header_fill
            cell.font = header_font
            cell.alignment = header_align

        # 写入数据
        wrap_align = Alignment(wrap_text=True, vertical="top")
        for case in cases:
            row = [
                case.id,
                case.module,
                case.name,
                case.preconditions,
                case.steps,
                case.expected_result,
                case.priority,
                case.test_type,
            ]
            ws.append(row)
            for c in ws[ws.max_row]:
                if c.data_type=="f":
                    c.data_type="s"
            row_num = ws.max_row
            # 优先级颜色
            priority_cell = ws.cell(row=row_num, column=7)
            color = _PRIORITY_COLORS.get(case.priority)
            if color:
                priority_cell.fill = PatternFill(
                    start_color=color, end_color=color, fill_type="solid"
                )
                priority_cell.font = Font(bold=True, color="FFFFFF")
            # 自动换行
            for col in range(1, len(ExcelExporter.HEADERS) + 1):
                ws.cell(row=row_num, column=col).alignment = wrap_align

        # 自适应列宽（简单估算）
        col_widths = [10, 12, 30, 20, 40, 40, 8, 12]
        for i, width in enumerate(col_widths, 1):
            ws.column_dimensions[chr(64 + i)].width = width

        wb.save(str(output_path))
        logger.info("Excel 文件已导出: %s (%d 用例)", output_path, len(cases))
        return output_path
