"""生成请求/结果模型"""

from pathlib import Path

from pydantic import BaseModel, Field


class GenerationRequest(BaseModel):
    """测试生成请求"""
    input_file: Path                    # 输入的 API 文档路径
    output_dir: Path = Path("output")   # 输出目录
    base_url: str = ""                  # 目标 API 的 base URL
    model: str = ""                     # 指定 LLM 模型（空则用默认）


class GeneratedFile(BaseModel):
    """单个生成的文件"""
    filename: str
    content: str
    endpoint_path: str = ""
    test_count: int = 0
    syntax_valid: bool = False


class FileQualityScore(BaseModel):
    """单个文件的质量评分"""
    filename: str
    test_count: int = 0
    syntax_valid: bool = False
    has_imports: bool = False
    has_assertions: bool = False
    has_http_method: bool = False
    has_response_check: bool = False
    score: int = 0
    usable: bool = False


class GenerationResult(BaseModel):
    """生成结果"""
    success: bool = True
    files: list[GeneratedFile] = Field(default_factory=list)
    conftest_content: str = ""
    total_tests: int = 0
    valid_tests: int = 0
    errors: list[str] = Field(default_factory=list)
    # 质量报告数据（Stage 2 使用）
    quality_scores: list[FileQualityScore] = Field(default_factory=list)
    gate_pass: bool = False
    usable_rate: float = 0.0

    @property
    def validity_rate(self) -> float:
        if self.total_tests == 0:
            return 0.0
        return self.valid_tests / self.total_tests


class RepairResult(BaseModel):
    """单个文件的修复结果"""
    filename: str
    original_failures: int = 0     # 修复前失败数
    remaining_failures: int = 0    # 修复后失败数
    fixed_count: int = 0           # 本轮修复成功数


class RepairReport(BaseModel):
    """修复报告"""
    rounds_completed: int = 0
    initial_passed: int = 0
    initial_failed: int = 0
    final_passed: int = 0
    final_failed: int = 0
    final_total: int = 0
    file_results: list[RepairResult] = Field(default_factory=list)

    @property
    def pass_rate(self) -> float:
        if self.final_total == 0:
            return 0.0
        return self.final_passed / self.final_total

    @property
    def total_fixed(self) -> int:
        return self.initial_failed - self.final_failed
