"""Check GitHub Releases for a newer Folio and install it.

A release carries:
    Folio-Patch-<version>.zip          Folio's code without large unchanged files (smallest update)
    update2.json                       {"format": 2, "version", "runtime", "zip", "sha256", "keep": {file: sha256}}
    Folio-Update-<version>.zip         Folio's whole app folder (in-place update for older Folio versions)
    update.json                        {"version", "runtime", "zip", "sha256"} for that package
    Folio-Setup-<version>.exe          the full installer (new installs, or a changed runtime)
    Folio-Setup-<version>.exe.sha256   its SHA-256 checksum ("<hex>  <filename>")

In-place updates are applied by folio/update_helper.py running on Folio's own signed Python, so no
new executable has to be started (Windows Smart App Control blocks unknown, unsigned programs).
Nothing is installed unless its SHA-256 matches the published value.
"""
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import urllib.error
import urllib.request

from PySide6.QtCore import QObject, Signal

from . import APP_VERSION, UPDATE_REPO

USER_AGENT = f"Folio-Updater/{APP_VERSION}"


def api_url():
    # FOLIO_UPDATE_URL lets tests point the updater at a local server.
    return os.environ.get("FOLIO_UPDATE_URL") or f"https://api.github.com/repos/{UPDATE_REPO}/releases/latest"


def current_version():
    return os.environ.get("FOLIO_FAKE_VERSION") or APP_VERSION  # override is for testing only


def local_runtime_id():
    """Identifies the bundled runtime; an update package only fits an identical runtime."""
    import platform
    import PySide6
    import pymupdf
    rev = "1"
    try:
        with open(os.path.join(os.path.dirname(os.path.abspath(sys.executable)), "RUNTIME_REV")) as f:
            rev = f.read().strip() or "1"
    except OSError:
        pass
    return f"python{platform.python_version()}|pyside{PySide6.__version__}|pymupdf{pymupdf.VersionBind}|rev{rev}"


def parse_version(text):
    """'v1.2.10' -> (1, 2, 10). Anything after the numbers (e.g. '-beta') is ignored."""
    m = re.match(r"\s*[vV]?(\d+(?:\.\d+)*)", text or "")
    if not m:
        return ()
    parts = [int(p) for p in m.group(1).split(".")]
    while len(parts) < 3:
        parts.append(0)
    return tuple(parts)


def is_newer(latest, current):
    a, b = parse_version(latest), parse_version(current)
    return bool(a) and a > b


class UpdateInfo:
    def __init__(self, version, notes, page_url, asset_name, asset_url, asset_size, checksum_url,
                 manifest_url=None, zip_url=None, manifest2_url=None, patch_url=None):
        self.manifest2_url = manifest2_url
        self.patch_url = patch_url
        self.manifest_url = manifest_url
        self.zip_url = zip_url
        self.version = version
        self.notes = notes or ""
        self.page_url = page_url
        self.asset_name = asset_name
        self.asset_url = asset_url
        self.asset_size = asset_size
        self.checksum_url = checksum_url


def _get(url, timeout=15):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/vnd.github+json"})
    return urllib.request.urlopen(req, timeout=timeout)


def quick_url():
    """The latest release's update.json. Served from GitHub's download servers, which (unlike the API)
    have no limit of 60 requests an hour, so it can be read at every start."""
    if os.environ.get("FOLIO_UPDATE_QUICK_URL"):
        return os.environ["FOLIO_UPDATE_QUICK_URL"]
    if os.environ.get("FOLIO_UPDATE_URL"):
        return None  # tests that fake the API only
    return f"https://github.com/{UPDATE_REPO}/releases/latest/download/update.json"


def latest_version_quick():
    """Version of the latest release, or None if it can't be determined this way."""
    url = quick_url()
    if not url:
        return None
    with _get(url) as r:
        return (json.loads(r.read().decode("utf-8")).get("version") or "").strip() or None


