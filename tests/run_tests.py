"""Test dell'addon ClaudeCAD senza GUI.

Esecuzione (Windows, PowerShell):
    & "C:\\Program Files\\FreeCAD 1.1\\bin\\FreeCADCmd.exe" C:\\dev\\claude-cad\\tests\\run_tests.py

Usa una cartella di lavoro temporanea: non tocca C:\\dev\\cad-progetti.
Esce con codice 0 se tutti i test passano, 1 altrimenti.
"""
import math
import os
import shutil
import sys
import tempfile
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "addon", "ClaudeCAD"))

WORKDIR = tempfile.mkdtemp(prefix="claudecad_test_")
os.environ["CLAUDECAD_ROOT"] = WORKDIR

import FreeCAD as App  # noqa: E402
import claudecad_ops as o  # noqa: E402

PI = math.pi
results = []


def check(label, cond, detail=""):
    results.append((label, bool(cond), detail))
    print(f"{'PASS' if cond else 'FAIL'}  {label}" + (f"  [{detail}]" if detail and not cond else ""))


def near(a, b, tol=0.01):
    return a is not None and abs(a - b) <= tol


def volume(name):
    return round(App.ActiveDocument.getObject(name).Shape.Volume, 3)


def expect_error(label, fn, exc_name):
    try:
        fn()
        check(label, False, "nessun errore")
    except Exception as e:
        check(label, type(e).__name__ == exc_name, f"{type(e).__name__}: {e}")


RECT = [{"type": "line", "p1": [0, 0], "p2": [40, 0]},
        {"type": "line", "p1": [40, 0], "p2": [40, 25]},
        {"type": "line", "p1": [40, 25], "p2": [0, 25]},
        {"type": "line", "p1": [0, 25], "p2": [0, 0]}]
RECT_C = [{"type": "Coincident", "args": [0, 2, 1, 1]},
          {"type": "Coincident", "args": [1, 2, 2, 1]},
          {"type": "Coincident", "args": [2, 2, 3, 1]},
          {"type": "Coincident", "args": [3, 2, 0, 1]},
          {"type": "Horizontal", "args": [0]}, {"type": "Horizontal", "args": [2]},
          {"type": "Vertical", "args": [1]}, {"type": "Vertical", "args": [3]},
          {"type": "Coincident", "args": [0, 1, -1, 1]},
          {"type": "DistanceX", "args": [0, 1, 0, 2], "value": 40, "name": "larghezza"},
          {"type": "DistanceY", "args": [1, 1, 1, 2], "value": 25, "name": "altezza"}]


