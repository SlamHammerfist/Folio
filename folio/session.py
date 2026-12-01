"""Crash safety: an error log, detecting that Folio didn't close properly, and recovery copies of
unsaved work."""
import faulthandler
import json
import os
import sys
import threading
import time
import traceback

from PySide6.QtCore import QStandardPaths

LOG_LIMIT = 1024 * 1024


def data_dir():
    """Folio's own data folder (logs, recovery). Follows FOLIO_SETTINGS so tests stay isolated."""
    ini = os.environ.get("FOLIO_SETTINGS")
    if ini:
        d = os.path.join(os.path.dirname(os.path.abspath(ini)), "folio-data")
    else:
        d = QStandardPaths.writableLocation(QStandardPaths.AppDataLocation)
    os.makedirs(d, exist_ok=True)
    return d


def log_dir():
    d = os.path.join(data_dir(), "logs")
    os.makedirs(d, exist_ok=True)
    return d


def log_path():
    return os.path.join(log_dir(), "folio.log")


def log(message):
    """Append a timestamped entry to the log (rotated at about 1 MB)."""
    try:
        path = log_path()
        if os.path.exists(path) and os.path.getsize(path) > LOG_LIMIT:
            os.replace(path, os.path.join(log_dir(), "folio.old.log"))
        with open(path, "a", encoding="utf-8") as f:
            f.write(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] {message.rstrip()}\n")
    except OSError:
        pass


_fault_file = None


def install_error_logging(on_error=None):
    """Log every unhandled Python error (and native crashes) instead of losing them silently.
    on_error(text) is called on the UI side to tell the user."""
    global _fault_file
    try:
        _fault_file = open(os.path.join(log_dir(), "native-crash.log"), "a", encoding="utf-8")
        faulthandler.enable(_fault_file, all_threads=True)
    except OSError:
        pass

    def hook(exc_type, exc, tb):
        text = "".join(traceback.format_exception(exc_type, exc, tb))
        log("Unhandled error:\n" + text)
        if on_error:
            try:
                on_error(text)
            except Exception:
                pass

    sys.excepthook = hook
    threading.excepthook = lambda a: hook(a.exc_type, a.exc_value, a.exc_traceback)
    return hook


def _pid_alive(pid):
    if not pid or pid == os.getpid():
        return pid == os.getpid()
    if sys.platform == "win32":
        import ctypes
        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        h = ctypes.windll.kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid))
        if not h:
            return False
        code = ctypes.c_ulong()
        ctypes.windll.kernel32.GetExitCodeProcess(h, ctypes.byref(code))
        ctypes.windll.kernel32.CloseHandle(h)
        return code.value == 259  # STILL_ACTIVE
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


class CrashGuard:
    """A 'Folio is running' marker. If it's still there at start-up and its process is gone,
    the previous session ended unexpectedly."""

    def __init__(self):
        self.path = os.path.join(data_dir(), "running.json")

    def previous_crashed(self):
        try:
            with open(self.path, encoding="utf-8") as f:
                pid = int(json.load(f).get("pid", 0))
        except (OSError, ValueError):
            return False
        return not _pid_alive(pid)

    def start(self):
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump({"pid": os.getpid(), "started": time.time()}, f)

    def stop(self):
        try:
            os.remove(self.path)
        except OSError:
            pass


class Recovery:
    """Recovery copies of unsaved documents: <key>.pdf + <key>.json (original path, title, time)."""

    def __init__(self):
        self.dir = os.path.join(data_dir(), "recovery")
        os.makedirs(self.dir, exist_ok=True)

    def _paths(self, key):
        return os.path.join(self.dir, key + ".pdf"), os.path.join(self.dir, key + ".json")

    def save(self, key, data, meta):
        pdf, js = self._paths(key)
        tmp = pdf + ".tmp"
        with open(tmp, "wb") as f:
            f.write(data)
        os.replace(tmp, pdf)
        with open(js, "w", encoding="utf-8") as f:
            json.dump(dict(meta, key=key, time=time.time()), f)

    def drop(self, key):
        for p in self._paths(key):
            try:
                os.remove(p)
            except OSError:
                pass

    def pending(self):
        items = []
        for name in os.listdir(self.dir):
            if not name.endswith(".json"):
                continue
            key = name[:-5]
            pdf, js = self._paths(key)
            if not os.path.exists(pdf):
                self.drop(key)
                continue
            try:
                with open(js, encoding="utf-8") as f:
                    meta = json.load(f)
            except (OSError, ValueError):
                continue
            meta["key"] = key
            meta["file"] = pdf
            items.append(meta)
        return sorted(items, key=lambda m: m.get("time", 0), reverse=True)
