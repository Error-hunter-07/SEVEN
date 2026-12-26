"""An OS lock is released on exit, including an unclean shutdown."""
import os
from contextlib import contextmanager
from pathlib import Path
from Database import local_db


@contextmanager
def exclusive_owner():
    directory = Path(local_db.DB_DIR)
    directory.mkdir(parents=True, exist_ok=True)
    with (directory / "session.lock").open("a+b") as handle:
        handle.seek(0)
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as error:
            raise RuntimeError("Cannot acquire exclusive ownership of the SEVEN data directory") from error
        yield
