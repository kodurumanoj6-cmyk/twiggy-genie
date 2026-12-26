"""Application configuration loaded from environment variables."""
from __future__ import annotations

import os
from pathlib import Path
from dotenv import load_dotenv

ROOT_DIR = Path(__file__).resolve().parent.parent
load_dotenv(ROOT_DIR / ".env")

APP_NAME = "Twiggy Genie"
APP_VERSION = "1.0.0"

# Database: SQLite zero-config locally, PostgreSQL in production via DATABASE_URL
DEFAULT_DB_PATH = ROOT_DIR / "twiggy_genie.db"
DATABASE_URL = os.getenv("DATABASE_URL", f"sqlite:///{DEFAULT_DB_PATH.as_posix()}")
# Normalize Heroku/Render postgres:// URLs to SQLAlchemy postgresql://
if DATABASE_URL.startswith("postgres://"):
    DATABASE_URL = DATABASE_URL.replace("postgres://", "postgresql://", 1)

# Dataset location
DATASET_DIR = Path(os.getenv("DATASET_DIR", str(ROOT_DIR / "data" / "twiggy_genie_v1")))

# Confirmation & security settings
CONFIRMATION_TTL_SECONDS = int(os.getenv("CONFIRMATION_TTL_SECONDS", "600"))  # 10 min
AUTH_TOKEN_TTL_DAYS = int(os.getenv("AUTH_TOKEN_TTL_DAYS", "30"))
HIGH_VALUE_THRESHOLD_INR = float(os.getenv("HIGH_VALUE_THRESHOLD_INR", "2000"))

# Transparent fee structure (in INR)
DELIVERY_BASE_FEE = float(os.getenv("DELIVERY_BASE_FEE", "25"))
DELIVERY_PER_KM_FEE = float(os.getenv("DELIVERY_PER_KM_FEE", "6"))
PLATFORM_FEE = float(os.getenv("PLATFORM_FEE", "5"))
TAX_RATE = float(os.getenv("TAX_RATE", "0.05"))  # 5% GST on food subtotal

# Order status lifecycle
ORDER_STATUSES = ["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"]
CANCELLABLE_STATUSES = {"PLACED", "ACCEPTED"}

# Order simulator step interval (seconds) when auto-advancing
ORDER_SIM_STEP_SECONDS = float(os.getenv("ORDER_SIM_STEP_SECONDS", "12"))

# LLM configuration (optional — falls back to deterministic NLU agent if unset)
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "").strip()
GROQ_API_KEY = os.getenv("GROQ_API_KEY", "").strip()
LLM_API_KEY = os.getenv("LLM_API_KEY", "").strip()
LLM_BASE_URL = os.getenv("LLM_BASE_URL", "").strip()
LLM_MODEL = os.getenv("LLM_MODEL", "").strip()

# CORS origins
CORS_ORIGINS = [
    origin.strip()
    for origin in os.getenv("CORS_ORIGINS", "*").split(",")
    if origin.strip()
]

# City center coordinates used when a user supplies city without explicit lat/lng
CITY_CENTERS: dict[str, tuple[float, float]] = {
    "bengaluru": (12.9716, 77.5946),
    "bangalore": (12.9716, 77.5946),
    "mumbai": (19.0760, 72.8777),
    "delhi": (28.6139, 77.2090),
    "new delhi": (28.6139, 77.2090),
    "hyderabad": (17.3850, 78.4867),
    "chennai": (13.0827, 80.2707),
    "pune": (18.5204, 73.8567),
}

DEFAULT_CITY = "Bengaluru"

# Estimated model pricing (USD per 1M tokens) for honest cost tracking
MODEL_PRICING_PER_1M: dict[str, tuple[float, float]] = {
    "gemini-2.0-flash": (0.10, 0.40),
    "gemini-2.5-flash": (0.15, 0.60),
    "gpt-4o-mini": (0.15, 0.60),
    "llama-3.3-70b-versatile": (0.59, 0.79),
    "deterministic-nlu": (0.0, 0.0),
}
