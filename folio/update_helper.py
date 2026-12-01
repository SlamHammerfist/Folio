"""Applies an app-update package to an installed Folio.

Run by Folio's own bundled, signed pythonw.exe from the installed copy of this file, so no new
executable is ever started (Windows Smart App Control blocks unsigned, unknown programs).

    pythonw -E -s update_helper.py --zip Z --sha256 H --root R --pid P --version V
        waits for Folio (pid P) to exit, applies the package (asking for admin rights through the
        normal Windows prompt only when the install folder isn't writable), then restarts Folio.

    ... --apply-only        the elevated step: verify + swap files + record the new version.

Only the standard library is used, and nothing is imported from the folder being replaced.
"""
import argparse
import ctypes
import hashlib
import os
import shutil
import subprocess
import sys
import time
import zipfile

APP_ID_KEY = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\{5C3DBE2B-54D0-4916-9E3B-E7E136A9FC7A}_is1"


def message(text, error=False):
    try:
        ctypes.windll.user32.MessageBoxW(None, text, "Folio update", 0x10 if error else 0x40)
    except Exception:
        pass


def wait_for_exit(pid, timeout=60):
    if not pid:
        return
    SYNCHRONIZE = 0x00100000
    h = ctypes.windll.kernel32.OpenProcess(SYNCHRONIZE, False, int(pid))
    if h:
        ctypes.windll.kernel32.WaitForSingleObject(h, int(timeout * 1000))
        ctypes.windll.kernel32.CloseHandle(h)


def writable(folder):
    probe = os.path.join(folder, f".folio-write-test-{os.getpid()}")
    try:
        with open(probe, "w") as f:
            f.write("x")
        os.remove(probe)
        return True
    except OSError:
        return False


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def apply(zip_path, expected_sha, root, version):
    """Verify the package and swap root\\app for its contents. Rolls back on any failure."""
    if sha256_file(zip_path) != expected_sha.lower():
        raise RuntimeError("The update package failed its integrity check, so nothing was changed.")
    app, new, old = (os.path.join(root, n) for n in ("app", "app.new", "app.old"))
    for leftover in (new, old):
        shutil.rmtree(leftover, ignore_errors=True)
    with zipfile.ZipFile(zip_path) as z:
        for info in z.infolist():
            name = info.filename.replace("\\", "/")
            if not name.startswith("app/") or ".." in name.split("/") or name.endswith("/"):
                continue
            dest = os.path.join(new, *name[len("app/"):].split("/"))
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            with z.open(info) as src, open(dest, "wb") as out:
                shutil.copyfileobj(src, out)
        # Patch packages leave out large unchanged files and list them (with SHA-256) in keep.json;
        # take those from the current installation, checking each one.
        keep = {}
        if "keep.json" in z.namelist():
            import json
            keep = json.loads(z.read("keep.json").decode("utf-8"))
    for rel, expected in keep.items():
        parts = rel.replace("\\", "/").split("/")
        if ".." in parts or not parts[0]:
            continue
        src = os.path.join(app, *parts)
        dst = os.path.join(new, *parts)
        if not os.path.exists(src) or sha256_file(src) != expected.lower():
            shutil.rmtree(new, ignore_errors=True)
            raise RuntimeError(f"The update needs {rel} from the current installation, but it's missing or "
                               "different, so nothing was changed. Install the full update from the release page.")
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copy2(src, dst)
    if not os.path.exists(os.path.join(new, "folio_main.py")):
        shutil.rmtree(new, ignore_errors=True)
        raise RuntimeError("The update package is incomplete, so nothing was changed.")
    for attempt in range(20):  # Folio may take a moment to let go of its files
        try:
            os.replace(app, old)
            break
        except OSError:
            time.sleep(0.5)
    else:
        shutil.rmtree(new, ignore_errors=True)
        raise RuntimeError("Folio's files are still in use, so the update was not applied.")
    try:
        os.replace(new, app)
    except OSError:
        os.replace(old, app)  # roll back
        raise
    shutil.rmtree(old, ignore_errors=True)
    record_version(root, version)


