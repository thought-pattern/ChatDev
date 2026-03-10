"""Shared server configuration constants."""

import os
from pathlib import Path

YAML_DIR = Path("yaml_instance")
WARE_HOUSE_DIR = Path("WareHouse")
DEFAULT_WORKSPACE = os.environ.get("CHATDEV_WORKSPACE", None)
