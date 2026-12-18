"""ClaudeCAD tests inside FreeCAD's GUI (including exploded views, PDF, screenshots).

Usage (Windows):
    "C:\\Program Files\\FreeCAD 26.3\\bin\\freecad.exe" C:\\dev\\claude-cad\\tests\\run_gui_tests.py

FreeCAD opens, runs tests/run_tests.py once the interface is ready, writes the
result to the file given by CLAUDECAD_GUI_RESULT (default: claudecad_gui_tests.txt
in the temporary folder) and closes by itself with exit code 0 (all passed) or 1.
It does not work on your documents: the tests create their own documents in a
temporary folder. Do not use FreeCAD while the tests run (about 10 minutes).
"""
import os
import runpy
import sys
import tempfile
import traceback

from PySide import QtCore

HERE = os.path.dirname(os.path.abspath(__file__))
RESULT = os.environ.get("CLAUDECAD_GUI_RESULT") or os.path.join(tempfile.gettempdir(),
                                                                 "claudecad_gui_tests.txt")


def _main():
    buf = open(RESULT, "w", encoding="utf-8", buffering=1)
    old = sys.stdout
    sys.stdout = buf
    code = 1
    try:
        import FreeCAD
        print("FreeCAD " + " ".join(str(x) for x in FreeCAD.Version()[:4]) + " (GUI)")
        runpy.run_path(os.path.join(HERE, "run_tests.py"), run_name="__main__")
    except SystemExit as e:  # run_tests ends with os._exit; this is just a safeguard
        code = int(e.code or 0)
    except Exception:
        buf.write(traceback.format_exc())
    sys.stdout = old
    buf.close()
    os._exit(code)


QtCore.QTimer.singleShot(4000, _main)
