"""Assemble dist/FolioApp: a signed Python runtime + only the libraries Folio needs + Folio's code.

Why not a PyInstaller .exe? Windows Smart App Control blocks unsigned executables it hasn't seen
before, and every freshly built .exe is new. Here Folio is started by the official, signed
pythonw.exe, and every DLL is an unmodified, widely distributed file that Windows recognises.

Run with the project's venv:  .venv\\Scripts\\python installer\\stage.py
"""
import fnmatch
import os
import shutil
import sys
import sysconfig

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "dist", "FolioApp")
BASE = sys.base_prefix                       # the installed CPython (signed by the PSF)
SITE = sysconfig.get_paths()["purelib"]      # the venv's site-packages

RUNTIME_FILES = ["python.exe", "pythonw.exe", "python3.dll", f"python{sys.version_info[0]}{sys.version_info[1]}.dll",
                 "vcruntime140.dll", "vcruntime140_1.dll", "LICENSE.txt"]
LIB_SKIP_DIRS = {"site-packages", "test", "tests", "idlelib", "tkinter", "turtledemo", "ensurepip",
                 "__pycache__", "lib2to3", "pydoc_data", "venv"}
DLLS_SKIP = ["_tkinter*", "tcl*", "tk*", "*_test*", "_testcapi*", "_testinternalcapi*", "_testmultiphase*",
             "_testbuffer*", "_testclinic*", "_testimportmultiple*", "_testlimitedcapi*", "_testsinglephase*",
             "_ctypes_test*", "xxlimited*", "xxsubtype*"]

PYSIDE_FILES = [
    "__init__.py", "_config.py", "_git_pyside_version.py", "pyside6.abi3.dll",
    "QtCore.pyd", "QtGui.pyd", "QtWidgets.pyd", "QtPrintSupport.pyd", "QtNetwork.pyd",
    "Qt6Core.dll", "Qt6Gui.dll", "Qt6Widgets.dll", "Qt6PrintSupport.dll", "Qt6Network.dll",
    "msvcp140.dll", "msvcp140_1.dll", "msvcp140_2.dll", "msvcp140_codecvt_ids.dll",
    "vcruntime140.dll", "vcruntime140_1.dll", "concrt140.dll",
]
PYSIDE_PLUGINS = {
    "platforms": ["qwindows.dll"],
    "styles": ["qmodernwindowsstyle.dll"],
    "imageformats": ["qgif.dll", "qico.dll", "qjpeg.dll", "qtiff.dll", "qwebp.dll"],
}
APP_FILES = ["folio_main.py", "folio.ico", "LICENSE", "THIRD-PARTY-NOTICES.md"]
# Bump when the bundled runtime changes (Python/Qt/PyMuPDF files). In-place update packages only
# install onto an identical runtime; otherwise the updater falls back to the full installer.
RUNTIME_REV = "1"


def copytree(src, dst, skip_dirs=(), skip_files=()):
    for dirpath, dirnames, filenames in os.walk(src):
        dirnames[:] = [d for d in dirnames if d not in skip_dirs]
        rel = os.path.relpath(dirpath, src)
        target = os.path.join(dst, rel)
        os.makedirs(target, exist_ok=True)
        for f in filenames:
            if any(fnmatch.fnmatch(f, pat) for pat in skip_files) or f.endswith((".pyc", ".pyi", ".lib")):
                continue
            shutil.copy2(os.path.join(dirpath, f), os.path.join(target, f))


