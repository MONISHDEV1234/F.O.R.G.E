"""Shared pytest setup.

Tests must never write into the developer's real database (backend/data/forge.db).
Point DB_PATH at a throwaway file before any app module reads settings, and keep
the background simulator from flooding the test database with packets.
"""

from __future__ import annotations

import os
import tempfile

_TEST_DB_DIR = tempfile.mkdtemp(prefix="forge-tests-")
os.environ["DB_PATH"] = os.path.join(_TEST_DB_DIR, "forge-test.db")
os.environ.setdefault("FORGE_SIMULATOR", "0")
os.environ["FORGE_MODEL_DIR"] = os.path.join(_TEST_DB_DIR, "models")
os.environ["FORGE_ALERT_WEBHOOK_URL"] = ""
