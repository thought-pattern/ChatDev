"""Shared server configuration constants."""

from pathlib import Path

from utils.config import get_config

_cfg = get_config()

YAML_DIR = Path(_cfg.paths.yaml_dir)
WARE_HOUSE_DIR = Path(_cfg.paths.warehouse_dir)
DEFAULT_WORKSPACE = _cfg.paths.workspace
