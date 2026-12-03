"""Test di ClaudeCAD dentro la GUI di FreeCAD (anche viste esplose, PDF, screenshot).

Uso (Windows):
    "C:\\Program Files\\FreeCAD 26.3\\bin\\freecad.exe" C:\\dev\\claude-cad\\tests\\run_gui_tests.py

FreeCAD si apre, esegue tests/run_tests.py dopo che l'interfaccia e' pronta, scrive il
risultato nel file indicato da CLAUDECAD_GUI_RESULT (default: claudecad_gui_tests.txt
nella cartella temporanea) e si chiude da solo con codice 0 (tutti superati) o 1.
Non lavora sui tuoi documenti: i test creano documenti propri in una cartella
temporanea. Non usare FreeCAD mentre i test girano (circa 10 minuti).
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
    except SystemExit as e:  # run_tests termina con os._exit; qui solo per sicurezza
        code = int(e.code or 0)
    except Exception:
        buf.write(traceback.format_exc())
    sys.stdout = old
    buf.close()
    os._exit(code)


QtCore.QTimer.singleShot(4000, _main)
