"""Load the model config and build Inspect models from it.

The config file is config/models.yaml (the approved pilot models) unless the environment
variable CARE_EVAL_CONFIG names another, e.g. CARE_EVAL_CONFIG=config/models_dev.yaml for the
free placeholder models.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import yaml
from dotenv import load_dotenv
from inspect_ai.model import GenerateConfig, Model, get_model

ROOT = Path(__file__).resolve().parents[2]
CONFIG_PATH = ROOT / "config" / "models.yaml"
CONFIG_ENV = "CARE_EVAL_CONFIG"

load_dotenv(ROOT / ".env")


def config_path() -> Path:
    path = Path(os.environ.get(CONFIG_ENV) or CONFIG_PATH)
    return path if path.is_absolute() else ROOT / path


def load_config(path: Path | None = None) -> dict[str, Any]:
    return yaml.safe_load((path or config_path()).read_text())


def generate_config(entry: dict[str, Any], run: dict[str, Any]) -> GenerateConfig:
    return GenerateConfig(
        temperature=entry.get("temperature"),
        max_tokens=entry.get("max_tokens"),
        reasoning_effort=entry.get("reasoning_effort"),
        max_retries=run.get("max_retries"),
        attempt_timeout=run.get("attempt_timeout"),
        timeout=run.get("timeout"),
        max_connections=run.get("max_connections"),
    )


def model_args(entry: dict[str, Any]) -> dict[str, Any]:
    """OpenRouter-specific model args (only those that are set)."""
    args: dict[str, Any] = {}
    if entry.get("provider"):
        args["provider"] = entry["provider"]
    if entry.get("reasoning_enabled") is not None:
        args["reasoning_enabled"] = entry["reasoning_enabled"]
    return args


def build_model(entry: dict[str, Any], run: dict[str, Any]) -> Model:
    return get_model(entry["model"], config=generate_config(entry, run), **model_args(entry))


def model_settings(entry: dict[str, Any]) -> dict[str, Any]:
    """The settings recorded with a transcript: everything in the config entry except the name."""
    return {k: v for k, v in entry.items() if k != "model"}


def role_model(role: str, config: dict[str, Any] | None = None) -> Model:
    """The pinned `simulator` or `grader` model."""
    config = config or load_config()
    return build_model(config[role], config["run"])


def target_entry(model_name: str, config: dict[str, Any] | None = None) -> dict[str, Any]:
    """Settings for a target listed in the config, or bare defaults for any other model."""
    config = config or load_config()
    for entry in config["targets"]:
        if entry["model"] == model_name:
            return entry
    return {"model": model_name}
