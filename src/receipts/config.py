"""What comes from the environment. The key is not here: only the client of the model reads it."""

import os
from pathlib import Path

HARD_LIMIT_USD = 90.0


def data_dir() -> Path:
    return Path(os.environ.get("RECEIPTS_DATA_DIR", "data")).resolve()


def spend_limit() -> float:
    limit = float(os.environ.get("RECEIPTS_SPEND_LIMIT_USD") or 30)
    if not 0 <= limit <= HARD_LIMIT_USD:
        raise ValueError(f"the spending limit has to be between 0 and {HARD_LIMIT_USD:.0f} USD")
    return limit


def owner_token() -> str | None:
    return os.environ.get("RECEIPTS_OWNER_TOKEN") or None


def load_env(path: Path = Path(".env")) -> None:
    """Reads .env without printing it. What is already in the environment wins."""
    if not path.is_file():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        name, sep, value = line.strip().partition("=")
        if sep and not name.startswith("#"):
            os.environ.setdefault(name.removeprefix("export ").strip(), value.strip().strip("\"'"))
