"""Small shared helpers: project paths, config, schema and CSV reading."""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
import yaml

ROOT = Path(__file__).resolve().parents[2]


def load_config() -> dict:
    return yaml.safe_load((ROOT / "config.yaml").read_text())


def path(key: str) -> Path:
    """A path from config.yaml, e.g. path('clients_dir')."""
    return ROOT / load_config()["paths"][key]


def load_schema() -> dict:
    return yaml.safe_load(path("schema").read_text())


def read_csv_raw(file) -> pd.DataFrame:
    """Read a CSV exactly as written: every value stays a string, 'N/A' stays 'N/A'.

    pandas would otherwise silently turn 'N/A', 'null' and '' into NaN and '0012' into 12,
    hiding exactly the mess we want to see.
    """
    return pd.read_csv(file, dtype=str, keep_default_na=False, na_filter=False)


def write_json(file: Path, data) -> None:
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(json.dumps(data, indent=2, default=str))


def read_json(file: Path):
    return json.loads(Path(file).read_text())


def client_dirs(split: str = "all") -> list[Path]:
    """The generated client folders, optionally only 'dev' or 'test'."""
    dirs = sorted(p for p in path("clients_dir").glob("client_*") if p.is_dir())
    if split == "all":
        return dirs
    return [d for d in dirs if read_json(d / "answer_key.json")["split"] == split]
