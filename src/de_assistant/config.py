from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_name: str = "Dylxn Assistant"
    app_version: str = "0.1.0"

    retrieval_limit: int = 5

    llm_provider: str = "mock"
    ollama_base_url: str = "http://localhost:11434"
    ollama_model: str = "qwen3:4b"
    ollama_timeout: float = 600.0
    ollama_num_predict: int = 256
    context_max_chars: int = 12000
    # Citation accounting by default; narrow literal extraction is experimental.
    grounding_mode: Literal["citation", "strict"] = "citation"

    # OpenAI-compatible provider (LLM_PROVIDER=openai): Gemini, Groq, OpenRouter...
    openai_base_url: str = "https://generativelanguage.googleapis.com/v1beta/openai"
    openai_api_key: str = ""
    openai_model: str = "gemini-flash-latest"

    # local: E5 + Qdrant + SQLite on this machine.
    # hybrid: this API, but embeddings, vectors and keywords come from Cloudflare
    #   (pair with LLM_PROVIDER=cloudflare to use Workers AI for answers too).
    # cloudflare: the Worker in cloudflare/ serves the app; this process only loads the index.
    app_mode: Literal["local", "hybrid", "cloudflare"] = "local"
    cloudflare_account_id: str = ""
    cloudflare_api_token: str = ""
    cloudflare_d1_database_id: str = ""
    cloudflare_vectorize_index: str = "dylxn-knowledge"
    cloudflare_embedding_model: str = "@cf/baai/bge-m3"
    cloudflare_llm_model: str = "@cf/google/gemma-4-26b-a4b-it"

    # When set, /ask requires "Authorization: Bearer <token>"; /health stays open.
    app_token: str = ""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )


settings = Settings()
