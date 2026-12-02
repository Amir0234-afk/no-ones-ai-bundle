from collections.abc import Callable
from pathlib import Path


def apply_to_file(path: Path, transform: Callable[[str], str], missing_text: str = "") -> bool:
    original = path.read_bytes().decode("utf-8") if path.exists() else missing_text
    updated = transform(original)
    if updated == original:
        return False
    path.write_bytes(updated.encode("utf-8"))
    return True
