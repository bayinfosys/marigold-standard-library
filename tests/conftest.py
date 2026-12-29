"""Loading an application's code by its folder's name.

Every application has a main.py, so a plain import would find one of
them for all.
"""

import importlib.util

from pathlib import Path

import pytest

ROOT = Path(__file__).parent.parent


@pytest.fixture
def load():
    def load(application: str):
        path = ROOT / application / "main.py"
        spec = importlib.util.spec_from_file_location(f"{application}_main", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    return load
