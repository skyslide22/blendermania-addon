"""Blendermania log file for bug reports: debug() output and Python errors (sys.stderr) of the Blender session.

%APPDATA%/Blendermania/logs/blendermania.log; the previous session is kept as blendermania.1.log.
Stays on the user's PC; private data is only removed when a bug report is built (utils/BugReport.py).
"""
import os
import sys
import threading
from datetime import datetime

from .Constants import PATH_SETTINGS_FOLDER

LOG_DIR      = PATH_SETTINGS_FOLDER + "logs/"
LOG_FILE     = LOG_DIR + "blendermania.log"
LOG_FILE_OLD = LOG_DIR + "blendermania.1.log"
MAX_BYTES    = 4 * 1024 * 1024        # rotate within a session when it gets this big

# a new Blender process starts a new log; addon reloads in the same process keep writing into it
_SESSION_ENV = "BLENDERMANIA_LOG_PID"

# a background export worker must not rotate the log of the Blender it works for (that one logs its problems)
_IS_EXPORT_WORKER = bool(os.environ.get("BLENDERMANIA_EXPORT_WORKER"))

_lock = threading.Lock()
_file = None
_size = 0


def _rotate() -> None:
    try:
        if os.path.isfile(LOG_FILE) and os.path.getsize(LOG_FILE) > 0:
            os.replace(LOG_FILE, LOG_FILE_OLD)
    except OSError:
        pass


def _open():
    global _file, _size
    if _file is not None:
        return _file
    try:
        os.makedirs(LOG_DIR, exist_ok=True)
        if os.environ.get(_SESSION_ENV) != str(os.getpid()):
            os.environ[_SESSION_ENV] = str(os.getpid())
            _rotate()
        _file = open(LOG_FILE, "a", encoding="utf-8", errors="replace")
        _size = _file.tell()
    except OSError:
        _file = None
    return _file


def write(text: str) -> None:
    """append raw text (never raises: logging must not break the addon)"""
    global _file, _size
    if not text or _IS_EXPORT_WORKER:
        return
    with _lock:
        try:
            f = _open()
            if f is None:
                return
            f.write(text)
            f.flush()
            _size += len(text)
            if _size > MAX_BYTES:
                f.close()
                _file = None
                _rotate()
        except Exception:
            pass


class _StderrTee:
    """sys.stderr wrapper: Python errors (operator tracebacks, timer errors) also go into the log file"""
    _blendermania_tee = True

    def __init__(self, stream):
        self._stream = stream

    def write(self, s):
        try:
            n = self._stream.write(s)
        except Exception:
            n = len(s)
        write(s)
        return n

    def flush(self):
        try:
            self._stream.flush()
        except Exception:
            pass

    def __getattr__(self, name):
        return getattr(self._stream, name)


def _unwrap_stderr() -> None:
    while getattr(sys.stderr, "_blendermania_tee", False):   # also wrappers of an earlier addon load
        sys.stderr = sys.stderr._stream


def install(header: str = "") -> None:
    _unwrap_stderr()
    if sys.stderr is not None:
        sys.stderr = _StderrTee(sys.stderr)
    write(f"\n===== {datetime.now():%Y-%m-%d %H:%M:%S} {header}\n")


def uninstall() -> None:
    global _file
    _unwrap_stderr()
    with _lock:
        if _file is not None:
            try:
                _file.close()
            except Exception:
                pass
            _file = None
