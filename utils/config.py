"""Centralized configuration loaded from config.yaml."""

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

import yaml


_CONFIG_FILENAME = "config.yaml"
_EXAMPLE_FILENAME = "config.example.yaml"
_REPO_ROOT = Path(__file__).resolve().parents[1]


@dataclass
class ProviderConfig:
    base_url: str = "https://api.openai.com/v1"
    api_key: str = ""
    serper_api_key: str = ""
    jina_api_key: str = ""


@dataclass
class ServerConfig:
    host: str = "0.0.0.0"
    port: int = 6400
    log_level: str = "info"
    reload: bool = False


@dataclass
class FrontendConfig:
    port: int = 5173
    api_base_url: str = "http://localhost:6400"


@dataclass
class PathsConfig:
    yaml_dir: str = "yaml_instance"
    warehouse_dir: str = "WareHouse"
    workspace: Optional[str] = None
    log_dir: str = "logs"
    vuegraphs_db: str = "data/vuegraphs.db"
    temp_code_dir: str = "temp"
    functions_dir: str = "functions/function_calling"
    edge_functions_dir: str = "functions/edge"
    edge_processor_dir: str = "functions/edge_processor"


@dataclass
class CorsConfig:
    allow_origins: List[str] = field(default_factory=lambda: [
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    ])


@dataclass
class LoggingConfig:
    server_log_file: str = "logs/server.log"
    workflow_log_file: str = "logs/workflow.log"


@dataclass
class TimeoutsConfig:
    lib_install: float = 120
    python_executor: float = 60
    mcp_startup: float = 10.0
    mcp_http: float = 10.0


@dataclass
class AttachmentsConfig:
    auto_clean: bool = False


@dataclass
class ModelEntry:
    model_id: str = ""
    provider: str = "openai"
    label: str = ""
    flex: bool = True
    context_window: int = 64000


@dataclass
class AppConfig:
    provider: ProviderConfig = field(default_factory=ProviderConfig)
    server: ServerConfig = field(default_factory=ServerConfig)
    frontend: FrontendConfig = field(default_factory=FrontendConfig)
    paths: PathsConfig = field(default_factory=PathsConfig)
    cors: CorsConfig = field(default_factory=CorsConfig)
    logging: LoggingConfig = field(default_factory=LoggingConfig)
    timeouts: TimeoutsConfig = field(default_factory=TimeoutsConfig)
    attachments: AttachmentsConfig = field(default_factory=AttachmentsConfig)
    models: Dict[str, ModelEntry] = field(default_factory=dict)

    def env_var_map(self) -> Dict[str, str]:
        """Build a lookup dict for YAML ``${VAR}`` placeholder resolution.

        Merges provider credentials with the real environment so that
        workflow YAMLs can reference ``${BASE_URL}`` / ``${API_KEY}`` etc.
        """
        merged: Dict[str, str] = dict(os.environ)
        merged["BASE_URL"] = self.provider.base_url
        merged["API_KEY"] = self.provider.api_key
        if self.provider.serper_api_key:
            merged["SERPER_DEV_API_KEY"] = self.provider.serper_api_key
        if self.provider.jina_api_key:
            merged["JINA_API_KEY"] = self.provider.jina_api_key
        return merged


def _apply_section(target, raw: Dict[str, Any]) -> None:
    """Overwrite dataclass fields from a raw dict, ignoring unknown keys."""
    for key, value in raw.items():
        if hasattr(target, key):
            setattr(target, key, value)


def load_config(config_path: Path | None = None) -> AppConfig:
    """Load configuration from a YAML file.

    Falls back to ``config.example.yaml`` if ``config.yaml`` is absent.
    """
    if config_path is None:
        config_path = _REPO_ROOT / _CONFIG_FILENAME
        if not config_path.exists():
            config_path = _REPO_ROOT / _EXAMPLE_FILENAME

    cfg = AppConfig()

    if config_path.exists():
        with config_path.open("r", encoding="utf-8") as fh:
            raw = yaml.safe_load(fh) or {}

        section_map = {
            "provider": cfg.provider,
            "server": cfg.server,
            "frontend": cfg.frontend,
            "paths": cfg.paths,
            "cors": cfg.cors,
            "logging": cfg.logging,
            "timeouts": cfg.timeouts,
            "attachments": cfg.attachments,
        }

        for section_name, target in section_map.items():
            section_data = raw.get(section_name)
            if isinstance(section_data, dict):
                _apply_section(target, section_data)

        models_data = raw.get("models")
        if isinstance(models_data, dict):
            for key, entry in models_data.items():
                if isinstance(entry, dict):
                    cfg.models[key] = ModelEntry(
                        model_id=entry.get("model_id", ""),
                        provider=entry.get("provider", "openai"),
                        label=entry.get("label", key),
                        flex=bool(entry.get("flex", True)),
                        context_window=int(entry.get("context_window", 64000)),
                    )

    # Inject provider credentials into os.environ so that function tools
    # (web.py, etc.) which call os.getenv() directly can find them.
    os.environ.setdefault("BASE_URL", cfg.provider.base_url)
    if cfg.provider.api_key:
        os.environ.setdefault("API_KEY", cfg.provider.api_key)
    if cfg.provider.serper_api_key:
        os.environ.setdefault("SERPER_DEV_API_KEY", cfg.provider.serper_api_key)
    if cfg.provider.jina_api_key:
        os.environ.setdefault("JINA_API_KEY", cfg.provider.jina_api_key)

    return cfg


# -- Singleton ---------------------------------------------------------------

_config: AppConfig | None = None


def get_config() -> AppConfig:
    """Return the global ``AppConfig`` singleton, loading it on first access."""
    global _config
    if _config is None:
        _config = load_config()
    return _config


def reset_config() -> None:
    """Force reload on next ``get_config()`` call (useful in tests)."""
    global _config
    _config = None
