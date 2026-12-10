import os
import sys
import tempfile
from pathlib import Path

# make the package importable when running `pytest` from windows-agent/
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("REMOTELINK_HOME", tempfile.mkdtemp(prefix="remotelink-test-"))