def fetch_latest(url=None):
    """Return UpdateInfo for the latest published release (raises on network/format errors)."""
    with _get(url or api_url()) as r:
        data = json.loads(r.read().decode("utf-8"))
    tag = data.get("tag_name") or ""
    assets = data.get("assets") or []
    exe = next((a for a in assets if re.fullmatch(r"Folio-Setup-.*\.exe", a.get("name", ""))), None)
    chk = None
    if exe:
        chk = next((a for a in assets if a.get("name") == exe["name"] + ".sha256"), None)
    manifest = next((a for a in assets if a.get("name") == "update.json"), None)
    package = next((a for a in assets if re.fullmatch(r"Folio-Update-.*\.zip", a.get("name", ""))), None)
    manifest2 = next((a for a in assets if a.get("name") == "update2.json"), None)
    patch = next((a for a in assets if re.fullmatch(r"Folio-Patch-.*\.zip", a.get("name", ""))), None)
    return UpdateInfo(
        version=tag.lstrip("vV"),
        notes=data.get("body") or "",
        page_url=data.get("html_url") or "",
        asset_name=exe["name"] if exe else None,
        asset_url=exe["browser_download_url"] if exe else None,
        asset_size=exe.get("size", 0) if exe else 0,
        checksum_url=chk["browser_download_url"] if chk else None,
        manifest_url=manifest["browser_download_url"] if manifest else None,
        zip_url=package["browser_download_url"] if package else None,
        manifest2_url=manifest2["browser_download_url"] if manifest2 else None,
        patch_url=patch["browser_download_url"] if patch else None,
    )


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def fetch_checksum(url):
    with _get(url) as r:
        text = r.read().decode("utf-8", "replace")
    m = re.search(r"\b([0-9a-fA-F]{64})\b", text)
    if not m:
        raise ValueError("The published checksum file is not in the expected format.")
    return m.group(1).lower()


def download(url, dest, progress=None, cancelled=lambda: False):
    """Stream url to dest. progress(done, total). Returns False if cancelled."""
    tmp = dest + ".part"
    with _get(url, timeout=30) as r, open(tmp, "wb") as f:
        total = int(r.headers.get("Content-Length") or 0)
        done = 0
        while True:
            if cancelled():
                break
            chunk = r.read(256 * 1024)
            if not chunk:
                break
            f.write(chunk)
            done += len(chunk)
            if progress:
                progress(done, total)
    if cancelled():
        os.remove(tmp)
        return False
    os.replace(tmp, dest)
    return True


def install_root():
    """Folder Folio is installed in (contains unins000.exe), or None when running from source."""
    root = os.path.dirname(os.path.dirname(os.path.abspath(sys.executable)))
    if os.path.basename(os.path.dirname(os.path.abspath(sys.executable))).lower() == "runtime" and \
            os.path.exists(os.path.join(root, "unins000.exe")):
        return root
    return None


def install_scope_flag(root):
    """Keep the existing install type: all users (Program Files) or just this user."""
    pf = [os.path.normcase(os.environ.get(k, "")) for k in ("ProgramFiles", "ProgramFiles(x86)", "ProgramW6432")]
    r = os.path.normcase(root or "")
    return "/ALLUSERS" if any(p and r.startswith(p) for p in pf) else "/CURRENTUSER"


BLOCKED_HINT = ("Windows blocked the downloaded installer. This happens when Smart App Control is on, "
                "because the installer isn't code-signed. Download it from the release page instead, or "
                "install it on a PC where it's allowed.")


def _detached():
    return (subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP) if sys.platform == "win32" else 0


def launch_installer(path, root):
    """Run the full installer quietly; it closes Folio, updates it and starts it again."""
    args = [path, "/SILENT", "/NORESTART", "/CLOSEAPPLICATIONS", install_scope_flag(root)]
    try:
        subprocess.Popen(args, close_fds=True, creationflags=_detached())
    except OSError as e:
        if getattr(e, "winerror", None) == 4551 or "Application Control" in str(e):
            raise RuntimeError(BLOCKED_HINT) from e
        raise


def launch_app_update(zip_path, sha256, root, version):
    """Start the installed update helper on Folio's own signed Python; it waits for Folio to exit."""
    exe = os.path.join(root, "runtime", "pythonw.exe")
    helper = os.path.join(root, "app", "folio", "update_helper.py")
    if not (os.path.exists(exe) and os.path.exists(helper)):
        raise RuntimeError("This installation has no update helper. Install the update from the release page.")
    args = [exe, "-E", "-s", helper, "--zip", zip_path, "--sha256", sha256, "--root", root,
            "--version", version, "--pid", str(os.getpid())]
    subprocess.Popen(args, cwd=tempfile.gettempdir(), close_fds=True, creationflags=_detached())


