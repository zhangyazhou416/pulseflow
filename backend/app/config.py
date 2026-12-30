"""PulseFlow backend configuration - all from environment / backend/.env."""
import os
import shlex
import tomllib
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


def detect_workspace() -> Path:
    """psrmcp 只在唯一配置文件锁定的目录里读写，所以整个应用只有这一个工作区。

    配置文件只认一个：PSRMCP_CONFIG 环境变量指定的（约定 ~/.psrmcp.toml）。
    psrmcp 0.3.0 不会自动读 ~/.psrmcp.toml，靠这里显式传 PSRMCP_CONFIG 给子进程。
    PULSEFLOW_WORKSPACE 可整体覆盖，测试/多实例时用。
    """
    env = os.getenv("PULSEFLOW_WORKSPACE")
    if env:
        return Path(env).expanduser().resolve()
    cfg = os.getenv("PSRMCP_CONFIG", str(Path.home() / ".psrmcp.toml"))
    try:
        ws = tomllib.loads(Path(cfg).expanduser().read_text(encoding="utf-8")).get(
            "server", {}
        ).get("workspace")
        if ws:
            return Path(ws).expanduser().resolve()
    except (OSError, ValueError):
        pass
    return (BACKEND_DIR / "data" / "workspace").resolve()


@dataclass(frozen=True)
class Settings:
    psrmcp_command: list[str]
    llm_base_url: str
    llm_api_key: str
    llm_model: str
    max_tool_iterations: int
    workspace: Path


def load_settings() -> Settings:
    raw = os.getenv("PSRMCP_COMMAND", DEFAULT_PSRMCP_COMMAND)
    return Settings(
        psrmcp_command=shlex.split(os.path.expanduser(raw)),
        llm_base_url=os.getenv("LLM_BASE_URL", "https://api.deepseek.com/v1"),
        llm_api_key=os.getenv("LLM_API_KEY", ""),
        llm_model=os.getenv("LLM_MODEL", "deepseek-chat"),
        max_tool_iterations=int(os.getenv("MAX_TOOL_ITERATIONS", "25")),
        workspace=detect_workspace(),
    )


settings = load_settings()
