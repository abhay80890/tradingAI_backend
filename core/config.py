from typing import Optional, List
from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import Field

class Settings(BaseSettings):
    """
    Centralized application configuration using Pydantic Settings.
    Loads and validates all environment variables from .env.
    """

    # Project Info & Environment
    PROJECT_NAME: str = Field(default="FinPilot AI API", description="Application Name")
    ENVIRONMENT: str = Field(default="development", description="Current environment: development, staging, production")
    DEBUG: bool = Field(default=False, description="Debug mode")

    # CORS Settings
    CORS_ORIGINS: List[str] = Field(
        default=[
            "http://localhost:3000",
            "http://127.0.0.1:3000",
            "http://localhost:8000",
            "http://127.0.0.1:8000",
        ],
        description="Allowed CORS origin URLs"
    )

    # API Keys & Integrations (Alpha Vantage, Gemini, NVIDIA, Alpaca, Binance)
    ALPHA_VANTAGE_API_KEY: Optional[str] = Field(default=None, description="Alpha Vantage Stock Market API Key")
    ALPHA_VANTAGE_BASE_URL: str = Field(default="https://www.alphavantage.co/query", description="Alpha Vantage Base API URL")
    
    GEMINI_API_KEY: Optional[str] = Field(default=None, description="Google Gemini API Key")
    GROQ_API_KEY: Optional[str] = Field(default=None, description="Groq API Key")
    GROQ_MODEL: str = Field(default="openai/gpt-oss-20b", description="Groq LLM Model Identifier")
    NVIDIA_API_KEY: Optional[str] = Field(default=None, description="NVIDIA AI Endpoints API Key")
    NVIDIA_MODEL: str = Field(default="nvidia/llama-3.3-nemotron-super-49b-v1.5", description="NVIDIA LLM Model Identifier")
    HUGGINGFACE_API_KEY: Optional[str] = Field(default=None, description="Hugging Face User Access Token / API Key")
    HF_TOKEN: Optional[str] = Field(default=None, description="Hugging Face Token alias")

    # Broker & Exchange API Keys (Alpaca / Binance / Paper Trading)
    ALPACA_API_KEY: Optional[str] = Field(default=None, description="Alpaca Trading API Key")
    ALPACA_SECRET_KEY: Optional[str] = Field(default=None, description="Alpaca Trading Secret Key")
    ALPACA_BASE_URL: str = Field(default="https://paper-api.alpaca.markets", description="Alpaca API Base Endpoint")

    BINANCE_API_KEY: Optional[str] = Field(default=None, description="Binance API Key")
    BINANCE_SECRET_KEY: Optional[str] = Field(default=None, description="Binance Secret Key")
    BINANCE_BASE_URL: str = Field(default="https://testnet.binance.vision", description="Binance API Base Endpoint")

    # Database & Cache URLs
    DATABASE_URL: str = Field(
        default="postgresql://postgres:postgres@127.0.0.1:5432/finpilot",
        description="PostgreSQL Sync Connection URI"
    )
    
    @property
    def ASYNC_DATABASE_URL(self) -> str:
        """Derive an asyncpg-compatible URI from the sync DATABASE_URL."""
        url = self.DATABASE_URL
        if url.startswith("postgresql://"):
            return url.replace("postgresql://", "postgresql+asyncpg://", 1)
        if url.startswith("postgres://"):
            return url.replace("postgres://", "postgresql+asyncpg://", 1)
        return url

    # High-Concurrency Connection Pooling Settings
    DB_POOL_SIZE: int = Field(default=20, description="Baseline number of connections kept open in the pool")
    DB_MAX_OVERFLOW: int = Field(default=40, description="Max burst connections allowed during spike trading load")
    DB_POOL_TIMEOUT: int = Field(default=30, description="Seconds to wait before timing out when pool is exhausted")
    DB_POOL_RECYCLE: int = Field(default=1800, description="Recycle connections every 30 minutes to prevent stale timeouts")

    REDIS_URL: str = Field(
        default="redis://localhost:6379/0",
        description="Redis Cache URI"
    )

    # Vector Database (Qdrant)
    QDRANT_HOST: str = Field(default="localhost", description="Qdrant Vector DB Host")
    QDRANT_PORT: int = Field(default=6333, description="Qdrant Vector DB Port")

    # Security & JWT Authentication
    JWT_SECRET_KEY: str = Field(
        default="dev_super_secret_key_12345",
        description="JWT Signing Secret Key"
    )
    JWT_ALGORITHM: str = Field(default="HS256", description="JWT Algorithm")
    ACCESS_TOKEN_EXPIRE_MINUTES: int = Field(default=30, description="Access Token Expiry (minutes)")

    # Pydantic Settings Configuration
    model_config = SettingsConfigDict(
        env_file=("../.env", ".env"),
        env_file_encoding="utf-8",
        extra="ignore"
    )

# Singleton configuration instance
settings = Settings()