def record_version(root, version):
    """Show the new version under Settings > Apps."""
    try:
        import winreg
    except ImportError:
        return
    pf = [os.path.normcase(os.environ.get(k, "")) for k in ("ProgramFiles", "ProgramW6432")]
    hive = winreg.HKEY_LOCAL_MACHINE if any(p and os.path.normcase(root).startswith(p) for p in pf) \
        else winreg.HKEY_CURRENT_USER
    try:
        with winreg.OpenKey(hive, APP_ID_KEY, 0, winreg.KEY_SET_VALUE | winreg.KEY_WOW64_64KEY) as k:
            winreg.SetValueEx(k, "DisplayVersion", 0, winreg.REG_SZ, version)
            winreg.SetValueEx(k, "DisplayName", 0, winreg.REG_SZ, "Folio")
    except OSError:
        pass


def run_elevated_and_wait(args):
    """Re-run this script with admin rights (Windows asks the user) and wait. Returns exit code."""
    class SHELLEXECUTEINFOW(ctypes.Structure):
        _fields_ = [("cbSize", ctypes.c_ulong), ("fMask", ctypes.c_ulong), ("hwnd", ctypes.c_void_p),
                    ("lpVerb", ctypes.c_wchar_p), ("lpFile", ctypes.c_wchar_p),
                    ("lpParameters", ctypes.c_wchar_p), ("lpDirectory", ctypes.c_wchar_p),
                    ("nShow", ctypes.c_int), ("hInstApp", ctypes.c_void_p), ("lpIDList", ctypes.c_void_p),
                    ("lpClass", ctypes.c_wchar_p), ("hkeyClass", ctypes.c_void_p),
                    ("dwHotKey", ctypes.c_ulong), ("hIcon", ctypes.c_void_p), ("hProcess", ctypes.c_void_p)]
    info = SHELLEXECUTEINFOW()
    info.cbSize = ctypes.sizeof(info)
    info.fMask = 0x00000040  # SEE_MASK_NOCLOSEPROCESS
    info.lpVerb = "runas"
    info.lpFile = sys.executable
    info.lpParameters = subprocess.list2cmdline(["-E", "-s", os.path.abspath(__file__)] + args)
    info.lpDirectory = os.path.dirname(sys.executable)
    info.nShow = 0
    if not ctypes.windll.shell32.ShellExecuteExW(ctypes.byref(info)):
        return None  # the user said no at the Windows prompt
    ctypes.windll.kernel32.WaitForSingleObject(ctypes.c_void_p(info.hProcess), 0xFFFFFFFF)
    code = ctypes.c_ulong()
    ctypes.windll.kernel32.GetExitCodeProcess(ctypes.c_void_p(info.hProcess), ctypes.byref(code))
    ctypes.windll.kernel32.CloseHandle(ctypes.c_void_p(info.hProcess))
    return code.value


def relaunch(root):
    exe = os.path.join(root, "runtime", "pythonw.exe")
    main = os.path.join(root, "app", "folio_main.py")
    if os.path.exists(exe) and os.path.exists(main) and not os.environ.get("FOLIO_NO_RELAUNCH"):
        subprocess.Popen([exe, "-E", "-s", main], cwd=os.path.dirname(main),
                         creationflags=0x00000008)  # DETACHED_PROCESS


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--zip", required=True)
    ap.add_argument("--sha256", required=True)
    ap.add_argument("--root", required=True)
    ap.add_argument("--version", required=True)
    ap.add_argument("--pid", type=int, default=0)
    ap.add_argument("--apply-only", action="store_true")
    a = ap.parse_args(argv)

    if a.apply_only:  # elevated step
        try:
            apply(a.zip, a.sha256, a.root, a.version)
            return 0
        except Exception as e:
            message(f"Folio couldn't be updated:\n\n{e}", error=True)
            return 2

    wait_for_exit(a.pid)
    try:
        if writable(a.root):
            apply(a.zip, a.sha256, a.root, a.version)
            ok = True
        else:
            code = run_elevated_and_wait(["--zip", a.zip, "--sha256", a.sha256, "--root", a.root,
                                          "--version", a.version, "--apply-only"])
            ok = code == 0
            if code is None:
                message("The update was cancelled. Folio will start without updating; you can try again "
                        "from Help > Check for Updates.")
    except Exception as e:
        ok = False
        message(f"Folio couldn't be updated:\n\n{e}", error=True)
    try:
        if ok:
            os.remove(a.zip)
    except OSError:
        pass
    relaunch(a.root)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
