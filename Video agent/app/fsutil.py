"""Safe file replacement on Windows (V6.2, 2026-12-12).

os.replace(tmp, dst) raises PermissionError [WinError 5] when another process holds dst open without delete sharing
(a reader thread, an antivirus scan, the Explorer preview pane, a sync client). The error stopped real runs
("project.tmp -> project.json: 拒绝访问"). replace() retries for a few seconds; write_text() falls back to overwriting
the file in place, which Windows allows while others only read it, so a save never fails for this reason."""
from __future__ import annotations

import os
import time
from pathlib import Path

WAITS = (0.05, 0.1, 0.2, 0.3, 0.5, 0.8, 1.2, 1.5)      # about 4.7 s in all


def replace(src: Path | str, dst: Path | str, waits=WAITS) -> None:
    """os.replace with retries while the destination is locked; the last PermissionError is raised."""
    for i, w in enumerate((0.0, *waits)):
        if w:
            time.sleep(w)
        try:
            os.replace(src, dst)
            return
        except PermissionError:
            if i == len(waits):
                raise


def write_text(path: Path | str, text: str, encoding: str = "utf-8", waits=WAITS) -> None:
    """Write through a temporary file and replace; if the target stays locked, overwrite it in place instead."""
    path = Path(path)
    tmp = path.with_suffix(path.suffix + ".tmp") if path.suffix != ".json" else path.with_suffix(".tmp")
    tmp.write_text(text, encoding=encoding)
    try:
        replace(tmp, path, waits)
    except PermissionError:
        with open(path, "w", encoding=encoding) as f:
            f.write(text)
        try:
            tmp.unlink()
        except OSError:
            pass