class UpdateChecker(QObject):
    """Runs network work on a background thread and reports back on the UI thread."""
    found = Signal(object)        # UpdateInfo (newer than this version)
    up_to_date = Signal(str)      # latest version
    failed = Signal(str)
    progress = Signal(int, int)   # bytes done, total
    downloaded = Signal(object)   # ("package" | "installer", verified path, sha256, version)
    download_failed = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._cancel = False

    def check(self):
        def work():
            try:
                # cheap, unlimited check first; the API (rate limited) only when there's something new
                try:
                    quick = latest_version_quick()
                except Exception:
                    quick = None
                if quick and not is_newer(quick, current_version()):
                    self.up_to_date.emit(quick)
                    return
                info = fetch_latest()
            except Exception as e:
                self.failed.emit(_friendly(e))
                return
            if is_newer(info.version, current_version()):
                self.found.emit(info)
            else:
                self.up_to_date.emit(info.version or current_version())
        threading.Thread(target=work, daemon=True).start()

    def cancel(self):
        self._cancel = True

    def download(self, info):
        self._cancel = False

        def work():
            try:
                plan = self._package_plan(info)
                if plan:
                    self._fetch_package(info, *plan)
                    return
                if not info.asset_url:
                    raise RuntimeError("This release has no installer attached.")
                if not info.checksum_url:
                    raise RuntimeError("This release has no checksum, so it can't be verified. "
                                       "Download it from the release page instead.")
                expected = fetch_checksum(info.checksum_url)
                folder = os.path.join(tempfile.gettempdir(), "Folio-update")
                os.makedirs(folder, exist_ok=True)
                dest = os.path.join(folder, os.path.basename(info.asset_name))
                ok = download(info.asset_url, dest, lambda d, t: self.progress.emit(d, t), lambda: self._cancel)
                if not ok:
                    self.download_failed.emit("")
                    return
                actual = sha256_file(dest)
                if actual != expected:
                    os.remove(dest)
                    raise RuntimeError("The downloaded installer doesn't match its published checksum, "
                                       "so it was deleted and not run.")
                self.downloaded.emit(("installer", dest, expected, info.version))
            except Exception as e:
                self.download_failed.emit(_friendly(e))
        threading.Thread(target=work, daemon=True).start()

    @staticmethod
    def _package_plan(info, root=None):
        """(zip_url, sha256) for the smallest in-place package that fits this installation:
        the patch when every file it relies on is present here unchanged, else the full package."""
        root = root or install_root()
        if info.manifest2_url and info.patch_url and root:
            try:
                with _get(info.manifest2_url) as r:
                    m = json.loads(r.read().decode("utf-8"))
                keep = m.get("keep") or {}
                if (m.get("format") == 2 and m.get("runtime") == local_runtime_id()
                        and re.fullmatch(r"[0-9a-fA-F]{64}", m.get("sha256", ""))
                        and all(_local_matches(root, rel, h) for rel, h in keep.items())):
                    return info.patch_url, m["sha256"].lower()
            except Exception:
                pass  # fall back to the full package
        if not (info.manifest_url and info.zip_url):
            return None
        with _get(info.manifest_url) as r:
            m = json.loads(r.read().decode("utf-8"))
        if m.get("runtime") != local_runtime_id() or not re.fullmatch(r"[0-9a-fA-F]{64}", m.get("sha256", "")):
            return None
        return info.zip_url, m["sha256"].lower()

    def _fetch_package(self, info, url, expected):
        folder = os.path.join(tempfile.gettempdir(), "Folio-update")
        os.makedirs(folder, exist_ok=True)
        dest = os.path.join(folder, f"Folio-Update-{info.version}.zip")
        ok = download(url, dest, lambda d, t: self.progress.emit(d, t), lambda: self._cancel)
        if not ok:
            self.download_failed.emit("")
            return
        if sha256_file(dest) != expected:
            os.remove(dest)
            raise RuntimeError("The downloaded update doesn't match its published checksum, "
                               "so it was deleted and not installed.")
        self.downloaded.emit(("package", dest, expected, info.version))


def _local_matches(root, rel, expected):
    parts = rel.replace("\\", "/").split("/")
    if ".." in parts:
        return False
    path = os.path.join(root, "app", *parts)
    return os.path.exists(path) and sha256_file(path) == str(expected).lower()


def _friendly(e):
    if isinstance(e, urllib.error.HTTPError) and e.code == 404:
        return "No published release was found."
    if isinstance(e, urllib.error.URLError):
        return "Couldn't reach GitHub. Check your internet connection."
    return str(e) or e.__class__.__name__
