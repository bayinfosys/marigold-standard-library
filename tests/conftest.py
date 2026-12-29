"""Loading an application's code by its folder's name.

Every application has a main.py, so a plain import would find one of
them for all.
"""

import importlib
import sys

from pathlib import Path

import pytest

ROOT = Path(__file__).parent.parent


@pytest.fixture
def load(monkeypatch):
    """load("models") is the application's main module, or another of its
    modules when named. Its modules import each other as they do when it
    runs, and are forgotten when the test ends."""
    before = set(sys.modules)

    def load(application: str, module: str = "main"):
        folder = str(ROOT / application)
        if folder not in sys.path:
            monkeypatch.syspath_prepend(folder)
        return importlib.import_module(module)

    yield load

    for name in set(sys.modules) - before:
        path = getattr(sys.modules[name], "__file__", None) or ""
        if Path(path).parent.parent == ROOT:
            del sys.modules[name]
