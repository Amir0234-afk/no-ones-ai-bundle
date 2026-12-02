import os
from collections.abc import Mapping
from pathlib import Path

NOTOSTACK_HOME_ENV = "NOTOSTACK_HOME"
DEFAULT_HOME_DIRNAME = ".notostack"
MANIFEST_FILENAME = "manifest.json"


def notostack_home(env: Mapping[str, str] | None = None) -> Path:
    values = os.environ if env is None else env
    override = values.get(NOTOSTACK_HOME_ENV, "")
    if override:
        return Path(override)
    return Path.home() / DEFAULT_HOME_DIRNAME


def manifest_path(env: Mapping[str, str] | None = None) -> Path:
    return notostack_home(env) / MANIFEST_FILENAME
