"""FastAPI 路由 - 测试生成 API"""

import tempfile
from pathlib import Path

from fastapi import HTTPException, APIRouter, File, Form, UploadFile
from pydantic import BaseModel

from aitest.config import settings
from aitest.generator.orchestrator import Orchestrator
from aitest.models.generation import GenerationRequest

router = APIRouter(tags=["generate"])


class GenerateResponse(BaseModel):
    """生成响应"""
    success: bool
    total_tests: int = 0
    valid_tests: int = 0
    validity_rate: float = 0.0
    files: list[dict] = []
    errors: list[str] = []


@router.post("/generate", response_model=GenerateResponse)
async def generate_tests(
    file: UploadFile = File(..., description="API 文档文件（OpenAPI YAML/JSON）"),
    base_url: str = Form("", description="目标 API 的 Base URL"),
    model: str = Form("", description="指定 LLM 模型"),
    output_dir: str = Form("output", description="输出目录"),
) -> GenerateResponse:
    """上传 API 文档，生成 pytest 测试代码"""
    if not output_dir.isidentifier() or len(output_dir)>64:
        raise HTTPException(400, "Use a simple output folder name")
    target=Path("output") / output_dir
    if target.resolve().parent != Path("output").absolute():
        raise HTTPException(400, "Invalid output folder")
    # 保存上传文件到临时目录
    suffix = Path(file.filename or "api.yaml").suffix
    with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tmp:
        content = await file.read()
        tmp.write(content)
        tmp_path = Path(tmp.name)

    try:
        request = GenerationRequest(
            input_file=tmp_path,
            output_dir=target,
            base_url=base_url,
            model=model,
        )
        result = await Orchestrator(model=model).run(request)

        return GenerateResponse(
            success=result.success,
            total_tests=result.total_tests,
            valid_tests=result.valid_tests,
            validity_rate=result.validity_rate,
            files=[
                {
                    "filename": f.filename,
                    "test_count": f.test_count,
                    "syntax_valid": f.syntax_valid,
                }
                for f in result.files
            ],
            errors=result.errors,
        )
    finally:
        # 清理临时文件
        tmp_path.unlink(missing_ok=True)
