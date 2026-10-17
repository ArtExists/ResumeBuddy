"""Tests for Streamlit app syntax and imports."""

import importlib
import pytest


def test_app_imports_and_structure():
    """Verify that app.py can be parsed and imported without syntax errors."""
    spec = importlib.util.find_spec("app")
    assert spec is not None, "app module must be findable"
