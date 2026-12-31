"""PulseFlow backend configuration - all from environment / backend/.env."""
import json
import os
import shlex
import tomllib
from dataclasses import dataclass
from pathlib import Path

import tomli_w
from dotenv import load_dotenv

BACKEND_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BACKEND_DIR / ".env")

DATA_DIR = Path(os.getenv("PULSEFLOW_DATA_DIR", BACKEND_DIR / "data"))
DATA_DIR.mkdir(parents=True, exist_ok=True)

DEFAULT_PSRMCP_COMMAND = "uv --directory /home/zhangyazhou/Desktop/mygit/psrmcp run psrmcp"

# Tools like accelsearch / workflow_run can legitimately run for minutes.
TOOL_READ_TIMEOUT_S = float(os.getenv("TOOL_READ_TIMEOUT_S", "7200"))

# psrmcp config layering: system ~/.psrmcp.toml (pointed to by PSRMCP_CONFIG) is the base,
# backend/psrmcp.pulseflow.toml overlay goes on top, generating data/psrmcp-effective.toml
# for pulseflow-spawned children — inherits the system config without interfering with it.
OVERLAY_CONFIG_PATH = BACKEND_DIR / "psrmcp.pulseflow.toml"
EFFECTIVE_CONFIG_PATH = DATA_DIR / "psrmcp-effective.toml"


def _deep_merge(base: dict, overlay: dict) -> dict:
    out = dict(base)
    for k, v in overlay.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = v
    return out


def _load_toml(path: Path) -> dict:
    try:
        return tomllib.loads(path.expanduser().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _build_effective_config() -> dict:
    base_path = os.getenv("PSRMCP_CONFIG", str(Path.home() / ".psrmcp.toml"))
    return _deep_merge(_load_toml(Path(base_path)), _load_toml(OVERLAY_CONFIG_PATH))


def load_extra_roots() -> list[str]:
    """Extra data roots added from the UI (absolute paths), stored in data/extra_roots.json."""
    try:
        roots = json.loads(EXTRA_ROOTS_PATH.read_text(encoding="utf-8"))
        return [str(r) for r in roots] if isinstance(roots, list) else []
    except (OSError, ValueError):
        return []


def save_extra_roots(roots: list[str]) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    EXTRA_ROOTS_PATH.write_text(json.dumps(roots, ensure_ascii=False, indent=2), encoding="utf-8")


def generate_effective_config() -> dict:
    """System config + overlay + UI extra data roots -> data/psrmcp-effective.toml.

    read_roots semantics: the overlay/base list is the skeleton; the workspace and extra roots
    are always ensured present (deduplicated, order preserved). Restart child processes for changes to apply.
    """
    merged = _deep_merge(_load_toml(Path(os.getenv("PSRMCP_CONFIG", str(Path.home() / ".psrmcp.toml")))),
                         _load_toml(OVERLAY_CONFIG_PATH))
    ws_raw = merged.get("server", {}).get("workspace") or str(BACKEND_DIR / "data" / "workspace")
    ws = str(Path(ws_raw).expanduser().resolve())
    data = merged.setdefault("data", {})
    roots = [str(r) for r in data.get("read_roots", [])]
    for r in [ws, *load_extra_roots()]:
        rp = str(Path(r).expanduser().resolve())
        if rp not in roots:
            roots.append(rp)
    data["read_roots"] = roots
    global EFFECTIVE_CONFIG
    EFFECTIVE_CONFIG = merged
    try:
        EFFECTIVE_CONFIG_PATH.write_text(tomli_w.dumps(merged), encoding="utf-8")
    except OSError:
        pass
    return merged


EXTRA_ROOTS_PATH = DATA_DIR / "extra_roots.json"
EFFECTIVE_CONFIG = generate_effective_config()


def detect_workspace() -> Path:
    """psrmcp only reads/writes inside the directory locked by its config, so the app has exactly one workspace.

    Taken from the merged config's [server].workspace (inherited, overridable via the overlay);
    the PULSEFLOW_WORKSPACE env var overrides everything (testing / multi-instance).
    """
    env = os.getenv("PULSEFLOW_WORKSPACE")
    if env:
        return Path(env).expanduser().resolve()
    ws = EFFECTIVE_CONFIG.get("server", {}).get("workspace")
    if ws:
        return Path(ws).expanduser().resolve()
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
settings.workspace.mkdir(parents=True, exist_ok=True)
