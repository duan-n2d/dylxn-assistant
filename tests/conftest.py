import os
from pathlib import Path

import pytest


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line(
        "markers",
        "requires_model: downloads the embedding model; run with DYLXN_RUN_MODEL_TESTS=1",
    )


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    if os.environ.get("DYLXN_RUN_MODEL_TESTS") == "1":
        return

    skip = pytest.mark.skip(reason="set DYLXN_RUN_MODEL_TESTS=1 to download the embedding model")
    for item in items:
        if "requires_model" in item.keywords:
            item.add_marker(skip)


@pytest.fixture
def lock_folder(monkeypatch: pytest.MonkeyPatch):
    """Make a folder unlistable on any OS, as missing permissions or a lost share do."""
    scandir = os.scandir

    def lock(folder: Path) -> None:
        def patched(path="."):
            if Path(path) == folder:
                raise PermissionError(13, "Permission denied", str(path))
            return scandir(path)

        monkeypatch.setattr(os, "scandir", patched)

    return lock
