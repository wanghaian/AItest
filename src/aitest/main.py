"""FastAPI 应用入口"""

from fastapi import FastAPI

from aitest.api.routes import router

app = FastAPI(
    title="AITest",
    description="AI 全链路智能测试平台 - API 文档 → pytest 测试代码生成器",
    version="0.1.0",
)

app.include_router(router, prefix="/api")


@app.get("/health")
async def health():
    return {"status": "ok"}
