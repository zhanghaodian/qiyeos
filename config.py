"""
QiyeOS Configuration — loads from .env file or environment variables.
"""

import os
from pathlib import Path

from dotenv import load_dotenv

# Load .env from project root
_env_path = Path(__file__).parent / ".env"
load_dotenv(_env_path)


class Config:
    # LLM
    LLM_API_KEY: str = os.getenv("LLM_API_KEY", "")
    LLM_BASE_URL: str = os.getenv("LLM_BASE_URL", "https://api.deepseek.com/v1")
    LLM_MODEL: str = os.getenv("LLM_MODEL", "deepseek-chat")

    # Embedding
    EMBEDDING_MODEL: str = os.getenv("EMBEDDING_MODEL", "text-embedding-v3")

    # Skills
    SKILLS_EXTRA_DIRS: list[str] = [
        p.strip() for p in os.getenv("SKILLS_EXTRA_DIRS", "").split(os.pathsep)
        if p.strip()
    ]

    # Database
    DB_PATH: str = os.getenv("DB_PATH", str(Path(__file__).parent / "qiyeos.db"))

    # Milvus
    MILVUS_HOST: str = os.getenv("MILVUS_HOST", "127.0.0.1")
    MILVUS_PORT: str = os.getenv("MILVUS_PORT", "19530")
    MILVUS_COLLECTION: str = os.getenv("MILVUS_COLLECTION", "embeddings_collection")
    EMBEDDING_DIM: int = int(os.getenv("EMBEDDING_DIM", "1024"))

    # Reranking (optional)
    RERANK_MODEL: str = os.getenv("RERANK_MODEL", "")
    RERANK_BINDING_HOST: str = os.getenv("RERANK_BINDING_HOST", "")
    RERANK_API_KEY: str = os.getenv("RERANK_API_KEY", "")

    # RAG tuning
    AUTO_MERGE_ENABLED: bool = os.getenv("AUTO_MERGE_ENABLED", "true").lower() != "false"
    AUTO_MERGE_THRESHOLD: int = int(os.getenv("AUTO_MERGE_THRESHOLD", "2"))
    LEAF_RETRIEVE_LEVEL: int = int(os.getenv("LEAF_RETRIEVE_LEVEL", "3"))
    GRADE_MODEL: str = os.getenv("GRADE_MODEL", "")

    # Rate limits
    RATE_LIMIT_PER_MINUTE: int = int(os.getenv("RATE_LIMIT_PER_MINUTE", "60"))

    @classmethod
    def validate(cls) -> list[str]:
        errors = []
        if not cls.LLM_API_KEY:
            errors.append("LLM_API_KEY is not set. Copy .env.example to .env and fill in your API key.")
        return errors
