"""Load, save and query the pipeline configuration (config/config.yaml)."""

from __future__ import annotations

import copy
import shutil
from pathlib import Path
from typing import Any

import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
CONFIG_DIR = REPO_ROOT / "config"
EXAMPLE_CONFIG = CONFIG_DIR / "config.example.yaml"
DEFAULT_CONFIG = CONFIG_DIR / "config.yaml"


class Config:
    """Thin wrapper around the YAML dictionary.

    >>> cfg = Config.load()
    >>> cfg["region"]["target_crs"]
    'EPSG:32632'
    >>> cfg.path("raw/era5land_tunisia")      # absolute Path inside data_root
    """

    def __init__(self, data: dict, source: Path | None = None):
        self.data = data
        self.source = Path(source) if source else None

    # ------------------------------------------------------------------ I/O
    @classmethod
    def load(cls, path: str | Path | None = None) -> "Config":
        path = Path(path) if path else DEFAULT_CONFIG
        if not path.exists():
            if path == DEFAULT_CONFIG and EXAMPLE_CONFIG.exists():
                shutil.copy(EXAMPLE_CONFIG, DEFAULT_CONFIG)
            else:
                raise FileNotFoundError(f"Config file not found: {path}")
        with open(path, encoding="utf-8") as f:
            data = yaml.safe_load(f) or {}
        return cls(data, path)

    def save(self, path: str | Path | None = None) -> Path:
        path = Path(path) if path else (self.source or DEFAULT_CONFIG)
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            yaml.safe_dump(self.data, f, sort_keys=False, allow_unicode=True)
        self.source = path
        return path

    def copy(self) -> "Config":
        return Config(copy.deepcopy(self.data), self.source)

    # --------------------------------------------------------------- access
    def __getitem__(self, key: str) -> Any:
        return self.data[key]

    def get(self, key: str, default: Any = None) -> Any:
        return self.data.get(key, default)

    def section(self, name: str) -> dict:
        if name not in self.data:
            raise KeyError(f"Section '{name}' missing from config {self.source}")
        return self.data[name]

    @property
    def data_root(self) -> Path:
        root = Path(self.data.get("project", {}).get("data_root", "data"))
        if not root.is_absolute():
            base = self.source.parent if self.source else REPO_ROOT
            root = (base / root).resolve()
        return root

    def path(self, rel: str | Path) -> Path:
        """Resolve a path from the config: absolute paths are kept, relative ones go under data_root."""
        p = Path(rel)
        return p if p.is_absolute() else self.data_root / p

    @property
    def threads(self) -> int:
        return int(self.data.get("project", {}).get("threads", 4))

    # ------------------------------------------------------------- override
    def set_dotted(self, dotted: str, value: Any) -> None:
        """cfg.set_dotted("era5land_hourly.start_year", 2000)"""
        keys = dotted.split(".")
        node = self.data
        for k in keys[:-1]:
            node = node.setdefault(k, {})
        node[keys[-1]] = value

    def apply_overrides(self, overrides: list[str] | None) -> None:
        """Apply KEY=VALUE strings (VALUE parsed as YAML, so lists/numbers work)."""
        for item in overrides or []:
            if "=" not in item:
                raise ValueError(f"Override must look like section.key=value, got: {item}")
            key, raw = item.split("=", 1)
            self.set_dotted(key.strip(), yaml.safe_load(raw))
