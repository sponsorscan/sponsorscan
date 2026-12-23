"""The dashboard's "Did you apply?" prompt.

The prompt is JavaScript, so tests/apply_prompt.js runs the shipped code in Node
with stand-in page elements. Node is not needed to use sponsorscan, and this is
skipped without it.
"""

import shutil
import subprocess
from pathlib import Path

import pytest

NODE = shutil.which("node")


@pytest.mark.skipif(NODE is None, reason="Node.js is not installed")
def test_apply_prompt():
    script = Path(__file__).with_name("apply_prompt.js")
    result = subprocess.run([NODE, str(script)], capture_output=True, text=True,
                            encoding="utf-8", timeout=60)
    assert result.returncode == 0, result.stdout + result.stderr
