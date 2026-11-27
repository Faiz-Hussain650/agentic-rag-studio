import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent
load_dotenv(PROJECT_ROOT / ".env")

# provider prefix -> env var that holds its key (None = no key needed)
PROVIDER_KEYS = {
    "openai": "OPENAI_API_KEY",
    "anthropic": "ANTHROPIC_API_KEY",
    "gemini": "GEMINI_API_KEY",
    "groq": "GROQ_API_KEY",
    "ollama": None,
    "ollama_chat": None,
}


def env(name, default=""):
    return os.getenv(name, default).strip()


def env_int(name, default):
    try:
        return int(env(name, str(default)))
    except ValueError:
        return default


def model_is_configured(model):
    provider = model.split("/", 1)[0] if "/" in model else "openai"
    key = PROVIDER_KEYS.get(provider, f"{provider.upper()}_API_KEY")
    return key is None or bool(os.getenv(key))


@dataclass(frozen=True)
class Settings:
    data_dir: Path
    docs_dir: Path
    chroma_path: Path
    memory_path: Path
    history_db: Path
    warehouse_db: Path

    default_model: str
    models: list

    top_k: int
    chunk_size: int
    chunk_overlap: int

    max_agent_steps: int
    max_sub_agent_steps: int
    short_term_turns: int
    long_term_k: int

    tavily_api_key: str
    s3_bucket: str
    s3_prefix: str
    log_level: str


def load_settings():
    data_dir = Path(env("DATA_DIR", str(PROJECT_ROOT / "data")))

    models = env("MODELS", "ollama_chat/qwen2.5:7b")  # local by default, no API key needed
    models = [m.strip() for m in models.split(",") if m.strip()]

    # use DEFAULT_MODEL if set, otherwise the first model we actually have a key for
    default_model = env("DEFAULT_MODEL")
    if not default_model:
        usable = [m for m in models if model_is_configured(m)]
        default_model = usable[0] if usable else (models[0] if models else "openai/gpt-4.1-mini")

    return Settings(
        data_dir=data_dir,
        docs_dir=Path(env("DOCS_DIR", str(data_dir / "docs"))),
        chroma_path=Path(env("CHROMA_PATH", str(data_dir / "chroma"))),
        memory_path=Path(env("MEMORY_PATH", str(data_dir / "memory"))),
        history_db=Path(env("HISTORY_DB", str(data_dir / "memory" / "history.sqlite3"))),
        warehouse_db=Path(env("WAREHOUSE_DB", str(data_dir / "warehouse.sqlite3"))),
        default_model=default_model,
        models=models,
        top_k=env_int("TOP_K", 6),
        chunk_size=env_int("CHUNK_SIZE", 900),
        chunk_overlap=env_int("CHUNK_OVERLAP", 150),
        max_agent_steps=env_int("MAX_AGENT_STEPS", 5),
        max_sub_agent_steps=env_int("MAX_SUB_AGENT_STEPS", 4),
        short_term_turns=env_int("SHORT_TERM_TURNS", 8),
        long_term_k=env_int("LONG_TERM_K", 4),
        tavily_api_key=env("TAVILY_API_KEY"),
        s3_bucket=env("S3_BUCKET"),
        s3_prefix=env("S3_PREFIX"),
        log_level=env("LOG_LEVEL", "INFO"),
    )


settings = load_settings()
