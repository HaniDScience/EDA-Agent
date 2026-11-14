"""Test isolation: every test run uses its own throw-away data directory, never the real project history."""
import atexit
import os
import shutil
import tempfile

_DATA = tempfile.mkdtemp(prefix="eda_test_data_")
os.environ["DATA_DIR"] = _DATA  # must be set before app modules read their settings
os.environ["LLM_PROVIDER"] = "offline"
atexit.register(shutil.rmtree, _DATA, ignore_errors=True)
