"""项目配置，从 .env 文件加载"""

from pathlib import Path
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    """应用配置"""

    # LLM 配置
    llm_api_key: str = ""
    llm_base_url: str = "http://127.0.0.1:11434/v1"
    llm_model: str = "local"
    llm_fallback_model: str = ""
    llm_temperature: float = 0.3
    llm_max_tokens: int = 4096
    llm_max_retries: int = 2
    llm_models_config: str = "models.yaml"  # 多模型配置文件路径
    llm_fallback_enabled: bool = True       # 是否启用自动 fallback

    # 服务配置
    host: str = "127.0.0.1"
    port: int = 8000

    # 输出配置
    output_dir: Path = Path("output")

    # 知识库配置
    knowledge_db_path: Path = Path(".aitest/knowledge.db")

    # UI 测试配置
    ui_browser: str = "chromium"        # chromium | firefox | webkit
    ui_headless: bool = True
    ui_navigation_timeout: int = 30000  # ms
    ui_max_elements: int = 100

    model_config = {
        "env_prefix": "AITEST_",
        "env_file": ".env",
        "env_file_encoding": "utf-8",
    }


# 全局单例
settings = Settings()
