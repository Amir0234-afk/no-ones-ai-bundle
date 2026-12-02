import os
from collections.abc import Mapping
from pathlib import Path

TSTACK_HOME_ENV = "TSTACK_HOME"
DEFAULT_HOME_DIRNAME = ".tstack"
MANIFEST_FILENAME = "manifest.json"


def tstack_home(env: Mapping[str, str] | None = None) -> Path:
    values = os.environ if env is None else env
    override = values.get(TSTACK_HOME_ENV, "")
    if override:
        return Path(override)
    return Path.home() / DEFAULT_HOME_DIRNAME


def manifest_path(env: Mapping[str, str] | None = None) -> Path:
    return tstack_home(env) / MANIFEST_FILENAME
