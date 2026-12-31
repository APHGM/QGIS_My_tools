"""Build the release files for gdb_capture from this repo.

Run with QGIS's Python (no other Python is needed):
    "C:\\Program Files\\QGIS 4.4.0\\apps\\Python312\\python.exe" tools/build_release.py [--deploy]

* reads the version from gdb_capture/metadata.txt
* writes releases/gdb_capture_vX.Y.Z.zip (forward-slash paths, no __pycache__/.pyc)
* writes docs/GDB_Capture_Tools_User_Guide_vX.Y.Z.pdf from gdb_capture/help.html (Edge headless)
* removes older versions of both from releases/ and docs/ (only the final version is kept)
* --deploy: copies the zip + PDF to P:\\COMMON\\Arun\\QGIS\\plugins and removes older gdb_capture builds there
"""
import glob
import os
import re
import shutil
import subprocess
import sys
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PLUGINS_DIR = r"P:\COMMON\Arun\QGIS\plugins"
EDGE = r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"


def version():
    txt = open(os.path.join(ROOT, "gdb_capture", "metadata.txt"), encoding="utf-8").read()
    return re.search(r"^version=(.+)$", txt, re.M).group(1).strip()


def build_zip(ver):
    out = os.path.join(ROOT, "releases", f"gdb_capture_v{ver}.zip")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for r, dirs, files in os.walk(os.path.join(ROOT, "gdb_capture")):
            dirs[:] = [d for d in dirs if d != "__pycache__"]
            for n in files:
                if not n.endswith(".pyc"):
                    p = os.path.join(r, n)
                    z.write(p, os.path.relpath(p, ROOT).replace("\\", "/"))
    return out


def build_pdf(ver):
    out = os.path.join(ROOT, "docs", f"GDB_Capture_Tools_User_Guide_v{ver}.pdf")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    html = "file:///" + os.path.join(ROOT, "gdb_capture", "help.html").replace("\\", "/")
    subprocess.run([EDGE, "--headless", "--disable-gpu", "--no-pdf-header-footer",
                    f"--print-to-pdf={out}", html], check=False, capture_output=True)
    return out


def prune(folder, pattern, keep):
    for p in glob.glob(os.path.join(folder, pattern)):
        if os.path.abspath(p) != os.path.abspath(keep):
            os.remove(p)
            print("removed", p)


if __name__ == "__main__":
    ver = version()
    z, pdf = build_zip(ver), build_pdf(ver)
    prune(os.path.join(ROOT, "releases"), "gdb_capture_v*.zip", z)
    prune(os.path.join(ROOT, "docs"), "GDB_Capture_Tools_User_Guide_v*.pdf", pdf)
    print("built", z, os.path.exists(pdf) and pdf)
    if "--deploy" in sys.argv:
        for f in (z, pdf):
            shutil.copy2(f, PLUGINS_DIR)
        prune(PLUGINS_DIR, "gdb_capture_v*.zip", os.path.join(PLUGINS_DIR, os.path.basename(z)))
        prune(PLUGINS_DIR, "GDB_Capture_Tools_User_Guide_v*.pdf", os.path.join(PLUGINS_DIR, os.path.basename(pdf)))
        print("deployed to", PLUGINS_DIR)
