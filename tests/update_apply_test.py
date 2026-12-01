"""Real in-place update: run the installed update helper against a temporary copy of the staged app.

Needs dist/FolioApp (run installer/stage.py first). Never touches the real installation.
Usage: python tests/update_apply_test.py <output_dir>
"""
import hashlib
import os
import shutil
import subprocess
import sys
import time
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.normpath(os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else "."))
results = []


def check(name, cond, detail=""):
    results.append((name, bool(cond), detail))
    print(("PASS " if cond else "FAIL ") + name + (f"  [{detail}]" if detail else ""))


def folio_pids(root):
    """pids of pythonw processes running from this root (via PowerShell)."""
    root = os.path.normpath(root)
    out = subprocess.run(["powershell", "-NoProfile", "-Command",
                          f"Get-Process pythonw -ErrorAction SilentlyContinue | Where-Object {{ $_.Path -like "
                          f"'{root}*' }} | ForEach-Object {{ $_.Id }}"], capture_output=True, text=True).stdout
    return [int(x) for x in out.split()]


def make_package(src_app, version, path):
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for d, _, files in os.walk(src_app):
            for f in files:
                full = os.path.join(d, f)
                arc = "app/" + os.path.relpath(full, src_app).replace(os.sep, "/")
                if arc == "app/folio/__init__.py":
                    text = open(full, encoding="utf-8").read()
                    import re
                    z.writestr(arc, re.sub(r'APP_VERSION = "[^"]+"', f'APP_VERSION = "{version}"', text))
                elif not arc.endswith(".pyc"):
                    z.write(full, arc)
    return hashlib.sha256(open(path, "rb").read()).hexdigest()


def main():
    staged = os.path.join(ROOT, "dist", "FolioApp")
    if not os.path.isdir(staged):
        print("run installer/stage.py first")
        return 1
    inst = os.path.join(OUT, "FolioInstall")
    shutil.rmtree(inst, ignore_errors=True)
    shutil.copytree(staged, inst)
    open(os.path.join(inst, "unins000.exe"), "wb").close()  # marks it as an installation
    pyw = os.path.join(inst, "runtime", "pythonw.exe")
    env = dict(os.environ, FOLIO_INSTANCE=f"Folio-apply-test-{os.getpid()}",
               FOLIO_SETTINGS=os.path.join(OUT, "apply-settings.ini"))
    env.pop("FOLIO_NO_RELAUNCH", None)

    pkg = os.path.join(OUT, "Folio-Update-9.9.9.zip")
    sha = make_package(os.path.join(staged, "app"), "9.9.9", pkg)

    # 1) Folio running; the helper must wait for it, then swap the code and restart Folio
    app = subprocess.Popen([pyw, "-E", "-s", os.path.join(inst, "app", "folio_main.py")], env=env,
                           cwd=os.path.join(inst, "app"))
    time.sleep(5)
    pids = folio_pids(inst)
    check("installed copy running", pids, str(pids))
    helper = subprocess.Popen([pyw, "-E", "-s", os.path.join(inst, "app", "folio", "update_helper.py"),
                               "--zip", pkg, "--sha256", sha, "--root", inst, "--version", "9.9.9",
                               "--pid", str(pids[0] if pids else 0)], env=env, cwd=OUT)
    time.sleep(2)
    check("helper waits while Folio is open", helper.poll() is None and
          'APP_VERSION = "9.9.9"' not in open(os.path.join(inst, "app", "folio", "__init__.py")).read())
    t_close = time.time()
    for pid in pids:  # Folio closing itself for the update
        subprocess.run(["taskkill", "/PID", str(pid), "/F"], capture_output=True)
    helper.wait(60)
    check("helper finished OK", helper.returncode == 0, str(helper.returncode))
    text = open(os.path.join(inst, "app", "folio", "__init__.py"), encoding="utf-8").read()
    check("app code replaced with new version", 'APP_VERSION = "9.9.9"' in text)
    check("runtime untouched", os.path.exists(os.path.join(inst, "runtime", "pythonw.exe")))
    check("no leftovers", not os.path.exists(os.path.join(inst, "app.old")) and
          not os.path.exists(os.path.join(inst, "app.new")))
    check("package deleted after success", not os.path.exists(pkg))
    time.sleep(4)
    new = folio_pids(inst)
    check("Folio restarted after update", new and not set(new) & set(pids), str(new))
    for pid in new:
        subprocess.run(["taskkill", "/PID", str(pid), "/F"], capture_output=True)
    time.sleep(1)

    # 2) a tampered package is refused and nothing changes
    pkg2 = os.path.join(OUT, "Folio-Update-9.9.10.zip")
    make_package(os.path.join(staged, "app"), "9.9.10", pkg2)
    env2 = dict(env, FOLIO_NO_RELAUNCH="1")
    # (the helper shows an error box on failure; run the apply step directly so the test isn't blocked)
    r = subprocess.run([pyw, "-E", "-s", "-c",
                        "import sys; sys.path.insert(0, r'%s'); import update_helper as h; "
                        "h.apply(r'%s', '%s', r'%s', '9.9.10')" % (os.path.join(inst, "app", "folio"), pkg2,
                                                                     "0" * 64, inst)],
                       env=env2, capture_output=True, text=True)
    check("tampered package refused", r.returncode != 0 and "integrity" in r.stderr, r.stderr.strip()[-90:])
    text = open(os.path.join(inst, "app", "folio", "__init__.py"), encoding="utf-8").read()
    check("nothing changed after refusal", 'APP_VERSION = "9.9.9"' in text)

    shutil.rmtree(inst, ignore_errors=True)
    fails = [x for x in results if not x[1]]
    print(f"\n{len(results) - len(fails)}/{len(results)} checks passed")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
