"""The server's own files in its state folder, written whole or not at all."""

import os
import threading
from pathlib import Path


def write_private(path: Path, text: str) -> None:
    """Replaces `path` with `text` at once, readable by the server alone: the
    file is made 0600, so a token or a key is never readable by others even
    for the moment before a chmod."""
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_name(f".{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    partial.unlink(missing_ok=True)
    fd = os.open(partial, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, "w") as out:
            out.write(text)
    except BaseException:
        partial.unlink(missing_ok=True)
        raise
    partial.replace(path)
