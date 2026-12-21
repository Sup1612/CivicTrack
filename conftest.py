"""Repo-wide pytest bootstrap. Runs before any test module is collected.

app.core.config.settings is built once, on first import. tests/integration/* import app.main at collection time,
which happens before services/api/tests/conftest.py, so the default must be set here (CI also sets CT_ENV=test)."""
import os

os.environ.setdefault("CT_ENV", "test")