def run():
    v = o.version()
    print(f"FreeCAD {v['freecad']}, addon {v['addon']}, cartella di test {WORKDIR}\n")

    # --- base rettangolare
    o.new_document("T")
    body = o.create_body("Staffa")["body"]
    sk = o.create_sketch(body, "XY_Plane")["sketch"]
    o.add_geometry(sk, RECT)
    st = o.add_constraints(sk, RECT_C)["status"]
    check("rettangolo completamente vincolato", st["fully_constrained"], st)
    check("quote nominate in sketch_status",
          st["dimensions"].get("larghezza", {}).get("value") == 40.0, st["dimensions"])
    check("coordinate della geometria",
          o.sketch_status(sk)["geometry"][1]["end"] == [40.0, 25.0])

    pad = o.pad(sk, 5, False, False, "Base")["feature"]["name"]
    check("pad 40x25x5", near(volume(pad), 5000.0), volume(pad))

    # --- piano datum e foro passante
    dp = o.create_datum_plane(body, "XY_Plane", 5.0, 0, 0, "Piano_sopra")
    check("piano datum creato", dp["ok"], dp)
    hs = o.create_sketch(body, dp["plane"], 0, "Foro")["sketch"]
    o.add_geometry(hs, [{"type": "circle", "center": [20, 12.5], "r": 3}])
    st = o.add_constraints(hs, [
        {"type": "Radius", "args": [0], "value": 3, "name": "r_foro"},
        {"type": "DistanceX", "args": [-1, 1, 0, 3], "value": 20, "name": "x_foro"},
        {"type": "DistanceY", "args": [-1, 1, 0, 3], "value": 12.5, "name": "y_foro"}])["status"]
    check("foro completamente vincolato", st["fully_constrained"], st)

    pk = o.pocket(hs, None, "through_all", False, False, "Foro_passante")
    pk_name = pk["feature"]["name"]
    check("pocket through_all valido", pk["ok"], pk)
    check("pocket through_all: Type=ThroughAll",
          pk["feature"]["params"].get("Type") == "ThroughAll", pk["feature"]["params"])
    check("volume con foro r=3", near(volume(pk_name), 5000 - PI * 9 * 5), volume(pk_name))

    # --- set_datum
    r = o.set_datum(hs, "r_foro", 4)
    check("set_datum r_foro 3 -> 4", r["new"]["value"] == 4.0 and r["status"]["fully_constrained"], r)
    o.recompute()
    check("volume con foro r=4", near(volume(pk_name), 5000 - PI * 16 * 5), volume(pk_name))

    o.set_datum(sk, "larghezza", 50)
    o.recompute()
    check("volume con larghezza 50", near(volume(pk_name), 6250 - PI * 16 * 5), volume(pk_name))

    # --- edit_feature: pad piu' alto, foro sul datum a z=5 non arriva in fondo
    e = o.edit_feature(pad, 8, None, None, None)
    check("edit_feature pad 5 -> 8", e["after"]["params"]["length_mm"] == 8.0, e)
    o.recompute()
    check("foro one side da z=5: profondita' 5",
          near(volume(pk_name), 50 * 25 * 8 - PI * 16 * 5), volume(pk_name))
    e = o.edit_feature(pk_name, None, None, True, None)
    check("edit_feature pocket symmetric", e["after"]["params"].get("SideType") == "Symmetric", e)
    o.recompute()
    check("foro symmetric through_all: passante su 8 mm",
          near(volume(pk_name), 50 * 25 * 8 - PI * 16 * 8), volume(pk_name))

    # --- get_state
    gs = o.get_state()
    feats = {f["name"]: f for f in gs["bodies"][0]["features"]}
    check("get_state: quote dello sketch",
          feats[sk]["dimensions"].get("larghezza", {}).get("value") == 50.0, feats[sk])
    check("get_state: parametri del pad", feats[pad]["params"].get("length_mm") == 8.0, feats[pad])
    check("get_state: piano datum con offset", feats[dp["plane"]].get("offset_mm") == 5.0,
          feats[dp["plane"]])

    # --- delete_constraints + undo
    d = o.delete_constraints(sk, ["altezza"])
    check("delete_constraints altezza: DoF 1", d["status"]["dof"] == 1, d["status"]["dof"])
    u = o.undo(1)
    check("undo elimina vincolo", o.sketch_status(sk)["dof"] == 0, u)

    # --- delete_geometry su sketch di prova
    ts = o.create_sketch(body, "XZ_Plane", 0, "Prova")["sketch"]
    o.add_geometry(ts, [{"type": "line", "p1": [0, 0], "p2": [10, 0]},
                        {"type": "line", "p1": [10, 0], "p2": [10, 10]}])
    o.add_constraints(ts, [{"type": "Coincident", "args": [0, 2, 1, 1]},
                           {"type": "Horizontal", "args": [0]}])
    dg = o.delete_geometry(ts, [0])
    check("delete_geometry: resta 1 geometria", len(dg["status"]["geometry"]) == 1, dg)
    check("delete_geometry: vincoli collegati rimossi", dg["removed_constraints_count"] == 2, dg)

    # --- errori attesi
    expect_error("pocket length senza lunghezza", lambda: o.pocket(hs, None, "length"), "ValueError")
    expect_error("vincolo inesistente", lambda: o.set_datum(sk, "non_esiste", 1), "KeyError")
    expect_error("through_all su pad", lambda: o.edit_feature(pad, None, "through_all"), "ValueError")

    # --- salvataggio ed export
    s1 = o.save_document("prove/staffa.FCStd", False)
    check("save_document con nome", os.path.isfile(s1["path"]), s1)
    s2 = o.save_document(None, False)
    check("save_document sul proprio file", s2["path"] == s1["path"], s2)
    expect_error("save_document su file esistente", lambda: o.save_document("prove/staffa.FCStd", False),
                 "FileExistsError")
    expect_error("save_document fuori cartella", lambda: o.save_document("../fuori.FCStd", False),
                 "PermissionError")
    ex = o.export("prove/staffa.step", None, False, 0.05)
    check("export STEP", ex["bytes"] > 1000, ex)
    ex = o.export("prove/staffa.stl", None, False, 0.05)
    check("export STL", ex["bytes"] > 1000 and ex["facets"] > 0, ex)
    expect_error("export su file esistente", lambda: o.export("prove/staffa.step", None, False),
                 "FileExistsError")
    ex = o.export("prove/staffa.step", None, True, 0.05)
    check("export con overwrite", ex["ok"], ex)

    # --- screenshot senza GUI: errore pulito
    try:
        o.screenshot()
        check("screenshot senza GUI da' errore", False)
    except Exception as e:
        check("screenshot senza GUI da' errore", True, type(e).__name__)


try:
    run()
except Exception:
    traceback.print_exc()
    results.append(("eccezione non prevista", False, ""))
finally:
    shutil.rmtree(WORKDIR, ignore_errors=True)

failed = [r for r in results if not r[1]]
print(f"\n{len(results) - len(failed)}/{len(results)} test superati")
sys.stdout.flush()
os._exit(1 if failed else 0)
