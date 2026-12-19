import os
import sys
import tempfile
from pathlib import Path

os.environ["FAKE_LLM"] = "1"
os.environ["DATA_DIR"] = tempfile.mkdtemp(prefix="cj-test-")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
