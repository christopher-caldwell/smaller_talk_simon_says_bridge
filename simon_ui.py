"""Load the viewer shipped by the trusted Simon executable, once per helper."""
from functools import lru_cache
from pathlib import Path
import subprocess
import sys
import tempfile


@lru_cache(maxsize=1)
def load(simon):
    with tempfile.TemporaryDirectory() as tmp:
        package = Path(tmp) / "ui"
        try:
            subprocess.run([simon, "ui", "--export-v1", package], stdin=subprocess.DEVNULL,
                           stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, check=True, timeout=10)
        except (OSError, subprocess.SubprocessError) as error:
            raise RuntimeError("Choose a Simon executable with built-in UI support (simon-says ui).") from error
        sys.path.insert(0, str(package))
        try:
            import ui_server  # Imports all viewer modules and reads assets before cleanup.
        finally:
            sys.path.pop(0)
        return ui_server