def main():
    if os.path.exists(OUT):
        shutil.rmtree(OUT)
    rt = os.path.join(OUT, "runtime")
    os.makedirs(rt)
    # --- signed Python runtime
    for f in RUNTIME_FILES:
        if os.path.exists(os.path.join(BASE, f)):
            shutil.copy2(os.path.join(BASE, f), rt)
    copytree(os.path.join(BASE, "DLLs"), os.path.join(rt, "DLLs"), skip_files=DLLS_SKIP)
    copytree(os.path.join(BASE, "Lib"), os.path.join(rt, "Lib"), skip_dirs=LIB_SKIP_DIRS)
    sp = os.path.join(rt, "Lib", "site-packages")
    os.makedirs(sp)
    # --- PySide6 (only the modules Folio uses)
    src = os.path.join(SITE, "PySide6")
    dst = os.path.join(sp, "PySide6")
    os.makedirs(dst)
    for f in PYSIDE_FILES:
        shutil.copy2(os.path.join(src, f), dst)
    for sub, files in PYSIDE_PLUGINS.items():
        os.makedirs(os.path.join(dst, "plugins", sub))
        for f in files:
            shutil.copy2(os.path.join(src, "plugins", sub, f), os.path.join(dst, "plugins", sub))
    copytree(os.path.join(SITE, "shiboken6"), os.path.join(sp, "shiboken6"), skip_dirs={"__pycache__"})
    # --- PyMuPDF
    for name in os.listdir(SITE):
        if (name.startswith("pymupdf") or name == "fitz") and not name.endswith(".dist-info"):
            p = os.path.join(SITE, name)
            if os.path.isdir(p):
                copytree(p, os.path.join(sp, name), skip_dirs={"__pycache__"})
            else:
                shutil.copy2(p, sp)
    # --- Folio itself
    app = os.path.join(OUT, "app")
    copytree(os.path.join(ROOT, "folio"), os.path.join(app, "folio"), skip_dirs={"__pycache__"})
    for f in APP_FILES:
        if os.path.exists(os.path.join(ROOT, f)):
            shutil.copy2(os.path.join(ROOT, f), app)
    if os.path.isdir(os.path.join(ROOT, "tessdata")):  # OCR language data
        copytree(os.path.join(ROOT, "tessdata"), os.path.join(app, "tessdata"))
    if os.path.isdir(os.path.join(ROOT, "licenses")):
        copytree(os.path.join(ROOT, "licenses"), os.path.join(app, "licenses"))
    with open(os.path.join(rt, "RUNTIME_REV"), "w") as f:
        f.write(RUNTIME_REV)
    # Precompile everything: Program Files isn't writable for normal users, so Python couldn't
    # cache .pyc files there and every launch would recompile.
    import compileall
    compileall.compile_dir(OUT, quiet=1, workers=0)
    total = sum(os.path.getsize(os.path.join(d, f)) for d, _, fs in os.walk(OUT) for f in fs)
    print(f"Staged {OUT}  ({total / 1024 / 1024:.0f} MB)")
    make_update_package(app)


# Large files that rarely change. Patch packages leave them out and list their SHA-256 instead; the
# update helper copies them from the current installation (after checking the hash).
KEEP_DIRS = ["tessdata"]


def make_update_package(app):
    """Builds the in-place update packages in dist/:
       Folio-Update-<v>.zip + update.json    full app folder (understood by every Folio with an updater)
       Folio-Patch-<v>.zip  + update2.json   app folder minus the KEEP_DIRS files (Folio 1.5.2+)"""
    import hashlib
    import json
    import platform
    import re
    import zipfile
    import PySide6
    import pymupdf
    version = re.search(r'APP_VERSION = "([^"]+)"',
                        open(os.path.join(ROOT, "folio", "__init__.py"), encoding="utf-8").read()).group(1)
    runtime = (f"python{platform.python_version()}|pyside{PySide6.__version__}|"
               f"pymupdf{pymupdf.VersionBind}|rev{RUNTIME_REV}")
    dist = os.path.dirname(OUT)
    for old in os.listdir(dist):
        if (old.startswith("Folio-Update-") or old.startswith("Folio-Patch-")) and old.endswith(".zip"):
            os.remove(os.path.join(dist, old))

    files = []
    for d, _, names in os.walk(app):
        for f in sorted(names):
            full = os.path.join(d, f)
            files.append((full, os.path.relpath(full, app).replace(os.sep, "/")))

    def sha256(path):
        h = hashlib.sha256()
        with open(path, "rb") as fh:
            for chunk in iter(lambda: fh.read(1 << 20), b""):
                h.update(chunk)
        return h.hexdigest()

    keep = {rel: sha256(full) for full, rel in files if rel.split("/")[0] in KEEP_DIRS}

    def build(name, skip, extra=None):
        zpath = os.path.join(dist, name)
        with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED) as z:
            for full, rel in files:
                if rel not in skip:
                    z.write(full, "app/" + rel)
            if extra:
                z.writestr("keep.json", json.dumps(extra, indent=2))
        return zpath

    full_zip = build(f"Folio-Update-{version}.zip", set())
    patch_zip = build(f"Folio-Patch-{version}.zip", set(keep), keep)
    with open(os.path.join(dist, "update.json"), "w", encoding="utf-8") as f:
        json.dump({"version": version, "runtime": runtime, "zip": os.path.basename(full_zip),
                   "sha256": sha256(full_zip)}, f, indent=2)
    with open(os.path.join(dist, "update2.json"), "w", encoding="utf-8") as f:
        json.dump({"format": 2, "version": version, "runtime": runtime, "zip": os.path.basename(patch_zip),
                   "sha256": sha256(patch_zip), "keep": keep}, f, indent=2)
    print(f"Update packages: full {os.path.getsize(full_zip) / 1024:.0f} KB, "
          f"patch {os.path.getsize(patch_zip) / 1024:.0f} KB (keeps {len(keep)} file(s)) for runtime {runtime}")


if __name__ == "__main__":
    main()
