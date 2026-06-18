import os
from pathlib import Path

from pydantic import BaseModel


def load_env_file(path: Path = Path(".env")) -> None:
    if not path.exists():
        return
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        os.environ.setdefault(key, value)


load_env_file()


def env_bool(name: str, default: bool) -> bool:
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def infer_provider() -> str:
    if os.getenv("AI_PROVIDER"):
        return os.getenv("AI_PROVIDER", "openai")
    if os.getenv("DEEPSEEK_API_KEY"):
        return "deepseek"
    return "openai"


class Settings(BaseModel):
    app_name: str = "Course RAG Learning Companion"
    data_dir: Path = Path(os.getenv("COURSE_RAG_DATA_DIR", "data"))
    database_path: Path = Path(os.getenv("COURSE_RAG_DB", "data/app.db"))
    upload_dir: Path = Path(os.getenv("COURSE_RAG_UPLOAD_DIR", "data/uploads"))
    ai_provider: str = infer_provider()
    ai_api_key: str | None = os.getenv("AI_API_KEY") or os.getenv("DEEPSEEK_API_KEY") or os.getenv("OPENAI_API_KEY")
    ai_base_url: str | None = (
        os.getenv("AI_BASE_URL")
        or os.getenv("DEEPSEEK_BASE_URL")
        or ("https://api.deepseek.com" if os.getenv("DEEPSEEK_API_KEY") or os.getenv("AI_PROVIDER") == "deepseek" else None)
    )
    ai_model: str = (
        os.getenv("AI_MODEL")
        or os.getenv("DEEPSEEK_MODEL")
        or os.getenv("OPENAI_MODEL")
        or ("deepseek-v4-flash" if os.getenv("DEEPSEEK_API_KEY") or os.getenv("AI_PROVIDER") == "deepseek" else "gpt-4.1-mini")
    )
    ai_ingest_rewrite: bool = env_bool("AI_INGEST_REWRITE", True)
    ai_ingest_max_chars: int = int(os.getenv("AI_INGEST_MAX_CHARS", "9000"))
    ai_token_budget: int = int(os.getenv("AI_TOKEN_BUDGET", "1000000"))
    openclaw_enabled: bool = env_bool("OPENCLAW_ENABLED", True)
    openclaw_bin: str = os.getenv("OPENCLAW_BIN", "openclaw")
    openclaw_timeout_seconds: int = int(os.getenv("OPENCLAW_TIMEOUT_SECONDS", "120"))
    openclaw_token_budget: int = int(os.getenv("OPENCLAW_TOKEN_BUDGET", os.getenv("AI_TOKEN_BUDGET", "1000000")))
    max_chunk_chars: int = 1100
    chunk_overlap_chars: int = 150
    top_k: int = 6


settings = Settings()
