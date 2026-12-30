"""PulseFlow backend configuration - all from environment / backend/.env."""
import os
import shlex
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

BACKEND_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BACKEND_DIR / ".env")

DATA_DIR = Path(os.getenv("PULSEFLOW_DATA_DIR", BACKEND_DIR / "data"))
DATA_DIR.mkdir(parents=True, exist_ok=True)

DEFAULT_PSRMCP_COMMAND = "uv --directory /home/zhangyazhou/Desktop/mygit/psrmcp run psrmcp"

# Tools like accelsearch / workflow_run can legitimately run for minutes.
TOOL_READ_TIMEOUT_S = float(os.getenv("TOOL_READ_TIMEOUT_S", "7200"))


@dataclass(frozen=True)
class Settings:
    psrmcp_command: list[str]
    llm_base_url: str
    llm_api_key: str
    llm_model: str
    max_tool_iterations: int


def load_settings() -> Settings:
    raw = os.getenv("PSRMCP_COMMAND", DEFAULT_PSRMCP_COMMAND)
    return Settings(
        psrmcp_command=shlex.split(os.path.expanduser(raw)),
        llm_base_url=os.getenv("LLM_BASE_URL", "https://api.deepseek.com/v1"),
        llm_api_key=os.getenv("LLM_API_KEY", ""),
        llm_model=os.getenv("LLM_MODEL", "deepseek-chat"),
        max_tool_iterations=int(os.getenv("MAX_TOOL_ITERATIONS", "25")),
    )


settings = load_settings()
