"""Runtime configuration, read once from the environment.

Every value that changes between a laptop and the deployed host lives here, so
the rest of the code never reads os.environ directly.
"""
from __future__ import annotations

import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"


def _int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, ""))
    except ValueError:
        return default


def _float(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, ""))
    except ValueError:
        return default


def _bool(name: str, default: bool) -> bool:
    value = os.getenv(name)
    if value is None or not value.strip():
        return default
    return value.strip().lower() in ("1", "true", "yes", "on")


class Settings:
    def __init__(self) -> None:
        self.database_url: str = os.getenv("DATABASE_URL", f"sqlite:///{BASE_DIR / 'twiggy.db'}")
        self.secret_key: str = os.getenv("SECRET_KEY", "dev-secret-change-me")
        self.public_base_url: str = os.getenv("PUBLIC_BASE_URL", "http://localhost:8000").rstrip("/")

        # Token lifetime for the browser app and for MCP bearer tokens.
        self.token_ttl_days: int = _int("TOKEN_TTL_DAYS", 30)

        # Money is whole rupees throughout: the dataset prices are integers.
        self.delivery_fee: int = _int("DELIVERY_FEE", 29)
        self.free_delivery_above: int = _int("FREE_DELIVERY_ABOVE", 499)

        # Above this order value the agent has to confirm a second time.
        self.second_confirmation_threshold: int = _int("SECOND_CONFIRMATION_THRESHOLD", 2000)
        self.confirmation_ttl_minutes: int = _int("CONFIRMATION_TTL_MINUTES", 10)

        # ETA model: prep time plus travel time from distance.
        self.travel_minutes_per_km: float = _float("TRAVEL_MINUTES_PER_KM", 3.0)

        # The dataset's kitchens have hours (10:00-23:00, a few 18:00-02:00). The data's own
        # is_open flag is always honoured. The hours window is only enforced when this is on,
        # because a demo or an automated eval can land at any hour and should still be able to
        # order; with it off, is_open still reports the truth for every restaurant.
        self.open_hours_enforced: bool = _bool("OPEN_HOURS_ENFORCED", False)

        # Any OpenAI-compatible chat-completions endpoint.
        self.llm_base_url: str = os.getenv("LLM_BASE_URL", "https://generativelanguage.googleapis.com/v1beta/openai")
        self.llm_model: str = os.getenv("LLM_MODEL", "gemini-2.0-flash")
        self.llm_api_key: str = os.getenv("LLM_API_KEY", "")
        self.llm_input_cost_per_m: float = _float("LLM_INPUT_COST_PER_M", 0.10)
        self.llm_output_cost_per_m: float = _float("LLM_OUTPUT_COST_PER_M", 0.40)
        self.agent_max_steps: int = _int("AGENT_MAX_STEPS", 8)

    @property
    def llm_ready(self) -> bool:
        return bool(self.llm_api_key)


settings = Settings()
