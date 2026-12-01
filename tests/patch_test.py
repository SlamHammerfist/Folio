"""Slim patch updates: chosen only when kept files match, applied by the real helper, refused if tampered.

Needs a fresh build (installer/stage.py). Uses a local fake GitHub; never touches the real install.
Usage: python tests/patch_test.py <output_dir>
"""
import hashlib
import http.server
import json
import os
import shutil
import subprocess
import sys
import threading

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.normpath(os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else "."))
os.makedirs(OUT, exist_ok=True)
os.environ["FOLIO_SETTINGS"] = os.path.join(OUT, "inproc-settings.ini")
DIST = os.path.join(ROOT, "dist")
results = []


def check(name, cond, detail=""):
    results.append((name, bool(cond), detail))
    print(("PASS " if cond else "FAIL ") + name + (f"  [{detail}]" if detail else ""))


def sha(path):
    return hashlib.sha256(open(path, "rb").read()).hexdigest()


def main():
    m1 = json.load(open(os.path.join(DIST, "update.json")))
    m2 = json.load(open(os.path.join(DIST, "update2.json")))
    full = os.path.join(DIST, m1["zip"])
    patch = os.path.join(DIST, m2["zip"])
    version = m2["version"]
    check("patch is much smaller than full package", os.path.getsize(patch) < os.path.getsize(full) / 10,
          f"{os.path.getsize(patch) // 1024} KB vs {os.path.getsize(full) // 1024} KB")
    check("patch manifest keeps the OCR data", "tessdata/eng.traineddata" in m2["keep"])
    check("checksums in manifests match the files", m1["sha256"] == sha(full) and m2["sha256"] == sha(patch))

    files = {"update.json": os.path.join(DIST, "update.json"), m1["zip"]: full,
             "update2.json": os.path.join(DIST, "update2.json"), m2["zip"]: patch}

    class H(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            base = f"http://127.0.0.1:{self.server.server_port}"
            if self.path == "/releases/latest":
                body = json.dumps({"tag_name": f"v{version}", "body": "", "html_url": base, "assets": [
                    {"name": n, "size": os.path.getsize(p), "browser_download_url": f"{base}/dl/{n}"}
                    for n, p in files.items()]}).encode()
            elif self.path.startswith("/dl/") and self.path[4:] in files:
                body = open(files[self.path[4:]], "rb").read()
            else:
                self.send_response(404)
                self.end_headers()
                return
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    os.environ["FOLIO_UPDATE_URL"] = f"http://127.0.0.1:{srv.server_port}/releases/latest"
    os.environ["FOLIO_FAKE_VERSION"] = "1.0.0"

    from PySide6.QtWidgets import QApplication
    app = QApplication([])
    from folio import updater as U

    # a temporary "installation" made from the build
    inst = os.path.join(OUT, "FolioInstall")
    shutil.rmtree(inst, ignore_errors=True)
    shutil.copytree(os.path.join(DIST, "FolioApp"), inst)
    open(os.path.join(inst, "unins000.exe"), "wb").close()
    tess = os.path.join(inst, "app", "tessdata", "eng.traineddata")

    info = U.fetch_latest()
    check("release lists both packages", info.patch_url and info.manifest2_url and info.zip_url and info.manifest_url)
    plan = U.UpdateChecker._package_plan(info, root=inst)
    check("matching install -> slim patch", plan and plan[0] == info.patch_url and plan[1] == m2["sha256"])
    original = open(tess, "rb").read()
    with open(tess, "ab") as f:
        f.write(b"x")
    plan = U.UpdateChecker._package_plan(info, root=inst)
    check("changed OCR data -> full package", plan and plan[0] == info.zip_url and plan[1] == m1["sha256"])
    os.remove(tess)
    plan = U.UpdateChecker._package_plan(info, root=inst)
    check("missing OCR data -> full package", plan and plan[0] == info.zip_url)
    open(tess, "wb").write(original)
    check("running from source -> full package (no install to keep files from)",
          U.UpdateChecker._package_plan(info)[0] == info.zip_url)

    # the real installed helper applies the patch, carrying the OCR data over
    def apply(zip_path, digest):
        py = os.path.join(inst, "runtime", "python.exe")
        code = ("import sys; sys.path.insert(0, r'%s'); import update_helper as h; "
                "h.apply(r'%s', '%s', r'%s', '%s')") % (os.path.join(inst, "app", "folio"), zip_path, digest, inst,
                                                         version)
        return subprocess.run([py, "-E", "-s", "-c", code], capture_output=True, text=True,
                              env=dict(os.environ, FOLIO_NO_RELAUNCH="1"))

    init = os.path.join(inst, "app", "folio", "__init__.py")

    def set_version(path, text):  # read first, then write (opening with "w" empties the file)
        with open(path, "w") as f:
            f.write(text)
    set_version(init, open(init).read().replace(f'APP_VERSION = "{version}"', 'APP_VERSION = "0.0.1"'))
    r = apply(patch, m2["sha256"])
    check("helper applied the patch", r.returncode == 0, r.stderr.strip()[-120:])
    check("new code installed", f'APP_VERSION = "{version}"' in open(init).read())
    check("OCR data carried over intact", os.path.exists(tess) and sha(tess) == m2["keep"]["tessdata/eng.traineddata"])
    check("no leftovers", not os.path.exists(os.path.join(inst, "app.old")) and
          not os.path.exists(os.path.join(inst, "app.new")))
    py = os.path.join(inst, "runtime", "python.exe")
    r = subprocess.run([py, "-E", "-s", "-c", "import sys; sys.path.insert(0, r'%s'); from folio import ocr; "
                        "print(ocr.languages())" % os.path.join(inst, "app")], capture_output=True, text=True)
    check("OCR still works after the patch", "['eng']" in r.stdout, (r.stdout + r.stderr).strip()[-80:])

    # tampered OCR data: the patch is refused and nothing changes
    set_version(init, open(init).read().replace(f'APP_VERSION = "{version}"', 'APP_VERSION = "0.0.2"'))
    with open(tess, "ab") as f:
        f.write(b"x")
    r = apply(patch, m2["sha256"])
    check("patch refused when kept file differs", r.returncode != 0 and "tessdata/eng.traineddata" in r.stderr,
          r.stderr.strip()[-120:])
    ver_line = [l for l in open(init).read().splitlines() if "APP_VERSION" in l]
    check("nothing changed after refusal", 'APP_VERSION = "0.0.2"' in open(init).read()
          and not os.path.exists(os.path.join(inst, "app.new")),
          f"{ver_line}, app.new exists={os.path.exists(os.path.join(inst, 'app.new'))}")
    # ...and the full package still repairs it
    r = apply(full, m1["sha256"])
    check("full package still applies", r.returncode == 0 and f'APP_VERSION = "{version}"' in open(init).read()
          and sha(tess) == m2["keep"]["tessdata/eng.traineddata"], r.stderr.strip()[-120:])

    srv.shutdown()
    shutil.rmtree(inst, ignore_errors=True)
    fails = [x for x in results if not x[1]]
    print(f"\n{len(results) - len(fails)}/{len(results)} checks passed")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
