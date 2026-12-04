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
    line = f"{'PASS' if cond else 'FAIL'}  {label}" + (f"  [{detail}]" if detail and not cond else "")
    enc = getattr(sys.stdout, "encoding", None) or "ascii"
    print(line.encode(enc, "backslashreplace").decode(enc))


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


def run_params():
    print("\n--- Parametri (fase 2)")
    o.new_document("P")
    body = o.create_body("Piastra")["body"]
    sk = o.create_sketch(body, "XY_Plane")["sketch"]
    o.add_geometry(sk, RECT)
    o.add_constraints(sk, RECT_C)
    pad = o.pad(sk, 5, False, False, "Base")["feature"]["name"]

    # promote: crea larghezza e altezza e le collega
    pr = o.promote_to_parameters(sk, None)
    names = sorted(p["name"] for p in pr["promoted"])
    check("promote_to_parameters crea larghezza e altezza", names == ["altezza", "larghezza"], pr)
    check("sketch ancora vincolato dopo promote", pr["status"]["fully_constrained"], pr["status"])
    gp = {p["name"]: p for p in o.get_parameters()["parameters"]}
    check("get_parameters: valori e unita'",
          gp["larghezza"]["value"] == 40.0 and gp["larghezza"]["unit"] == "mm", gp)
    check("get_parameters: used_by della larghezza",
          any(u["object"] == sk for u in gp["larghezza"]["used_by"]), gp["larghezza"])

    # parametro per la feature
    sp = o.set_parameter("spessore", 5, "mm", "spessore piastra")
    check("set_parameter crea spessore", sp["created"], sp)
    lk = o.link_to_parameter(pad, "Length", "spessore")
    check("link Pad.Length -> spessore", lk["expression"] == "Parametri.spessore" and lk["ok"], lk)

    sp = o.set_parameter("larghezza", 60, "mm", None)
    check("set_parameter larghezza 40 -> 60", sp["old"]["value"] == 40.0 and sp["new"]["value"] == 60.0, sp)
    check("volume 60x25x5", near(volume(pad), 7500.0), volume(pad))

    # foro collegato con espressione
    dp = o.create_datum_plane(body, "XY_Plane", 2.5, 0, 0, "Piano_medio")["plane"]
    hs = o.create_sketch(body, dp, 0, "Foro")["sketch"]
    o.add_geometry(hs, [{"type": "circle", "center": [30, 12.5], "r": 3}])
    o.add_constraints(hs, [
        {"type": "Radius", "args": [0], "value": 3, "name": "r_foro"},
        {"type": "DistanceX", "args": [-1, 1, 0, 3], "value": 30, "name": "x_foro"},
        {"type": "DistanceY", "args": [-1, 1, 0, 3], "value": 12.5, "name": "y_foro"}])
    pk = o.pocket(hs, None, "through_all", True, False, "Foro")["feature"]["name"]
    o.set_parameter("r_foro", 3, "mm", "raggio foro")
    o.link_to_parameter(hs, "r_foro", "r_foro")
    lk = o.link_to_parameter(hs, "x_foro", "larghezza / 2")
    check("link con espressione larghezza / 2", lk["expression"] == "Parametri.larghezza / 2", lk)
    lk = o.link_to_parameter(hs, "y_foro", "altezza / 2")
    check("foro vincolato dopo i collegamenti", lk["status"]["fully_constrained"], lk["status"])
    check("volume con foro r=3", near(volume(pk), 7500 - PI * 9 * 5), volume(pk))

    o.set_parameter("larghezza", 80, "mm", None)
    cx = o.sketch_status(hs)["geometry"][0]["center"][0]
    check("foro segue larghezza / 2 (x = 40)", near(cx, 40.0), cx)
    check("volume con larghezza 80", near(volume(pk), 80 * 25 * 5 - PI * 9 * 5), volume(pk))
    o.set_parameter("spessore", 8, "mm", None)
    check("foro passante con spessore 8", near(volume(pk), 80 * 25 * 8 - PI * 9 * 8), volume(pk))

    # protezioni
    expect_error("set_datum su quota collegata", lambda: o.set_datum(sk, "larghezza", 50), "PermissionError")
    expect_error("edit_feature su Length collegata", lambda: o.edit_feature(pad, 7), "PermissionError")
    expect_error("delete_parameter usato", lambda: o.delete_parameter("spessore", False), "PermissionError")
    expect_error("link a parametro inesistente",
                 lambda: o.link_to_parameter(pad, "Length", "Parametri.non_esiste"), "KeyError")
    expect_error("nome parametro A1", lambda: o.set_parameter("A1", 3), "ValueError")
    expect_error("unita' non ammessa", lambda: o.set_parameter("x", 3, "cm"), "ValueError")
    pr = o.promote_to_parameters(sk, None)
    check("promote ripetuto: nulla da fare", not pr["promoted"] and len(pr["skipped"]) == 2, pr)

    # undo
    o.set_parameter("altezza", 30, "mm", None)
    check("volume con altezza 30", near(volume(pk), 80 * 30 * 8 - PI * 9 * 8), volume(pk))
    o.undo(1)
    gp = {p["name"]: p for p in o.get_parameters()["parameters"]}
    check("undo set_parameter: altezza torna 25", gp["altezza"]["value"] == 25.0, gp["altezza"])
    check("undo set_parameter: volume ripristinato", near(volume(pk), 80 * 25 * 8 - PI * 9 * 8), volume(pk))

    # unlink e delete
    ul = o.unlink_parameter(pad, "Length")
    check("unlink Pad.Length", ul["ok"] and near(volume(pk), 80 * 25 * 8 - PI * 9 * 8), ul)
    e = o.edit_feature(pad, 6, None, None, None)
    check("edit_feature dopo unlink", e["after"]["params"]["length_mm"] == 6.0, e)
    dl = o.delete_parameter("spessore", False)
    check("delete_parameter non usato", dl["ok"] and not dl["unlinked"], dl)
    dl = o.delete_parameter("r_foro", True)
    check("delete_parameter force scollega", len(dl["unlinked"]) == 1, dl)
    r = o.sketch_status(hs)
    check("raggio resta 3 dopo force", any(c.get("name") == "r_foro" and c["value"] == 3.0
                                           and "expression" not in c for c in r["constraints"]), r)
    o.set_parameter("nuovo", 1, "", None)
    gp = o.get_parameters()["parameters"]
    # righe: 2 larghezza, 3 altezza, 4 spessore (eliminato), 5 r_foro (eliminato)
    check("nuovo parametro riusa la prima riga libera",
          any(p["name"] == "nuovo" and p["cell"] == "B4" for p in gp), gp)

    # get_state
    gs = o.get_state()
    feats = {f["name"]: f for f in gs["bodies"][0]["features"]}
    check("get_state: parametri presenti", {p["name"] for p in gs["parameters"]} >= {"larghezza", "altezza"},
          gs["parameters"])
    check("get_state: quota con espressione",
          feats[sk]["dimensions"]["larghezza"].get("expression") == "Parametri.larghezza", feats[sk])

    # persistenza: salva, chiudi, riapri
    path = o.save_document("prove/parametri.FCStd", False)["path"]
    App.closeDocument(App.ActiveDocument.Name)
    doc = App.openDocument(path)
    App.setActiveDocument(doc.Name)
    gp = {p["name"]: p for p in o.get_parameters()["parameters"]}
    check("dopo riapertura: parametri presenti", gp.get("larghezza", {}).get("value") == 80.0, gp)
    o.set_parameter("larghezza", 90, "mm", None)
    cx = o.sketch_status(hs)["geometry"][0]["center"][0]
    check("dopo riapertura: collegamenti attivi", near(cx, 45.0), cx)


def rect(sketch, x0, y0, w, h):
    o.add_geometry(sketch, [
        {"type": "line", "p1": [x0, y0], "p2": [x0 + w, y0]},
        {"type": "line", "p1": [x0 + w, y0], "p2": [x0 + w, y0 + h]},
        {"type": "line", "p1": [x0 + w, y0 + h], "p2": [x0, y0 + h]},
        {"type": "line", "p1": [x0, y0 + h], "p2": [x0, y0]}])
    o.add_constraints(sketch, [{"type": "Coincident", "args": [i, 2, (i + 1) % 4, 1]} for i in range(4)])


def box(name):
    """Documento nuovo con parallelepipedo 40x25x10 e piano datum sulla faccia superiore."""
    o.new_document(name)
    body = o.create_body("Blocco")["body"]
    sk = o.create_sketch(body, "XY_Plane")["sketch"]
    rect(sk, 0, 0, 40, 25)
    pad = o.pad(sk, 10, False, False, "Base")["feature"]["name"]
    top = o.create_datum_plane(body, "XY_Plane", 10, 0, 0, "Sopra")["plane"]
    return body, pad, top


def circle_sketch(body, plane, centers, r):
    s = o.create_sketch(body, plane)["sketch"]
    o.add_geometry(s, [{"type": "circle", "center": list(c), "r": r} for c in centers])
    return s


def tip_name():
    b = [x for x in App.ActiveDocument.Objects if x.TypeId == "PartDesign::Body"][0]
    return b.Tip.Name if b.Tip else None


def hole_centers(z=10, r=2):
    """Centri (x, y) dei bordi circolari dei fori sulla faccia superiore, ordinati."""
    e = o.find_edges({"type": "circle", "axis": "z", "z": z, "radius": r}, None)["edges"]
    return sorted([round(c["center"][0], 3), round(c["center"][1], 3)] for c in e)


def run_features():
    print("\n--- Feature (fase 4)")
    # rivoluzione e gola
    o.new_document("R")
    body = o.create_body("Albero")["body"]
    sk = o.create_sketch(body, "XZ_Plane")["sketch"]
    rect(sk, 0, 0, 10, 20)
    rv = o.revolve(sk, "sketch_v", 360, False, False, "Cilindro")
    check("revolve valido", rv["ok"], rv)
    check("revolve: cilindro r10 h20", near(volume(rv["feature"]["name"]), PI * 100 * 20), rv)
    gs = o.create_sketch(body, "XZ_Plane")["sketch"]
    rect(gs, 8, 8, 2, 4)
    gr = o.groove(gs, "sketch_v", 360, False, False, "Gola")
    check("groove: gola 8..10 x 4", near(volume(gr["feature"]["name"]), PI * 100 * 20 - PI * 36 * 4), gr)
    expect_error("revolve con asse non valido", lambda: o.revolve(sk, "W"), "ValueError")

    # find_edges e raccordo collegato a parametro
    body, pad, top = box("F")
    v = o.find_edges({"parallel_to": "z"}, None)
    check("find_edges: 4 spigoli verticali", v["count"] == 4, v)
    t = o.find_edges({"type": "line", "z": 10}, None)
    check("find_edges: 4 spigoli superiori", t["count"] == 4, t)
    check("find_edges: 12 spigoli totali", v["total_edges"] == 12, v["total_edges"])
    names = [e["name"] for e in v["edges"]]
    fl = o.fillet(names, 3, "Raccordo", None)
    fname = fl["feature"]["name"]
    check("fillet r=3 sui verticali", near(volume(fname), 10000 - 40 * (9 - PI * 9 / 4)), fl)
    check("fillet: params con raggio", fl["feature"]["params"].get("Radius") == 3.0, fl["feature"])
    o.set_parameter("r_racc", 3, "mm", "raggio raccordi")
    o.link_to_parameter(fname, "Radius", "r_racc")
    o.set_parameter("r_racc", 2, "mm", None)
    check("fillet collegato a parametro: r=2", near(volume(fname), 10000 - 40 * (4 - PI)), volume(fname))
    expect_error("fillet su spigolo inesistente", lambda: o.fillet(["Edge999"], 1), "ValueError")

    # smussi
    body, pad, top = box("C1")
    names = [e["name"] for e in o.find_edges({"parallel_to": "z"}, None)["edges"]]
    ch = o.chamfer(names, 2, None, None, "Smusso", None)
    check("chamfer 2 mm sui verticali", near(volume(ch["feature"]["name"]), 10000 - 4 * 2 * 10), ch)
    body, pad, top = box("C2")
    names = [e["name"] for e in o.find_edges({"parallel_to": "z"}, None)["edges"]]
    ch = o.chamfer(names, 2, 3, None, "Smusso2", None)
    check("chamfer 2 x 3 mm", near(volume(ch["feature"]["name"]), 10000 - 4 * 3 * 10), ch)
    expect_error("chamfer con size2 e angle", lambda: o.chamfer(names, 1, 2, 45), "ValueError")

    # fori
    body, pad, top = box("H1")
    hs = circle_sketch(body, top, [(20, 12.5)], 3)
    h = o.hole(hs, 6, None, None, True, None, None, None, None, False, "Foro")
    check("hole d6 passante", near(volume(h["feature"]["name"]), 10000 - PI * 9 * 10), h)
    body, pad, top = box("H2")
    hs = circle_sketch(body, top, [(20, 12.5)], 3)
    h = o.hole(hs, 6, None, None, True, "counterbore", 10, 3, None, False, "Lamato")
    check("hole lamato d6 / d10x3",
          near(volume(h["feature"]["name"]), 10000 - (PI * 25 * 3 + PI * 9 * 7)), h)
    body, pad, top = box("H3")
    hs = circle_sketch(body, top, [(10, 12.5), (30, 12.5)], 3)
    h = o.hole(hs, None, "M6x1.0", 8, False, None, None, None, None, False, "M6")
    d = h["feature"]["params"].get("Diameter", 0)
    check("hole M6: diametro di preforatura ~5", h["ok"] and 4.9 <= d <= 5.1, h)
    check("hole M6: due fori ciechi da 8", near(volume(h["feature"]["name"]), 10000 - 2 * PI * (d / 2) ** 2 * 8, 0.05), h)
    check("hole M6: ThreadSize registrata", h["feature"]["params"].get("ThreadSize") == "M6x1.0", h["feature"])
    expect_error("hole con diametro e thread", lambda: o.hole(hs, 6, "M6x1.0", 8), "ValueError")
    expect_error("hole M6 senza passo", lambda: o.hole(hs, None, "M6", 8), "ValueError")

    # pattern lineare
    body, pad, top = box("L1")
    ps = circle_sketch(body, top, [(5, 12.5)], 2)
    pk = o.pocket(ps, None, "through_all", False, False, "Foro")["feature"]["name"]
    lp = o.linear_pattern([pk], "X", 3, None, 10, None, 1, None, None, "Fila")
    check("linear_pattern 3 fori passo 10", near(volume(lp["feature"]["name"]), 10000 - 3 * PI * 4 * 10), lp)
    check("linear_pattern diventa il Tip", tip_name() == lp["feature"]["name"], tip_name())
    check("linear_pattern: 3 fori visti da find_edges", hole_centers() == [[5, 12.5], [15, 12.5], [25, 12.5]],
          hole_centers())
    # diagnostica: sola direzione Y
    body, pad, top = box("LY")
    ps = circle_sketch(body, top, [(20, 6)], 2)
    pk = o.pocket(ps, None, "through_all", False, False, "Foro")["feature"]["name"]
    lp = o.linear_pattern([pk], "Y", 2, None, 12, None, 1, None, None, "Colonna")
    check("linear_pattern lungo Y: fori a y=6 e y=18", hole_centers() == [[20, 6], [20, 18]],
          {"centri": hole_centers(), "volume": volume(lp["feature"]["name"])})
    body, pad, top = box("L2")
    ps = circle_sketch(body, top, [(5, 6)], 2)
    pk = o.pocket(ps, None, "through_all", False, False, "Foro")["feature"]["name"]
    lp = o.linear_pattern([pk], "X", 3, 20, None, "Y", 2, None, 12, "Griglia")
    check("linear_pattern 3x2 (estensione 20, passo 12)",
          near(volume(lp["feature"]["name"]), 10000 - 6 * PI * 4 * 10),
          {"centri": hole_centers(), "volume": volume(lp["feature"]["name"]),
           "params": lp["feature"]["params"]})
    expect_error("linear_pattern con length e spacing",
                 lambda: o.linear_pattern([pk], "X", 3, 20, 10), "ValueError")

    # pattern polare
    o.new_document("P2")
    body = o.create_body("Flangia")["body"]
    fs = circle_sketch(body, "XY_Plane", [(0, 0)], 20)
    o.pad(fs, 5, False, False, "Disco")
    top = o.create_datum_plane(body, "XY_Plane", 5, 0, 0, "Sopra")["plane"]
    ps = circle_sketch(body, top, [(12, 0)], 2)
    pk = o.pocket(ps, None, "through_all", False, False, "Foro")["feature"]["name"]
    pp = o.polar_pattern([pk], "Z", 6, 360, "Corona")
    check("polar_pattern 6 fori", near(volume(pp["feature"]["name"]), PI * 400 * 5 - 6 * PI * 4 * 5), pp)
    check("polar_pattern diventa il Tip", tip_name() == pp["feature"]["name"], tip_name())

    # specchiatura
    body, pad, top = box("M1")
    mid = o.create_datum_plane(body, "YZ_Plane", 20, 0, 0, "Mezzeria")["plane"]
    ps = circle_sketch(body, top, [(10, 12.5)], 2)
    pk = o.pocket(ps, None, "through_all", False, False, "Foro")["feature"]["name"]
    mr = o.mirror([pk], mid, "Specchio")
    check("mirror su piano datum x=20", near(volume(mr["feature"]["name"]), 10000 - 2 * PI * 4 * 10), mr)
    after = o.find_edges({"type": "circle", "axis": "z", "z": 10, "radius": 2}, None)
    check("dopo mirror: 2 bordi di foro sopra", after["count"] == 2, after)


def run_plan():
    print("\n--- Piano (fase 3)")
    o.new_document("PL")
    pl = o.update_plan("blocco forato", [
        {"id": "1", "title": "Blocco 40x25x10"},
        {"id": "2", "title": "Foro passante r=3"},
        {"id": "3", "title": "Raccordi verticali r=2"}])
    check("update_plan crea 3 passi", pl["plan"]["counts"]["planned"] == 3, pl)

    o.set_step_status("1", "in_progress")
    body = o.create_body("Blocco")["body"]
    sk = o.create_sketch(body, "XY_Plane")["sketch"]
    rect(sk, 0, 0, 40, 25)
    pad = o.pad(sk, 10, False, False, "Base")["feature"]["name"]
    o.set_step_status("1", "done", [body, sk, pad])
    check("cronologia numerata", App.ActiveDocument.UndoNames[0].startswith("Claude#"),
          App.ActiveDocument.UndoNames[:3])

    o.set_step_status("2", "in_progress")
    top = o.create_datum_plane(body, "XY_Plane", 10, 0, 0, "Sopra")["plane"]
    hs = circle_sketch(body, top, [(20, 12.5)], 3)
    pk = o.pocket(hs, None, "through_all", False, False, "Foro")["feature"]["name"]
    o.set_step_status("2", "done", [top, hs, pk])

    o.set_step_status("3", "in_progress")
    names = [e["name"] for e in o.find_edges({"parallel_to": "z"}, None)["edges"]]
    fl = o.fillet(names, 2, "Raccordi", None)["feature"]["name"]
    o.set_step_status("3", "done", [fl])
    st = o.get_plan()["plan"]
    check("tre passi eseguiti", st["counts"]["done"] == 3, st["counts"])

    # l'undo non deve toccare il piano (Meta fuori dalle transazioni)
    o.undo(1)
    s3 = [s for s in o.get_plan()["plan"]["steps"] if s["id"] == "3"][0]
    check("undo toglie il raccordo", App.ActiveDocument.getObject(fl) is None)
    check("undo non riporta indietro il piano", s3["status"] == "done" and fl in s3["missing_objects"], s3)
    o.set_step_status("3", "planned", [])

    # modifica manuale in mezzo: rollback rifiutato, poi forzato
    d = App.ActiveDocument
    d.openTransaction("Modifica manuale")
    d.getObject(pad).Length = 12
    d.commitTransaction()
    d.recompute()
    expect_error("rollback rifiutato con modifica manuale", lambda: o.rollback_to_step("2", False),
                 "PermissionError")
    rb = o.rollback_to_step("2", True)
    check("rollback forzato: foro e piano datum spariti",
          d.getObject(pk) is None and d.getObject(top) is None, rb)
    check("rollback: annullata anche la modifica manuale", near(volume(pad), 10000), volume(pad))
    stt = {s["id"]: s["status"] for s in rb["plan"]["steps"]}
    check("rollback: passo 1 eseguito, 2 e 3 pianificati",
          stt == {"1": "done", "2": "planned", "3": "planned"}, stt)
    # ripristino subito dopo l'annullamento
    ok, info = o.can_restore()
    check("dopo annullamento: ripristino disponibile", ok, info)
    rs = o.restore_rolled_back_steps()
    stt = {s["id"]: s["status"] for s in rs["plan"]["steps"]}
    check("ripristino: foro e piano datum tornati", d.getObject(pk) is not None and d.getObject(top) is not None,
          rs["redone"])
    check("ripristino: anche la modifica manuale", near(d.getObject(pad).Length.Value, 12), d.getObject(pad).Length)
    check("ripristino: passo 2 di nuovo eseguito", stt.get("2") == "done", stt)
    check("ripristino: non ripetibile", o.can_restore()[0] is False)
    o.rollback_to_step("2", True)
    o.create_datum_plane(body, "XY_Plane", 30, 0, 0, "Nuovo")
    ok, why = o.can_restore()
    check("nuova operazione dopo l'annullamento: ripristino disattivato", not ok, why)
    expect_error("ripristino rifiutato", lambda: o.restore_rolled_back_steps(), "RuntimeError")
    expect_error("rollback di passo mai avviato", lambda: o.rollback_to_step("3"), "ValueError")
    expect_error("update_plan senza passo eseguito",
                 lambda: o.update_plan("x", [{"id": "2", "title": "Foro passante r=3"}]), "PermissionError")

    # persistenza nel file
    path = o.save_document("prove/piano.FCStd", False)["path"]
    App.closeDocument(App.ActiveDocument.Name)
    doc = App.openDocument(path)
    App.setActiveDocument(doc.Name)
    gp = o.get_plan()["plan"]
    check("dopo riapertura: piano presente",
          gp and gp["title"] == "blocco forato" and gp["steps"][0]["status"] == "done", gp)
    expect_error("dopo riapertura: rollback senza cronologia", lambda: o.rollback_to_step("1"), "RuntimeError")
    # nuove operazioni dopo la riapertura: il passo vecchio resta non annullabile,
    # quello nuovo si annulla senza toccare il resto
    steps = [{"id": s["id"], "title": s["title"]} for s in gp["steps"]] + [{"id": "4", "title": "Piano extra"}]
    o.update_plan(gp["title"], steps)
    o.set_step_status("4", "in_progress")
    body = [x for x in App.ActiveDocument.Objects if x.TypeId == "PartDesign::Body"][0].Name
    extra = o.create_datum_plane(body, "XY_Plane", 20, 0, 0, "Extra")["plane"]
    o.set_step_status("4", "done", [extra])
    expect_error("dopo riapertura e nuove operazioni: passo vecchio rifiutato",
                 lambda: o.rollback_to_step("1"), "RuntimeError")
    rb = o.rollback_to_step("4", False)
    check("dopo riapertura: passo nuovo annullato da solo",
          App.ActiveDocument.getObject(extra) is None and len(rb["undone"]) == 1, rb["undone"])


def run_plan_080():
    print("\n--- Fasi del piano e registro delle operazioni (0.8.0)")
    o.new_document("PH")
    d = App.ActiveDocument
    body = o.create_body("Blocco")["body"]
    gp = o.get_plan()
    check("senza piano: operazione registrata fuori piano",
          gp["plan"] is None and gp["out_of_plan_count"] == 1 and gp["log"][-1]["step"] is None, gp)
    rev0 = o.plan_revision()
    pl = o.update_plan("blocco", [{"id": "1", "title": "Blocco 40x25x10"},
                                  {"id": "2", "title": "Raccordi"}])
    check("primo piano: fase 1, registro della fase vuoto",
          pl["plan"]["phase"] == 1 and o.get_plan()["out_of_plan_count"] == 0, pl)
    o.set_step_status("1", "in_progress")
    sk = o.create_sketch(body, "XY_Plane")["sketch"]
    rect(sk, 0, 0, 40, 25)
    pad = o.pad(sk, 10, False, False, "Base")["feature"]["name"]
    o.set_step_status("1", "done", [sk, pad])
    lg = o.get_plan(50)["log"]
    check("operazioni del passo registrate con il passo",
          len(lg) >= 3 and all(e["step"] == "1" and e["outcome"] == "ok" for e in lg), lg)
    check("revisione del pannello cambia con il registro", o.plan_revision() != rev0)
    undo_before = list(d.UndoNames)
    names = [e["name"] for e in o.find_edges({"parallel_to": "z"}, None)["edges"]]
    expect_error("raccordo troppo grande annullato", lambda: o.fillet(names, 30, "Troppo", None), "ModelError")
    gp = o.get_plan()
    last = gp["log"][-1]
    check("operazione annullata registrata fuori piano con il messaggio",
          last["outcome"] == "annullata" and last["step"] is None and "annullata" in (last["message"] or "")
          and gp["out_of_plan_count"] == 1, last)
    check("il registro non tocca la cronologia di undo", list(d.UndoNames) == undo_before,
          (d.UndoNames[:3], undo_before[:3]))
    o.set_step_status("2", "in_progress")
    fl = o.fillet(names, 2, "Raccordi", None)["feature"]["name"]
    o.set_step_status("2", "done", [fl])
    o.undo(1)
    check("annulla registrato", o.get_plan()["log"][-1]["label"].startswith("annulla: "), o.get_plan()["log"][-1])
    o.set_step_status("2", "skipped")
    # piano concluso: un piano nuovo che non conserva i passi apre da solo la fase 2
    r = o.update_plan("smussi", [{"id": "1", "title": "Smusso spigolo"}])
    check("piano concluso: fase nuova automatica",
          r["plan"]["phase"] == 2 and r.get("new_phase", {}).get("auto") is True, r)
    gp = o.get_plan()
    check("fase precedente archiviata", len(gp["history"]) == 1 and gp["history"][0]["title"] == "blocco"
          and gp["history"][0]["counts"]["done"] == 1, gp["history"])
    check("fase nuova: registro della fase vuoto", gp["log"] == [] and gp["out_of_plan_count"] == 0, gp["log"])
    # piano non concluso: rifiuto con l'indicazione di new_phase
    o.set_step_status("1", "in_progress")
    try:
        o.update_plan("altro", [{"id": "1", "title": "Diverso"}])
        check("piano non concluso: rifiuto", False, "nessun errore")
    except PermissionError as e:
        check("piano non concluso: rifiuto che suggerisce new_phase", "new_phase" in str(e), str(e))
    ed = o.find_edges({"parallel_to": "z"}, None)["edges"][0]["name"]
    ch = o.chamfer([ed], 1, None, None, "Smusso")["feature"]["name"]
    o.set_step_status("1", "done", [ch])
    r = o.update_plan("fori", [{"id": "1", "title": "Piano extra"}], True)
    check("new_phase esplicito: fase 3", r["plan"]["phase"] == 3 and r["new_phase"]["auto"] is False, r)
    o.set_step_status("1", "in_progress")
    ex = o.create_datum_plane(body, "XY_Plane", 20, 0, 0, "Extra")["plane"]
    o.set_step_status("1", "done", [ex])
    rb = o.rollback_to_step("1", False)
    check("annullamento dei passi nella fase nuova",
          d.getObject(ex) is None and d.getObject(ch) is not None and len(rb["undone"]) == 1, rb["undone"])
    check("annullamento registrato tra le altre operazioni",
          o.get_plan()["log"][-1]["label"].startswith("annulla dal passo 1"), o.get_plan()["log"][-1])
    # persistenza
    path = o.save_document("prove/fasi.FCStd", False)["path"]
    App.closeDocument(d.Name)
    doc = App.openDocument(path)
    App.setActiveDocument(doc.Name)
    gp = o.get_plan(100)
    check("dopo riapertura: fase, fasi precedenti e registro presenti",
          gp["plan"]["phase"] == 3 and len(gp["history"]) == 2
          and gp["log"][-1]["label"].startswith("salva come"), (gp["plan"]["phase"], gp["history"], gp["log"][-2:]))
    # limite del registro
    for i in range(LOG_EXTRA):
        o._log_action(doc, f"prova {i}", "ok")
    lg = o._load_log(doc)
    check("registro limitato alle ultime voci", len(lg["entries"]) == o.LOG_MAX and lg["entries"][-1]["n"] == lg["n"],
          (len(lg["entries"]), lg["n"]))
    # piano scritto da una versione precedente (senza fase e senza inizio del registro)
    import json as _json
    meta = dict(doc.Meta)
    meta[o.PLAN_KEY] = _json.dumps({"title": "vecchio", "rev": 4,
                                     "steps": [{"id": "1", "title": "x", "status": "done", "objects": [],
                                                "note": None, "session": None, "first_seq": None}]})
    meta.pop(o.HISTORY_KEY, None)
    doc.Meta = meta
    gp = o.get_plan()
    check("piano di una versione precedente letto come fase 1", gp["plan"]["phase"] == 1, gp["plan"])
    r = o.update_plan("nuovo", [{"id": "1", "title": "y"}])
    check("piano di una versione precedente: fase nuova automatica", r["plan"]["phase"] == 2, r["plan"])


LOG_EXTRA = 210


def run_try_081():
    print("\n--- Requisiti come relazioni: prova dei parametri (0.8.1)")
    o.new_document("TR")
    d = App.ActiveDocument
    body = o.create_body("Piastra")["body"]
    sk = o.create_sketch(body, "XY_Plane")["sketch"]
    pts = [(-60, -40), (60, -40), (60, 40), (-60, 40)]
    o.add_geometry(sk, [{"type": "line", "p1": list(pts[i]), "p2": list(pts[(i + 1) % 4])} for i in range(4)])
    o.add_constraints(sk, [{"type": "Coincident", "args": [i, 2, (i + 1) % 4, 1]} for i in range(4)]
                      + [{"type": "Horizontal", "args": [0]}, {"type": "Horizontal", "args": [2]},
                         {"type": "Vertical", "args": [1]}, {"type": "Vertical", "args": [3]},
                         {"type": "Symmetric", "args": [0, 1, 1, 2, -1, 1]},
                         {"type": "DistanceX", "args": [0, 1, 0, 2], "value": 120, "name": "lunghezza"},
                         {"type": "DistanceY", "args": [1, 1, 1, 2], "value": 80, "name": "larghezza"}])
    o.promote_to_parameters(sk)
    pad = o.pad(sk, 15, False, False, "Base")["feature"]["name"]
    hs = o.create_sketch(body, "XY_Plane")["sketch"]
    o.add_geometry(hs, [{"type": "circle", "center": [-50, -30], "r": 4}])
    o.add_constraints(hs, [{"type": "Diameter", "args": [0], "value": 8, "name": "d_foro"},
                           {"type": "DistanceX", "args": [0, 3, -1, 1], "value": 50, "name": "foro_x"},
                           {"type": "DistanceY", "args": [0, 3, -1, 1], "value": 30, "name": "foro_y"}])
    check("schizzo del foro completamente vincolato", o.sketch_status(hs)["fully_constrained"])
    o.promote_to_parameters(hs)
    foro = o.pocket(hs, None, "through_all", False, True, "Foro")["feature"]["name"]
    pat = o.linear_pattern([foro], "X", 2, 100, None, "Y", 2, 60, None, "Schiera")["feature"]["name"]
    vol = volume(body)
    m = o._measure(d)[body]
    check("4 fori trovati a 10 mm dai bordi", len(m["holes"]) == 4
          and all(near(h["min_edge_distance"], 10) and near(h["diameter"], 8) for h in m["holes"]), m["holes"])
    undo_before = list(d.UndoNames)
    r = o.try_parameters({"lunghezza": 140})
    trial = r["trial"][body]
    dists = sorted(min(h["edge_distance"]["x-"], h["edge_distance"]["x+"]) for h in trial["holes"])
    check("prova: piastra 140, fori a 20 mm dai lati corti (requisito non collegato)",
          near(trial["size"][0], 140) and dists == [20, 20, 20, 20] and r["restored"], (trial["size"], dists))
    p = {x["name"]: x["value"] for x in o.get_parameters()["parameters"]}
    check("prova: modello, parametro e cronologia invariati",
          near(volume(body), vol) and near(p["lunghezza"], 120) and list(d.UndoNames) == undo_before,
          (volume(body), p["lunghezza"], d.UndoNames[:2]))
    check("prova registrata nel registro", o.get_plan()["log"][-1]["outcome"] == "prova", o.get_plan()["log"][-1])
    # requisito scritto come relazione
    r1 = o.link_to_parameter(hs, "foro_x", "lunghezza/2 - 10 mm")
    check("collegamento: foro_x non piu' usato", r1.get("now_unused") == ["foro_x"], r1)
    o.link_to_parameter(hs, "foro_y", "larghezza/2 - 10 mm")
    o.link_to_parameter(pat, "Length", "lunghezza - 20 mm")
    o.link_to_parameter(pat, "Length2", "larghezza - 20 mm")
    un = o.get_parameters()["unused"]
    check("get_parameters: parametri inutilizzati", sorted(un) == ["foro_x", "foro_y"], un)
    r = o.try_parameters({"lunghezza": 140, "larghezza": 100})
    trial = r["trial"][body]
    check("prova dopo i collegamenti: fori a 10 mm dai bordi con 140 x 100",
          len(trial["holes"]) == 4 and all(near(h["min_edge_distance"], 10) for h in trial["holes"])
          and near(trial["size"][1], 100) and r["restored"], trial["holes"])
    r = o.try_parameters({"lunghezza": 15})
    check("prova non valida: errori riportati, modello ripristinato",
          r["ok"] is False and r.get("errors") and r["restored"] and near(volume(body), vol),
          (r.get("errors"), r["restored"]))
    expect_error("prova di un parametro inesistente", lambda: o.try_parameters({"nessuno": 1}), "KeyError")


def run_features_090():
    print("\n--- Feature avanzate: svuotamento, sformo, loft, sweep, elica (0.9.0)")
    import math

    def block():
        o.new_document("F9")
        b = o.create_body("Blocco")["body"]
        sk = o.create_sketch(b, "XY_Plane")["sketch"]
        rect(sk, 0, 0, 40, 25)
        o.pad(sk, 10, False, False, "Base")
        return b

    b = block()
    top = [f["name"] for f in o.find_faces({"normal": "+z"}, b)["faces"]]
    r = o.thickness(top, 2, True, "arc", "Guscio", None)
    bb = App.ActiveDocument.getObject(b).Shape.BoundBox
    check("svuotamento verso l'interno: pareti 2, ingombro invariato",
          r["ok"] and near(volume(b), 3952) and near(bb.XLength, 40) and near(bb.ZLength, 10), (volume(b), bb))
    feats = o.get_state()["bodies"][0]["features"]
    check("svuotamento in get_state: spessore e facce aperte",
          any(x["type"] == "PartDesign::Thickness" and x.get("params", {}).get("Value") == 2 for x in feats),
          [x for x in feats if x["type"] == "PartDesign::Thickness"])
    o.undo(1)
    expect_error("svuotamento impossibile annullato", lambda: o.thickness(top, 20, True), "ModelError")
    check("dopo l'annullamento il blocco e' intatto", near(volume(b), 10000), volume(b))
    expect_error("svuotamento con faccia inesistente", lambda: o.thickness(["Face99"], 2), "ValueError")
    r = o.thickness(top, 2, False, "intersection")
    check("svuotamento verso l'esterno: ingombro +2 per lato",
          near(App.ActiveDocument.getObject(b).Shape.BoundBox.XLength, 44) and near(volume(b), 5312), volume(b))

    b = block()
    faces = o.find_faces({}, b)["faces"]
    sides = [x["name"] for x in faces if x["type"] == "plane" and abs(x["normal"][2]) < 1e-6]
    bottom = [x["name"] for x in faces if x["type"] == "plane" and x["normal"][2] < -0.5][0]
    r = o.draft(sides, 3, "XY_Plane", False, "Sformo", None)
    check("sformo 3 gradi verso l'interno", r["ok"] and near(volume(b), 9663.01, 0.05), volume(b))
    o.undo(1)
    r = o.draft(sides, 3, bottom, True)
    check("sformo con faccia neutra e verso esterno", r["ok"] and near(volume(b), 10344.31, 0.05), volume(b))
    expect_error("sformo con angolo non valido", lambda: o.draft(sides, 95), "ValueError")

    o.new_document("LO")
    b = o.create_body("Raccordo")["body"]
    s1 = o.create_sketch(b, "XY_Plane")["sketch"]
    rect(s1, -20, -10, 40, 20)
    s2 = o.create_sketch(b, "XY_Plane", 30)["sketch"]
    o.add_geometry(s2, [{"type": "circle", "center": [0, 0], "r": 8}])
    r = o.loft([s1, s2], False, False, False, "Transizione")
    check("loft rettangolo-cerchio", r["ok"] and near(volume(b), 14139.08, 0.05)
          and not App.ActiveDocument.getObject(s1).Visibility, volume(b))
    expect_error("loft con un solo sketch", lambda: o.loft([s1]), "ValueError")
    o.new_document("LS")
    b = o.create_body("Blocco")["body"]
    s0 = o.create_sketch(b, "XY_Plane")["sketch"]
    rect(s0, -30, -20, 60, 40)
    o.pad(s0, 30)
    s1 = o.create_sketch(b, "XY_Plane")["sketch"]
    rect(s1, -20, -10, 40, 20)
    s2 = o.create_sketch(b, "XY_Plane", 30)["sketch"]
    o.add_geometry(s2, [{"type": "circle", "center": [0, 0], "r": 8}])
    r = o.loft([s1, s2], subtractive=True)
    check("loft sottrattivo", r["ok"] and near(volume(b), 72000 - 14139.08, 0.05), volume(b))

    o.new_document("SW")
    b = o.create_body("Tubo")["body"]
    sp = o.create_sketch(b, "XZ_Plane")["sketch"]
    o.add_geometry(sp, [{"type": "line", "p1": [0, 0], "p2": [0, 40]},
                        {"type": "arc", "center": [15, 40], "r": 15, "start_deg": 90, "end_deg": 180},
                        {"type": "line", "p1": [15, 55], "p2": [50, 55]}])
    pr = o.create_sketch(b, "XY_Plane")["sketch"]
    o.add_geometry(pr, [{"type": "circle", "center": [0, 0], "r": 4}])
    L = 40 + math.pi * 15 / 2 + 35
    r = o.sweep(pr, sp, None, "standard", "transformed", False, "Tubo_piegato")
    check("sweep lungo un percorso con curva", r["ok"] and near(volume(b), round(math.pi * 16 * L, 2), 0.05),
          (volume(b), math.pi * 16 * L))
    expect_error("sweep con modo non valido", lambda: o.sweep(pr, sp, None, "spirale"), "ValueError")

    o.new_document("HX")
    b = o.create_body("Molla")["body"]
    hp = o.create_sketch(b, "XZ_Plane")["sketch"]
    o.add_geometry(hp, [{"type": "circle", "center": [10, 0], "r": 1}])
    r = o.helix(hp, "sketch_v", 5, 30, None, False, False, "Molla")
    check("elica passo 5 altezza 30: 6 giri", r["ok"] and r["turns"] == 6
          and near(volume(b), round(math.pi * 1 * 2 * math.pi * 10 * 6, 2), 0.1), (r.get("turns"), volume(b)))
    o.undo(1)
    expect_error("elica con spire compenetrate rifiutata", lambda: o.helix(hp, "Z", 1.5, 30), "ValueError")
    expect_error("elica con tre grandezze", lambda: o.helix(hp, "Z", 5, 30, 6), "ValueError")
    r = o.helix(hp, "Z", None, 30, 6, True)
    check("elica altezza e giri, sinistrorsa, asse Z", r["ok"] and r["pitch_mm"] == 5
          and App.ActiveDocument.getObject(r["feature"]["name"]).LeftHanded, r)

    o.new_document("HS")
    b = o.create_body("Vite")["body"]
    c = o.create_sketch(b, "XY_Plane")["sketch"]
    o.add_geometry(c, [{"type": "circle", "center": [0, 0], "r": 10}])
    o.pad(c, 30)
    v0 = volume(b)
    hp = o.create_sketch(b, "XZ_Plane")["sketch"]
    o.add_geometry(hp, [{"type": "circle", "center": [10, 15], "r": 1}])
    r = o.helix(hp, "sketch_v", 5, None, 3, False, True, "Scanalatura")
    check("elica sottrattiva: scanalatura sul cilindro", r["ok"] and volume(b) < v0 - 50, (v0, volume(b)))

    # parametri sulle feature nuove
    b = block()
    top = [f["name"] for f in o.find_faces({"normal": "+z"}, b)["faces"]]
    th = o.thickness(top, 2)["feature"]["name"]
    o.set_parameter("parete", 2)
    o.link_to_parameter(th, "Value", "parete")
    o.set_parameter("parete", 3)
    check("spessore del guscio collegato a un parametro", near(volume(b), 10000 - 34 * 19 * 7), volume(b))


def run_text_091():
    print("\n--- Testo sul 3D (0.9.1)")
    o.new_document("TX")
    d = App.ActiveDocument
    b = o.create_body("Targa")["body"]
    sk = o.create_sketch(b, "XY_Plane")["sketch"]
    rect(sk, 0, 0, 80, 30)
    o.pad(sk, 5, False, False, "Base")
    v0 = volume(b)
    r = o.add_text("ABC 123", "XY_Plane", 40, 15, 5, 8, 1, label="Scritta")
    ss = d.getObject(r["text"]["shapestring"])
    bb = ss.Shape.BoundBox
    check("rilievo sulla faccia superiore: materiale aggiunto, feature valida",
          r["ok"] and r["volume_change_mm3"] > 50 and near(volume(b), v0 + r["volume_change_mm3"], 0.01), r)
    check("testo centrato sul punto indicato, sulla quota della faccia",
          near((bb.XMin + bb.XMax) / 2, 40) and near((bb.YMin + bb.YMax) / 2, 15) and near(bb.ZMin, 5), bb)
    check("dimensioni del testo riportate, ShapeString nascosto",
          near(r["text"]["height_mm"], 8, 0.1) and r["text"]["width_mm"] > 20 and not ss.Visibility, r["text"])
    v1 = volume(b)
    r = o.add_text("ENG", "XY_Plane", 15, 8, 5, 4, 0.5, "engrave")
    check("incisione sulla faccia superiore: materiale tolto", r["ok"] and r["volume_change_mm3"] < 0
          and near(volume(b), v1 + r["volume_change_mm3"], 0.01), r)
    n_ss = len([x for x in d.Objects if "String" in x.PropertiesList])
    v2 = volume(b)
    expect_error("testo sul piano rivolto verso il pezzo: rifiutato",
                 lambda: o.add_text("X", "XY_Plane", 40, 15, 0, 8, 1), "ValueError")
    check("dopo il rifiuto nessun oggetto rimasto e volume invariato",
          len([x for x in d.Objects if "String" in x.PropertiesList]) == n_ss and near(volume(b), v2))
    r = o.add_text("SOTTO", "XY_Plane", 40, 15, 0, 8, 1, mirror=True)
    check("testo specchiato sotto il pezzo: rilievo verso il basso",
          r["ok"] and r["volume_change_mm3"] > 0 and near(d.getObject(r["feature"]["name"]).Shape.BoundBox.ZMin, -1), r)
    r = o.add_text("FRONTE", "XZ_Plane", 40, 2.5, 0, 3, 0.5)
    check("testo sulla parete frontale (XZ_Plane)", r["ok"] and r["volume_change_mm3"] > 0
          and near(d.getObject(b).Shape.BoundBox.YMin, -0.5), r)
    r = o.add_text("TROPPO GRANDE", "XY_Plane", 40, 15, 5, 20, 1)
    check("testo che esce dal pezzo: avviso", "warning" in r, r)
    o.undo(1)
    check("undo toglie testo e ShapeString", len([x for x in d.Objects if "String" in x.PropertiesList]) == n_ss + 2)
    expect_error("testo vuoto", lambda: o.add_text("  "), "ValueError")
    expect_error("font inesistente", lambda: o.add_text("F", font="nonesiste"), "FileNotFoundError")
    expect_error("testo su una faccia invece che su un piano", lambda: o.add_text("F", "Pad"), "ValueError")
    r = o.add_text("F", "XY_Plane", 72, 25, 5, 3, 0.3, font="osifont-lgpl3fe")
    check("font indicato per nome", r["ok"] and r["text"]["font"] == "osifont-lgpl3fe.ttf", r["text"])
    # modifica
    first = [x for x in d.Objects if x.Label == "Scritta"][0].Name
    r = o.edit_text(first, "XYZ", 6)
    check("edit_text: testo e altezza cambiati", r["ok"] and r["text"]["string"] == "XYZ"
          and near(r["text"]["height_mm"], 6, 0.1), r["text"])
    r = o.edit_text(first, None, None, None, 20, None)
    sb = d.getObject(r["text"]["shapestring"]).Shape.BoundBox
    check("edit_text: posizione cambiata, quota invariata", near((sb.XMin + sb.XMax) / 2, 20) and near(sb.ZMin, 5), sb)
    o.set_parameter("h_testo", 6)
    o.link_to_parameter(r["text"]["shapestring"], "Size", "h_testo")
    expect_error("edit_text su altezza collegata", lambda: o.edit_text(first, None, 7), "PermissionError")
    o.set_parameter("h_testo", 4)
    check("altezza del testo dal parametro", near(_text_h(d, first), 4, 0.1), _text_h(d, first))
    st = [x for x in o.get_state()["bodies"][0]["features"] if x.get("text")]
    check("get_state: testi con stringa, altezza e font", any(x["text"]["string"] == "XYZ" for x in st), st)
    # tavola: le lettere non diventano fori
    r = o.create_drawing(b, None, ["Front", "Top"])
    top = {v["kind"]: v for v in r["views"]}["Top"]["name"]
    ad = o.auto_dimension(top)["dimensions"]
    kinds = sorted(q["kind"] for q in ad)
    check("tavola: solo gli ingombri, nessun diametro o raggio sulle lettere",
          kinds == ["extent X", "extent Y"], [(q["kind"], q["value"]) for q in ad])


def _text_h(d, feature):
    f = d.getObject(feature)
    return o._text_extent(f.Profile[0] if isinstance(f.Profile, tuple) else f.Profile)["height_mm"]


def run_assembly_100():
    print("\n--- Assiemi: movimento, limiti, tavola d'assieme (0.10.0)")
    import math
    import claudecad_assembly as ca
    o.new_document("AM")
    doc = App.ActiveDocument
    fl = o.create_body("Flangia")["body"]
    ring(fl, 40, 15, 10, "Disco")
    ru = o.create_body("Ruota")["body"]
    s = o.create_sketch(ru, "XY_Plane")["sketch"]
    o.add_geometry(s, [{"type": "circle", "center": [0, 0], "r": 25},
                       {"type": "circle", "center": [0, 0], "r": 15},
                       {"type": "circle", "center": [20, 0], "r": 2}])
    o.pad(s, 8, False, False, "Corona")
    pin = o.create_body("Perno")["body"]
    s = o.create_sketch(pin, "XY_Plane")["sketch"]
    o.add_geometry(s, [{"type": "circle", "center": [0, 0], "r": 2}])
    o.pad(s, 20, False, False, "Spina")
    a = o.create_assembly("Gruppo")
    asm = doc.getObject(a["assembly"])
    pf, pr, pp = o.add_part(fl), o.add_part(ru), o.add_part(pin)
    o.ground_part("Flangia_1")
    fe = o.find_edges({"type": "circle", "radius": 15, "z": 10}, fl)["edges"][0]["name"]
    re_ = o.find_edges({"type": "circle", "radius": 15, "z": 0}, ru)["edges"][0]["name"]
    rev = o.add_joint("Revolute", "Flangia_1", fe, "Ruota_1", re_, skip_dry_run=True)["joint"]
    he = o.find_edges({"type": "circle", "radius": 2, "z": 8}, ru)["edges"][0]["name"]
    pe = o.find_edges({"type": "circle", "radius": 2, "z": 0}, pin)["edges"][0]["name"]
    fix = o.add_joint("Fixed", "Ruota_1", he, "Perno_1", pe, skip_dry_run=True)["joint"]
    P = doc.getObject(pp["part"])
    j0 = [c for c in o.get_assembly()["joints"] if c["joint"] == rev][0]
    check("get_assembly: posizione del vincolo rotoidale", j0.get("position") == {"angle": 0.0}, j0)
    r = o.drive_joint(rev, 30)
    b = P.Placement.Base
    check("drive_joint 30 gradi: ruota e perno fissato a valle si muovono insieme",
          r["ok"] and r["kept"] and r["moving_parts"] == ["Ruota_1", "Perno_1"]
          and near(r["final_position"], 30) and near(b.x, 20 * math.cos(math.radians(30)), 1e-3)
          and near(b.y, 10, 1e-3), (r, b))
    check("drive_joint: nessun vincolo violato dopo il movimento", o.get_assembly()["violated"] == [])
    o.undo(1)
    check("undo del movimento", near(P.Placement.Base.y, 0, 1e-6) and near(P.Placement.Base.x, 20, 1e-6))
    undo_before = list(doc.UndoNames)
    r = o.drive_joint(rev, 75, keep=False)
    check("drive_joint keep=False: posizione provata e assieme ripristinato",
          r["ok"] and near(r["positions"][0]["position"], 75) and r["restored"] and not r["kept"]
          and near(r["final_position"], 0) and list(doc.UndoNames) == undo_before, r)
    check("prova di movimento nel registro", o.get_plan()["log"][-1]["outcome"] == "prova")
    expect_error("drive_joint su un vincolo Fixed", lambda: o.drive_joint(fix, 10), "ValueError")
    expect_error("drive_joint senza posizione", lambda: o.drive_joint(rev), "ValueError")
    expect_error("vincolo inesistente", lambda: o.drive_joint("Nessuno", 10), "ValueError")
    # limiti
    r = o.set_joint_limits(rev, -30, 60)
    check("set_joint_limits: limiti registrati sul vincolo di FreeCAD",
          r["limits"] == {"min": -30.0, "max": 60.0} and doc.getObject(rev).EnableAngleMax
          and near(doc.getObject(rev).AngleMax.Value, 60), r)
    expect_error("drive_joint oltre il limite", lambda: o.drive_joint(rev, 100), "ValueError")
    expect_error("intervallo oltre il limite", lambda: o.drive_joint(rev, None, 0, 90, 3), "ValueError")
    r = o.drive_joint(rev, 45)
    check("drive_joint entro i limiti", r["ok"] and near(r["final_position"], 45), r)
    o.set_parameter("corsa_max", 40, "deg")
    r = o.set_joint_limits(rev, -30, "corsa_max")
    check("limite collegato a un parametro; posizione fuori limite segnalata",
          r["limits"]["max"] == 40 and "warning" in r, r)
    jr = [c for c in o.get_assembly()["joints"] if c["joint"] == rev][0]
    check("get_assembly: limiti e fuori limite", jr.get("limits") and jr.get("outside_limits") is True, jr)
    r = o.set_joint_limits(rev)
    check("limiti tolti", r["limits"] is None and not doc.getObject(rev).EnableAngleMin, r)
    expect_error("limiti con min >= max", lambda: o.set_joint_limits(rev, 50, 10), "ValueError")
    o.drive_joint(rev, 0)

    # corsa con collisione: manicotto su un'asta con collare
    o.new_document("AC")
    doc = App.ActiveDocument
    rod = o.create_body("Asta")["body"]
    s = o.create_sketch(rod, "XY_Plane")["sketch"]
    o.add_geometry(s, [{"type": "circle", "center": [0, 0], "r": 5}])
    o.pad(s, 100, False, False, "Stelo")
    s = o.create_sketch(rod, "XY_Plane", 80)["sketch"]
    o.add_geometry(s, [{"type": "circle", "center": [0, 0], "r": 12}])
    o.pad(s, 10, False, False, "Collare")
    sl = o.create_body("Manicotto")["body"]
    ring(sl, 10, 5, 20, "Tubo")
    o.create_assembly("Guida")
    o.add_part(rod)
    ps = o.add_part(sl)
    o.ground_part("Asta_1")
    e1 = o.find_edges({"type": "circle", "radius": 5, "z": 0}, rod)["edges"][0]["name"]
    e2 = o.find_edges({"type": "circle", "radius": 5, "z": 0}, sl)["edges"][0]["name"]
    sld = o.add_joint("Slider", "Asta_1", e1, "Manicotto_1", e2, skip_dry_run=True)["joint"]
    S = doc.getObject(ps["part"])
    r = o.drive_joint(sld, None, 0, 80, 8)
    fc = r.get("first_collision") or {}
    check("corsa 0..80: prima collisione al passo 70, contatto affinato a 60",
          fc.get("target") == 70 and near(fc.get("contact_at"), 60, 0.1)
          and fc["collisions"][0]["part_a"] == "Manicotto_1", fc)
    check("corsa: tratto libero 0..60, 9 posizioni, assieme tornato alla partenza",
          near(r["free_range"][1], 60, 0.1) and len(r["positions"]) == 9 and r["restored"]
          and near(S.Placement.Base.z, 0, 1e-6), (r["free_range"], S.Placement.Base))
    r = o.drive_joint(sld, None, 0, 50, 5, clearance=True)
    check("corsa libera: nessuna collisione, distanza minima riportata",
          "first_collision" not in r and r["free_range"] == [0, 50]
          and near(r["positions"][-1]["min_clearance_mm"], 0, 1e-6)
          and r["positions"][-1]["collisions"] == [], r["positions"][-1])
    r = o.drive_joint(sld, None, 0, 40, 4, keep=True)
    check("corsa con keep=True: resta sulla posizione finale", r["kept"] and near(S.Placement.Base.z, 40, 1e-6), r)
    o.undo(1)
    # vincolo con il pezzo fisso come secondo riferimento: si muove il lato del pezzo 1
    o.new_document("AI")
    doc = App.ActiveDocument
    fl = o.create_body("Flangia")["body"]
    ring(fl, 40, 15, 10, "Disco")
    ru = o.create_body("Ruota")["body"]
    ring(ru, 25, 15, 8, "Corona")
    o.create_assembly("Inverso")
    pf, pr = o.add_part(fl), o.add_part(ru)
    o.ground_part("Flangia_1")
    fe = o.find_edges({"type": "circle", "radius": 15, "z": 10}, fl)["edges"][0]["name"]
    re_ = o.find_edges({"type": "circle", "radius": 15, "z": 0}, ru)["edges"][0]["name"]
    inv = o.add_joint("Revolute", "Ruota_1", re_, "Flangia_1", fe, skip_dry_run=True)["joint"]
    f_before = doc.getObject(pf["part"]).Placement
    r = o.drive_joint(inv, 25)
    check("pezzo fisso come secondo riferimento: si muove la ruota, la flangia resta ferma",
          r["ok"] and r["moving_parts"] == ["Ruota_1"] and near(r["final_position"], 25)
          and doc.getObject(pf["part"]).Placement.isSame(f_before, 1e-9)
          # FreeCAD 1.1 lascia l'ordine dei riferimenti (nota dell'addon); dalla 26.3
          # FreeCAD scambia i riferimenti mettendo per primo il lato fisso
          and ("note" in r or ca._joint_parts(doc.getObject(inv))[0].Name == pf["part"]), r)

    # tavola d'assieme
    o.add_part(ru)
    r = o.create_assembly_drawing(None, "A4_Landscape_ISO5457_minimal", None, "auto", "First angle",
                                  True, True, True, {"Flangia": "S235JR"})
    page = doc.getObject(r["page"])
    check("tavola d'assieme: viste Front, Top e isometrica, senza problemi",
          sorted(v["kind"] for v in r["views"]) == ["Front", "Isometric", "Top"] and r["problems"] == [],
          (r["views"], r["problems"]))
    check("distinta: 2 voci, quantita' 2 per la ruota, materiale indicato",
          [(i["label"], i["quantity"], i["material"]) for i in r["items"]]
          == [("Flangia", 1, "S235JR"), ("Ruota", 2, "")], r["items"])
    sh = doc.getObject(r["bom"]["sheet"])
    check("distinta nel foglio della pagina", sh.get("B2") == "Flangia" and sh.get("C3") == "2"
          and sh.get("A1") == "Pos.", (sh.get("B2"), sh.get("C3")))
    box = r["bom"]["box"]
    check("distinta nella fascia accanto al cartiglio, dentro la squadratura",
          near(box[0], 20) and near(box[1], 10) and box[2] <= 107 + 1e-6 and "warning" not in r, box)
    bl = [doc.getObject(x["balloon"]) for x in r["balloons"]]
    check("un pallino per voce della distinta, sull'isometrica",
          [x.Text for x in bl] == ["1", "2"] and all(x.SourceView.Name.startswith("Isometric") for x in bl),
          r["balloons"])
    iso = bl[0].SourceView
    w, h = __import__("claudecad_drawing")._view_size(iso)
    check("pallini fuori dal riquadro della vista",
          all(abs(x.X.Value) >= w / 2 or abs(x.Y.Value) >= h / 2 for x in bl),
          [(x.X.Value, x.Y.Value) for x in bl])
    check("cartiglio: titolo dell'assieme", "Inverso" in r["fields"].values() or
          "Inverso" in dict(page.Template.EditableTexts).values())
    n_td = lambda: len([x for x in doc.Objects if x.TypeId.startswith("TechDraw::")
                        or x.Name.startswith("Distinta")])
    check("oggetti della tavola presenti", n_td() >= 9, n_td())
    o.delete_drawing(page.Name)
    check("delete_drawing: tolti pagina, viste, pallini, tabella e foglio della distinta", n_td() == 0, n_td())
    expect_error("tavola d'assieme senza assieme", lambda: (o.new_document("AV"), o.create_assembly_drawing()),
                 "ValueError")


def run_gears_110():
    print("\n--- Ruote dentate e vincoli accoppiati (0.11.0)")
    import math
    import claudecad_assembly as ca
    o.new_document("GR")
    doc = App.ActiveDocument
    a = o.create_body("Pignone")["body"]
    r = o.add_gear(12, 1.0, 3, 20, bore_mm=4, body=a)
    g = r["gear"]
    check("ruota z=12 m=1: diametri primitivo, di testa e di piede", r["ok"] and g["pitch_diameter_mm"] == 12
          and near(g["tip_diameter_mm"], 14, 0.01) and near(g["root_diameter_mm"], 9.5, 0.01), g)
    check("pignone da 12 denti a 20 gradi: avviso di sottotaglio", "sottotaglio" in r.get("warning", ""), r)
    b = o.create_body("Ruota")["body"]
    r = o.add_gear(24, 1.0, 3, 20, profile_shift=-0.2, hex_mm=5, body=b)
    check("ruota z=24 con spostamento -0,2 e foro esagonale: testa ridotta di 2 x 0,2 m",
          r["ok"] and near(r["gear"]["tip_diameter_mm"], 25.6, 0.01) and "warning" not in r, r["gear"])
    expect_error("ruota in un Body che ha gia' un solido", lambda: o.add_gear(20, 1, 3, body=a), "ValueError")
    expect_error("foro piu' grande del piede dei denti", lambda: o.add_gear(12, 1, 3, bore_mm=9,
                 body=o.create_body("X")["body"]), "ValueError")
    r = o.gear_pair(a, b, 0)
    check("gear_pair: interasse 18, rapporto 2, nessuna compenetrazione",
          r["ok"] and r["center_distance_mm"] == 18 and r["ratio"] == 2 and r["speed_ratio"] == -0.5
          and not r["interference"]["interfere"], r)
    # gioco teorico: 2 x |x| x m x tan(alfa) per la sola ruota con spostamento
    exp = 2 * 0.2 * 1.0 * math.tan(math.radians(20))
    check("gioco misurato uguale a quello teorico (0,146 mm)", near(r["backlash_mm"], exp, 0.01)
          and r["flank_clearance_mm"] > 0.05, (r["backlash_mm"], exp))
    B = doc.getObject(b)
    check("seconda ruota posizionata all'interasse", near(B.Placement.Base.x, 18, 1e-6) and near(B.Placement.Base.y, 0, 1e-6))
    v = o.gear_pair(a, b, place=False)
    check("verifica senza spostare: ingrananti", v["ok"] and v["meshed"], v)
    B.Placement = App.Placement(B.Placement.Base, App.Rotation(App.Vector(0, 0, 1),
                                B.Placement.Rotation.toEuler()[0] + 7.5))
    v = o.gear_pair(a, b, place=False)
    check("ruota sfasata di mezzo passo: non ingrana, rotazione consigliata",
          not v["meshed"] and v["interference"]["interfere"] and abs(v["rotate_gear2_by_deg"]) > 5, v)
    o.undo(1) if False else None
    B.Placement = App.Placement(App.Vector(30, 0, 0), App.Rotation())
    v = o.gear_pair(a, b, place=False)
    check("interasse sbagliato segnalato", v["ok"] is False and v["required_center_distance_mm"] == 18, v)
    c = o.create_body("Modulo2")["body"]
    o.add_gear(20, 2.0, 3, body=c)
    expect_error("moduli diversi", lambda: o.gear_pair(a, c), "ValueError")
    gi = [x for x in o.get_state()["bodies"] if x["name"] == a][0].get("gear")
    check("get_state: dati della ruota", gi and gi["teeth"] == 12 and gi["module"] == 1.0, gi)

    # corona interna
    o.new_document("GI")
    doc = App.ActiveDocument
    p = o.create_body("Satellite")["body"]
    o.add_gear(16, 1.0, 3, 25, profile_shift=-0.2, body=p)
    ring = o.create_body("Corona")["body"]
    r = o.add_gear(40, 1.0, 3, 25, internal=True, rim_mm=3, profile_shift=0.2, body=ring)
    check("corona interna z=40: diametro esterno = piede + 2 x anello", r["ok"]
          and near(r["gear"]["outer_diameter_mm"], r["gear"]["root_diameter_mm"] + 6, 0.01), r["gear"])
    r = o.gear_pair(p, ring, 0)
    check("corona interna: interasse 12, stesso verso di rotazione, nessuna compenetrazione",
          r["ok"] and r["center_distance_mm"] == 12 and r["speed_ratio"] > 0
          and near(doc.getObject(ring).Placement.Base.x, 12, 1e-6), r)
    small = o.create_body("Troppo")["body"]
    o.add_gear(36, 1.0, 3, body=small)
    expect_error("corona e ruota con meno di 8 denti di differenza", lambda: o.gear_pair(small, ring), "ValueError")

    # spina di pesce
    o.new_document("GH")
    doc = App.ActiveDocument
    h1 = o.create_body("H1")["body"]
    r = o.add_gear(16, 1.0, 4, 25, profile_shift=-0.2, helix_angle_deg=30, herringbone=True, body=h1)
    vol = r["volume_mm3"]
    check("spina di pesce: solido unico valido, due eliche", r["ok"] and r["gear"]["herringbone"]
          and r["gear"]["hand"] == "right" and near(r["gear"]["helix_angle_deg"], 30, 0.01)
          and len(doc.getObject(h1).Shape.Solids) == 1, r)
    flat = o.create_body("Piatta")["body"]
    rf = o.add_gear(16, 1.0, 4, 25, profile_shift=-0.2, body=flat)
    check("spina di pesce: stesso volume della ruota dritta", near(vol, rf["volume_mm3"], 1e-3), (vol, rf["volume_mm3"]))
    h2 = o.create_body("H2")["body"]
    o.add_gear(16, 1.0, 4, 25, profile_shift=-0.2, helix_angle_deg=30, herringbone=True, body=h2)
    expect_error("ruote esterne con lo stesso verso d'elica", lambda: o.gear_pair(h1, h2), "ValueError")
    expect_error("spina di pesce con ruota dritta", lambda: o.gear_pair(h1, flat), "ValueError")
    h3 = o.create_body("H3")["body"]
    o.add_gear(16, 1.0, 4, 25, profile_shift=-0.2, helix_angle_deg=30, herringbone=True, left_handed=True, body=h3)
    r = o.gear_pair(h1, h3, 0)
    check("spina di pesce con versi opposti: ingrana senza compenetrazione nel solido",
          r["ok"] and not r["interference"]["interfere"] and r["interference"]["min_distance_mm"] > 0.05, r)
    expect_error("herringbone senza angolo d'elica", lambda: o.add_gear(16, 1, 4, herringbone=True,
                 body=o.create_body("H4")["body"]), "ValueError")

    # assieme: due ruote su una base, accoppiamento e corsa
    o.new_document("GA")
    doc = App.ActiveDocument
    base = o.create_body("Base")["body"]
    sk = o.create_sketch(base, "XY_Plane")["sketch"]
    rect(sk, -10, -10, 38, 20)
    o.add_geometry(sk, [{"type": "circle", "center": [0, 0], "r": 2}, {"type": "circle", "center": [18, 0], "r": 2}])
    o.pad(sk, 3, False, False, "Piastra")
    s = o.create_body("Pignone")["body"]
    o.add_gear(12, 1.0, 3, 20, profile_shift=-0.2, bore_mm=4, body=s)
    w = o.create_body("Ruota")["body"]
    o.add_gear(24, 1.0, 3, 20, profile_shift=-0.2, bore_mm=4, body=w)
    o.create_assembly("Riduttore")
    o.add_part(base)
    ls, lw = o.add_part(s)["part"], o.add_part(w)["part"]
    o.ground_part("Base_1")
    holes = sorted(o.find_edges({"type": "circle", "radius": 2, "z": 3}, base)["edges"], key=lambda e: e["center"][0])
    bs = o.find_edges({"type": "circle", "radius": 2, "z": 0}, s)["edges"][0]["name"]
    bw = o.find_edges({"type": "circle", "radius": 2, "z": 0}, w)["edges"][0]["name"]
    js = o.add_joint("Revolute", "Base_1", holes[0]["name"], "Pignone_1", bs, skip_dry_run=True)["joint"]
    jw = o.add_joint("Revolute", "Base_1", holes[1]["name"], "Ruota_1", bw, skip_dry_run=True)["joint"]
    expect_error("gear_pair place=true su un pezzo dell'assieme", lambda: o.gear_pair(ls, lw, 0), "ValueError")
    v = o.gear_pair(ls, lw, place=False)
    hint = v.get("rotate_hint")
    if not v["meshed"]:
        check("assieme: ruote sfasate, vincolo e posizione per metterle in fase", hint and hint["joint"], v)
        o.drive_joint(hint["joint"], hint["target"])
    v = o.gear_pair(ls, lw, place=False)
    check("assieme: ruote in fase dopo drive_joint", v["meshed"] and not v["interference"]["interfere"], v)
    r = o.couple_joints(jw, js)
    check("couple_joints: rapporto automatico di modulo 0,5", r["ok"] and near(abs(r["ratio"]), 0.5, 1e-6)
          and r["physical_ratio"] == -0.5, r)
    W = doc.getObject(lw)
    w0 = W.Placement.Rotation.toEuler()[0]
    r = o.drive_joint(js, None, 0, 60, 6)
    check("corsa del pignone con la ruota accoppiata: nessuna collisione tra i denti",
          r["ok"] and "first_collision" not in r and r["coupled_joints"][0]["joint"] == doc.getObject(jw).Label
          and r["restored"], r.get("first_collision") or r)
    turns = [row["coupled"][doc.getObject(jw).Label] for row in r["positions"]]
    check("la ruota condotta gira a meta' velocita'", near(abs(turns[-1] - turns[0]), 30, 0.05), turns)
    check("dopo la prova la ruota e' tornata alla posizione iniziale",
          near(W.Placement.Rotation.toEuler()[0], w0, 1e-6))
    o.couple_joints(jw, js, 0.5 * (1 if r["coupled_joints"][0]["ratio"] < 0 else -1))
    r = o.drive_joint(js, None, 0, 30, 6)
    check("rapporto con il segno sbagliato: collisione tra i denti trovata",
          "first_collision" in r and r["first_collision"]["collisions"], r.get("first_collision"))
    o.couple_joints(jw, js, remove=True)
    expect_error("accoppiamento circolare", lambda: (o.couple_joints(jw, js), o.couple_joints(js, jw)), "ValueError")
    expect_error("rapporto automatico senza ruote", lambda: o.couple_joints(js, o.add_joint(
        "Fixed", "Base_1", holes[0]["name"], "Pignone_1", bs, skip_dry_run=True)["joint"]), "ValueError")


def run_delete_111():
    print("\n--- Cancellazione di oggetti, vincoli e pezzi (0.11.1)")
    import claudecad_assembly as ca
    o.new_document("DL")
    doc = App.ActiveDocument
    b = o.create_body("Blocco")["body"]
    B = doc.getObject(b)
    s1 = o.create_sketch(b, "XY_Plane")["sketch"]
    rect(s1, 0, 0, 40, 20)
    p1 = o.pad(s1, 10, False, False, "Base")["feature"]["name"]
    s2 = o.create_sketch(b, "XY_Plane", 10)["sketch"]
    rect(s2, 5, 5, 10, 10)
    p2 = o.pad(s2, 5, False, False, "Rialzo")["feature"]["name"]
    s3 = o.create_sketch(b, "XY_Plane")["sketch"]
    o.add_geometry(s3, [{"type": "circle", "center": [30, 10], "r": 3}])
    pk = o.pocket(s3, None, "through_all", False, True, "Foro")["feature"]["name"]
    v0 = volume(b)
    expect_error("feature usata da altri: rifiutata con l'elenco", lambda: o.delete_objects([s2]), "PermissionError")
    try:
        o.delete_objects([s2])
    except PermissionError as e:
        check("il rifiuto nomina la feature che dipende", "Rialzo" in str(e), str(e))
    undo_before = list(doc.UndoNames)
    r = o.delete_objects([p2], preview=True)
    check("anteprima: elenco, volume previsto, documento intatto",
          r["preview"] and r["ok"] and [d["label"] for d in r["deleted"]] == ["Rialzo"]
          and near(r["volumes_mm3"][b][1], v0 - 500) and r["restored"] and r["left_unused"] == [doc.getObject(s2).Label]
          and doc.getObject(p2) is not None and near(volume(b), v0) and list(doc.UndoNames) == undo_before, r)
    r = o.delete_objects([p2])
    F = doc.getObject(pk)
    check("feature in mezzo alla cronologia: la successiva si ricollega, volume atteso",
          r["ok"] and doc.getObject(p2) is None and F.BaseFeature.Name == p1 and F.isValid()
          and near(volume(b), v0 - 500) and B.Tip.Name == pk, (r, F.BaseFeature.Name))
    check("sketch rimasto senza uso segnalato", r.get("left_unused") == [doc.getObject(s2).Label], r)
    o.undo(1)
    check("undo: feature e cronologia ripristinate", doc.getObject(p2) is not None
          and F.BaseFeature.Name == p2 and near(volume(b), v0))
    r = o.delete_objects([pk])
    check("eliminata l'ultima feature: il Tip passa alla precedente", B.Tip.Name == p2 and near(volume(b), 8500), B.Tip.Name)
    o.undo(1)
    s2_label = doc.getObject(s2).Label
    r = o.delete_objects([s2], with_dependents=True)
    check("with_dependents: sketch e feature che lo usa", sorted(d["label"] for d in r["deleted"])
          == sorted([s2_label, "Rialzo"]) and doc.getObject(p2) is None and doc.getObject(s2) is None, r)
    check("with_dependents: dipendenti elencati, modello valido", r["dependents"] == ["Rialzo"]
          and F.isValid() and near(volume(b), v0 - 500), r)
    o.undo(1)
    names = [f["name"] for f in o.find_edges({"parallel_to": "z"}, None)["edges"]]
    fl = o.fillet(names[:1], 1, "Raccordo", None)["feature"]["name"]
    expect_error("feature prima di un raccordo (spigoli usati): rifiutata",
                 lambda: o.delete_objects([pk]), "PermissionError")
    o.undo(1)
    dp = o.create_datum_plane(b, "XY_Plane", 30, 0, 0, "Alto")["plane"]
    r = o.delete_objects([dp])
    check("piano datum non usato eliminato", r["ok"] and doc.getObject(dp) is None)
    expect_error("origine del Body rifiutata", lambda: o.delete_objects(["XY_Plane"]), "ValueError")
    o.set_parameter("spessore", 10)
    expect_error("foglio Parametri rifiutato", lambda: o.delete_objects(["Parametri"]), "ValueError")
    expect_error("oggetto inesistente", lambda: o.delete_objects(["Nessuno"]), "KeyError")
    b2 = o.create_body("Altro")["body"]
    s4 = o.create_sketch(b2, "XY_Plane")["sketch"]
    rect(s4, 50, 0, 10, 10)
    o.pad(s4, 5)
    n0 = len(doc.Objects)
    r = o.delete_objects([b2])
    check("Body intero eliminato con tutto il contenuto, l'altro intatto",
          r["ok"] and doc.getObject(b2) is None and r["volumes_mm3"].get(b2, [0, 1])[1] is None
          and len(doc.Objects) < n0 - 5 and near(volume(b), v0), (len(doc.Objects), n0, r["volumes_mm3"]))
    check("cancellazione nel registro", o.get_plan()["log"][-1]["label"].startswith("elimina"))
    # tavola che usa il Body: rifiuto
    o.create_drawing(b, None, ["Front"])
    try:
        o.delete_objects([b])
        check("Body usato da una tavola: rifiutato", False, "nessun errore")
    except PermissionError as e:
        check("Body usato da una tavola: rifiutato", "with_dependents" in str(e), str(e))
    expect_error("anche con with_dependents la tavola va tolta con delete_drawing",
                 lambda: o.delete_objects([b], with_dependents=True), "ValueError")

    # assiemi
    o.new_document("DA")
    doc = App.ActiveDocument
    fl = o.create_body("Flangia")["body"]
    ring(fl, 40, 15, 10, "Disco")
    ru = o.create_body("Ruota")["body"]
    ring(ru, 25, 15, 8, "Corona")
    a = o.create_assembly("Gruppo")
    asm = doc.getObject(a["assembly"])
    pf, pr = o.add_part(fl), o.add_part(ru)
    o.ground_part("Flangia_1")
    fe = o.find_edges({"type": "circle", "radius": 15, "z": 10}, fl)["edges"][0]["name"]
    re_ = o.find_edges({"type": "circle", "radius": 15, "z": 0}, ru)["edges"][0]["name"]
    jr = o.add_joint("Revolute", "Flangia_1", fe, "Ruota_1", re_, skip_dry_run=True)["joint"]
    pr2 = o.add_part(ru)
    jr2 = o.add_joint("Revolute", "Flangia_1", fe, "Ruota_2", re_, skip_dry_run=True)["joint"]
    o.couple_joints(jr2, jr, -1.0)
    expect_error("vincolo d'assieme con delete_objects: rifiutato", lambda: o.delete_objects([jr]), "ValueError")
    expect_error("pezzo d'assieme con delete_objects: rifiutato", lambda: o.delete_objects([pr["part"]]), "ValueError")
    r = o.delete_joints([jr])
    check("delete_joints: vincolo eliminato, pezzo libero e accoppiamento tolto",
          r["ok"] and jr not in [j.Name for j in ca._joints(asm)] and "Ruota_1" in r["not_connected_to_ground"]
          and r.get("uncoupled") == [doc.getObject(jr2).Label]
          and doc.getObject(jr2).ClaudeCADCoupledTo is None, r)
    o.undo(1)
    check("undo di delete_joints: vincolo e accoppiamento tornano",
          jr in [j.Name for j in ca._joints(asm)] and doc.getObject(jr2).ClaudeCADCoupledTo is not None)
    g = [j for j in ca._joint_group(asm).Group if hasattr(j, "ObjectToGround")][0]
    r = o.delete_joints([g.Label])
    check("eliminato il fissaggio: avviso, nessun pezzo fisso", r["ok"] and "warning" in r and not ca._grounded(asm), r)
    o.undo(1)
    expect_error("remove_part di un pezzo con vincoli: rifiutato",
                 lambda: o.remove_part("Ruota_2"), "PermissionError")
    r = o.remove_part("Ruota_2", with_joints=True)
    check("remove_part con i vincoli: pezzo e vincolo tolti, Body ancora usato resta nascosto",
          r["ok"] and r["deleted_joints"][0]["type"] == "Revolute" and not r["body_shown"]
          and len(ca._parts(asm)) == 2 and doc.getObject(ru) is not None, r)
    o.delete_joints([jr])
    r = o.remove_part("Ruota_1")
    check("remove_part dell'ultimo Link: il Body torna visibile", r["ok"] and r["body_shown"]
          and doc.getObject(ru).Visibility, r)
    r = o.delete_objects([asm.Name])
    check("assieme intero eliminato, i Body restano e tornano visibili",
          r["ok"] and doc.getObject(a["assembly"]) is None and doc.getObject(fl) is not None
          and doc.getObject(fl).Visibility and not [x for x in doc.Objects if x.TypeId == "App::Link"], r)


def run_exploded_112():
    print("\n--- Viste esplose (0.11.2)")
    if not App.GuiUp:
        print("SALTATA  le viste esplose richiedono la GUI di FreeCAD: verifica manuale "
              "(tests/PROVA_VISTE_ESPLOSE.md) o test eseguiti dentro FreeCAD")
        expect_error("senza GUI: errore chiaro", lambda: o.create_exploded_view(auto={"axis": "Z"}),
                     "RuntimeError")
        return
    import base64
    import claudecad_assembly as ca
    import FreeCADGui as Gui
    o.new_document("EX")
    doc = App.ActiveDocument
    fl = o.create_body("Flangia")["body"]
    ring(fl, 40, 15, 10, "Anello")
    ru = o.create_body("Ruota")["body"]
    ring(ru, 25, 15, 8, "Mozzo")
    pe = o.create_body("Perno")["body"]
    s = o.create_sketch(pe, "XY_Plane")["sketch"]
    o.add_geometry(s, [{"type": "circle", "center": [0, 0], "r": 15}])
    o.pad(s, 30)
    sp = o.create_body("Spina")["body"]
    s = o.create_sketch(sp, "XY_Plane")["sketch"]
    o.add_geometry(s, [{"type": "circle", "center": [30, 0], "r": 3}])
    o.pad(s, 10)
    a = o.create_assembly("Gruppo")
    asm = doc.getObject(a["assembly"])
    for b in (fl, ru, pe, sp, sp, sp):
        o.add_part(b)
    o.ground_part("Flangia_1")
    fe = o.find_edges({"type": "circle", "radius": 15, "z": 10}, fl)["edges"][0]["name"]
    re_ = o.find_edges({"type": "circle", "radius": 15, "z": 0}, ru)["edges"][0]["name"]
    o.add_joint("Revolute", "Flangia_1", fe, "Ruota_1", re_, skip_dry_run=True)
    fe0 = o.find_edges({"type": "circle", "radius": 15, "z": 0}, fl)["edges"][0]["name"]
    pe0 = o.find_edges({"type": "circle", "radius": 15, "z": 0}, pe)["edges"][0]["name"]
    o.add_joint("Fixed", "Flangia_1", fe0, "Perno_1", pe0, skip_dry_run=True)
    # tre spine alla stessa quota, sopra la flangia, a 120 gradi
    for i, name in enumerate(("Spina_1", "Spina_2", "Spina_3")):
        x = ca._part(asm, name)
        x.Placement = App.Placement(App.Vector(0, 0, 10), App.Rotation(App.Vector(0, 0, 1), 120 * i))
    doc.recompute()
    plc0 = {p.Name: p.Placement.copy() for p in ca._parts(asm)}
    expect_error("senza spostamenti: rifiutata", lambda: o.create_exploded_view(), "ValueError")
    expect_error("pezzo inesistente: rifiutata",
                 lambda: o.create_exploded_view(moves=[{"parts": ["Nulla"], "translate": [0, 0, 5]}]),
                 "ValueError")
    expect_error("etichette: modo sconosciuto",
                 lambda: o.create_exploded_view(auto={"axis": "Z"}, labels="tutto"), "ValueError")
    r = o.create_exploded_view(auto={"axis": "Z", "gap_mm": 10}, labels="numero_nome")
    v = r["view"]
    V = doc.getObject(v)
    steps = {tuple(st["parts"]): st["translate"][2] for st in r["steps"]}
    check("auto lungo Z: pezzo fisso fermo, gli altri impilati con il gioco",
          r["ok"] and r["fixed"] == ["Flangia_1"] and "Flangia_1" not in r["moved_parts"]
          and near(steps.get(("Perno_1",)), 20) and near(steps.get(("Ruota_1",)), 50)
          and near(steps.get(("Spina_1", "Spina_2", "Spina_3")), 68) and r["interferences"] == [],
          r["steps"])
    check("copie dello stesso Body alla stessa quota: uno spostamento solo",
          len(r["steps"]) == 3, r["steps"])
    check("ingombro esploso e montato",
          near(r["exploded_bbox"]["max"][2], 88, 0.05) and near(r["assembled_bbox"]["max"][2], 30, 0.05),
          (r["exploded_bbox"], r["assembled_bbox"]))
    check("vista nativa nel gruppo delle viste esplose dell'assieme",
          V is not None and V.InList and V.InList[0].TypeId == "Assembly::ViewGroup"
          and len(V.Group) == 3 and all(x.TypeId == "App::FeaturePython" for x in V.Group))
    check("etichette numero_nome dalla distinta",
          r["labels"] == {"Flangia_1": "1 - Flangia", "Perno_1": "2 - Perno", "Ruota_1": "3 - Ruota",
                          "Spina_1": "4 - Spina", "Spina_2": "4 - Spina", "Spina_3": "4 - Spina"}, r["labels"])
    check("l'assieme resta montato",
          all(p.Placement.isSame(plc0[p.Name], 1e-9) for p in ca._parts(asm)))
    check("get_assembly elenca la vista esplosa",
          [x["view"] for x in o.get_assembly().get("exploded_views", [])] == [v])

    gdoc = Gui.getDocument(doc.Name)
    undo0 = list(doc.UndoNames)
    n0 = len(doc.Objects)
    mod0 = gdoc.Modified
    shot = o.screenshot("isometric", None, 640, 480, v, True)
    data = base64.b64decode(shot["png_base64"])
    check("screenshot esploso: immagine, assieme rimontato, nessuna traccia",
          shot["ok"] and data[:4] == b"\x89PNG" and len(data) > 5000
          and all(p.Placement.isSame(plc0[p.Name], 1e-9) for p in ca._parts(asm))
          and list(doc.UndoNames) == undo0 and len(doc.Objects) == n0 and gdoc.Modified == mod0
          and not [x for x in doc.Objects if x.TypeId == "App::AnnotationLabel"]
          and not any(st.Visibility for st in V.Group),
          (len(data), len(doc.Objects), n0, list(doc.UndoNames)[:1]))
    plain = base64.b64decode(o.screenshot("isometric", None, 640, 480)["png_base64"])
    check("lo screenshot esploso differisce da quello montato", plain != data)
    expect_error("exploded con view='page': rifiutato",
                 lambda: o.screenshot("page", "X", 640, 480, v), "ValueError")

    e = o.edit_exploded_view(v, add_moves=[{"parts": ["Flangia_1"],
                                            "rotate": {"axis": "Z", "angle_deg": 30}}],
                             labels={"Perno": "Perno D30"})
    check("modifica: rotazione attorno al centro dei pezzi, etichetta aggiornata e le altre restano",
          len(e["steps"]) == 4 and all(near(a, b, 0.05) for a, b in
                                        zip(e["steps"][3]["rotate"]["center"], [0, 0, 5]))
          and e["labels"]["Perno_1"] == "Perno D30" and e["labels"]["Ruota_1"] == "3 - Ruota", e)
    e = o.edit_exploded_view(v, remove_steps=[4])
    check("remove_steps per numero", len(e["steps"]) == 3, e["steps"])
    e = o.edit_exploded_view(v, add_moves=[{"parts": ["Ruota_1"], "translate": [0, 0, -55]}])
    check("compenetrazione nella configurazione esplosa segnalata",
          any({i["part_a"], i["part_b"]} == {"Ruota_1", "Flangia_1"} for i in e["interferences"])
          and "compenetrano" in e.get("warning", ""), e["interferences"])
    o.undo(1)
    check("undo della modifica", len(o.get_exploded_view(v)["steps"]) == 3)
    expect_error("spostamento nullo: rifiutato",
                 lambda: o.edit_exploded_view(v, add_moves=[{"parts": ["Ruota_1"], "translate": [0, 0, 0]}]),
                 "ValueError")
    expect_error("spostamento eliminato da delete_objects: rifiutato",
                 lambda: o.delete_objects([V.Group[0].Name]), "ValueError")

    dr = o.create_assembly_drawing(exploded=v, balloon_text="etichette", zones=True)
    iso = doc.getObject([b["view"] for b in dr["balloons"]][0])
    texts = {b["item"]: b["text"] for b in dr["balloons"]}
    sheet = doc.getObject(dr["bom"]["sheet"])
    check("tavola esplosa: isometrica dalla vista esplosa, pallini con le etichette",
          iso.Source[0].Name == v and iso.isValid() and dr["exploded_view"] == v
          and texts == {1: "1 - Flangia", 2: "Perno D30", 3: "3 - Ruota", 4: "4 - Spina"}, (texts, iso.Source))
    zones = [b["zone"] for b in dr["balloons"]]
    check("riferimenti di zona del foglio sui pallini e nella distinta",
          all(z and len(z) == 2 and z[0] in "ABCDEF" and z[1] in "12345678" for z in zones)
          and sheet.get("E1") == "Zona" and sheet.get("E2") == dr["items"][0]["zone"], zones)
    expect_error("vista esplosa usata dalla tavola: cancellazione rifiutata",
                 lambda: o.delete_objects([v]), "PermissionError")
    o.delete_drawing(dr["page"])
    expect_error("balloon_text='etichette' senza exploded: rifiutato",
                 lambda: o.create_assembly_drawing(balloon_text="etichette"), "ValueError")

    r2 = o.create_exploded_view(moves=[{"parts": ["Spina_1", "Spina_2", "Spina_3"], "radial": 1.0}],
                                labels="nessuna", label="Radiale")
    d = r2["displacement_mm"]
    check("radiale: le spine si allontanano dal centro, etichette assenti",
          r2["steps"][0]["type"] == "Radial" and near(r2["steps"][0]["radial"], 1.0)
          and all(d[k] > 5 for k in ("Spina_1", "Spina_2", "Spina_3")) and r2["labels"] == {}, r2)
    expect_error("due viste: get_exploded_view chiede quale", lambda: o.get_exploded_view(), "ValueError")
    rp = o.remove_part("Spina_3")
    g2 = o.get_exploded_view(r2["view"])
    check("remove_part toglie il pezzo dagli spostamenti e dalle etichette",
          "Spina_3" not in g2["steps"][0]["parts"] and len(g2["steps"][0]["parts"]) == 2
          and "Spina_3" not in o.get_exploded_view(v)["labels"], (rp, g2["steps"]))

    path = o.save_document("esplosa.FCStd")["path"]
    App.closeDocument(doc.Name)
    App.openDocument(path)
    doc = App.ActiveDocument
    g = o.get_exploded_view(v)
    check("dopo la riapertura: spostamenti, etichette e configurazione esplosa",
          len(g["steps"]) == 3 and g["labels"]["Perno_1"] == "Perno D30"
          and near(g["exploded_bbox"]["max"][2], 88, 0.05), g)
    shot = o.screenshot("front", None, 640, 480, v)
    check("screenshot esploso dopo la riapertura, documento non modificato",
          shot["ok"] and not Gui.getDocument(doc.Name).Modified)
    pv = o.delete_objects([v], preview=True)
    check("anteprima cancellazione: vista e spostamenti", pv["ok"] and pv["restored"]
          and len(pv["deleted"]) == 4, pv["deleted"])
    o.delete_objects([v])
    check("vista eliminata con i suoi spostamenti",
          doc.getObject(v) is None and len([x for x in doc.Objects if x.TypeId == "App::FeaturePython"
                                            and hasattr(x, "MovementTransform")]) == 1)
    asm_name = o.get_assembly()["assembly"]
    o.delete_objects([asm_name])
    check("assieme eliminato: anche viste esplose e spostamenti",
          not [x for x in doc.Objects if x.TypeId in ("App::FeaturePython", "Assembly::ViewGroup")])


def ring(body, ro, ri, h, label):
    s = o.create_sketch(body, "XY_Plane")["sketch"]
    o.add_geometry(s, [{"type": "circle", "center": [0, 0], "r": ro},
                       {"type": "circle", "center": [0, 0], "r": ri}])
    return o.pad(s, h, False, False, label)["feature"]["name"]


def bbox(name):
    """Ingombro esatto: con la GUI la forma ha una triangolazione per la grafica
    e BoundBox la include (qualche centesimo di mm in piu')."""
    import Part
    shape = Part.Shape()
    shape.importBrepFromString(App.ActiveDocument.getObject(name).Shape.exportBrepToString(), False)
    return shape.BoundBox


def run_assembly():
    print("\n--- Documenti, posizione e allineamento (0.5.4)")
    o.new_document("AL")
    al_name = App.ActiveDocument.Name
    fl = o.create_body("Flangia")["body"]
    ring(fl, 40, 15, 10, "Disco")
    ru = o.create_body("Ruota")["body"]
    ring(ru, 25, 15, 8, "Corona")

    docs = o.list_documents()["documents"]
    check("list_documents: documento attivo con 2 Body",
          any(d["name"] == al_name and d["active"] and len(d["bodies"]) == 2 for d in docs), docs)
    other = [d["name"] for d in docs if d["name"] != al_name][0]
    o.set_active_document(other)
    check("set_active_document su un altro documento", App.ActiveDocument.Name == other)
    o.set_active_document(al_name)
    gs = o.get_state()
    check("get_state: documenti e posizione dei Body",
          len(gs["documents"]) >= 2 and gs["bodies"][1]["placement"]["z_mm"] == 0, gs["bodies"][1])
    expect_error("documento inesistente", lambda: o.set_active_document("NonEsiste"), "KeyError")

    ci = o.check_interference(ru, fl)
    check("interferenza iniziale (corpi sovrapposti)",
          ci["interfere"] and near(ci["common_volume_mm3"], PI * (625 - 225) * 8, 0.1), ci)

    top = o.find_faces({"type": "plane", "normal": "z", "z": 10}, fl)
    bot = o.find_faces({"type": "plane", "normal": "-z", "z": 0}, ru)
    check("find_faces: faccia superiore della flangia", top["count"] == 1, top)
    check("find_faces: faccia inferiore della ruota", bot["count"] == 1, bot)
    al = o.align_bodies(ru, bot["faces"][0]["name"], fl, top["faces"][0]["name"], 0, False)
    b = bbox(ru)
    check("piano->piano: ruota appoggiata (z 10..18)", near(b.ZMin, 10) and near(b.ZMax, 18), al)
    check("piano->piano: a contatto senza interferenza",
          not al["interference"]["interfere"] and near(al["interference"]["min_distance_mm"], 0), al["interference"])
    bot = o.find_faces({"type": "plane", "normal": "-z", "z": 10}, ru)
    al = o.align_bodies(ru, bot["faces"][0]["name"], fl, top["faces"][0]["name"], 0.5, False)
    check("piano->piano con gioco 0,5", near(bbox(ru).ZMin, 10.5) and
          near(al["interference"]["min_distance_mm"], 0.5), al["interference"])

    o.set_body_placement(ru, 30, 0, 0, "Z", 0)
    check("set_body_placement x=30", near(bbox(ru).Center.x, 30) and near(bbox(ru).ZMin, 0))
    me = o.find_edges({"type": "circle", "radius": 15, "z": 0}, ru)["edges"]
    fe = o.find_edges({"type": "circle", "radius": 15, "z": 10}, fl)["edges"]
    al = o.align_bodies(ru, me[0]["name"], fl, fe[0]["name"], 0, False)
    b = bbox(ru)
    check("cerchio->cerchio: foro della ruota sul foro della flangia",
          near(b.Center.x, 0) and near(b.Center.y, 0) and near(b.ZMin, 10), al)
    check("cerchio->cerchio: nessuna interferenza", not al["interference"]["interfere"], al["interference"])

    bot = o.find_faces({"type": "plane", "normal": "-z", "z": 10}, ru)
    al = o.align_bodies(ru, bot["faces"][0]["name"], fl, top["faces"][0]["name"], 0, True)
    check("flip: ruota capovolta dentro la flangia (interferenza)", al["interference"]["interfere"]
          and near(bbox(ru).ZMax, 10), al)

    o.set_body_placement(ru, 50, 0, 3, "Z", 0)
    mc = o.find_faces({"type": "cylinder", "radius": 15}, ru)["faces"]
    fc = o.find_faces({"type": "cylinder", "radius": 15}, fl)["faces"]
    al = o.align_bodies(ru, mc[0]["name"], fl, fc[0]["name"], 0, False)
    b = bbox(ru)
    check("cilindro->cilindro: coassiali, quota assiale invariata (z=3)",
          near(b.Center.x, 0) and near(b.Center.y, 0) and near(b.ZMin, 3), al)
    ru_top = o.find_faces({"type": "plane", "normal": "z"}, ru)["faces"][0]["name"]
    expect_error("coppia non supportata (piano->cerchio)",
                 lambda: o.align_bodies(ru, ru_top, fl, fe[0]["name"]), "ValueError")

    o.set_body_placement(ru, 95, 0, 0, "Z", 0)
    ci = o.check_interference(ru, fl)
    check("ruota accanto: nessuna interferenza, distanza 30",
          not ci["interfere"] and near(ci["min_distance_mm"], 30), ci)
    o.set_parameter("interasse", 95, "mm", "distanza tra gli assi")
    o.link_to_parameter(ru, "Placement.Base.x", "interasse")
    o.set_parameter("interasse", 100, "mm", None)
    check("posizione collegata al parametro interasse", near(bbox(ru).Center.x, 100), bbox(ru).Center.x)
    expect_error("set_body_placement su posizione collegata",
                 lambda: o.set_body_placement(ru, 0, 0, 0), "PermissionError")
    expect_error("align_bodies su posizione collegata",
                 lambda: o.align_bodies(ru, mc[0]["name"], fl, fc[0]["name"]), "PermissionError")
    o.unlink_parameter(ru, "Placement.Base.x")
    o.set_body_placement(ru, 0, 0, 20, "Z", 0)
    check("dopo unlink: posizione di nuovo libera", near(bbox(ru).ZMin, 20))


def run_drawing():
    print("\n--- Messe in tavola (0.6.0)")
    import datetime
    o.new_document("TD")
    body = o.create_body("Piastra")["body"]
    sk = o.create_sketch(body, "XY_Plane")["sketch"]
    rect(sk, 0, 0, 120, 60)
    pad = o.pad(sk, 20, False, False, "Base")["feature"]["name"]
    o.set_parameter("spessore", 20, "mm", "spessore piastra")
    o.link_to_parameter(pad, "Length", "spessore")
    holes = circle_sketch(body, "XY_Plane", [(20, 15), (100, 15), (20, 45), (100, 45)], 3)
    o.pocket(holes, None, "through_all", False, True, "Fori")
    big = circle_sketch(body, "XY_Plane", [(60, 30)], 10)
    o.pocket(big, None, "through_all", False, True, "Foro")
    check("piastra con 5 fori", near(volume(body), 120 * 60 * 20 - 20 * PI * (4 * 9 + 100), 0.5),
          volume(body))

    expect_error("vista Front obbligatoria",
                 lambda: o.create_drawing(body, None, ["Top"]), "ValueError")
    expect_error("modello inesistente",
                 lambda: o.create_drawing(body, "A4_inesistente"), "ValueError")

    r = o.create_drawing(body)
    page = r["page"]
    views = {v["kind"]: v for v in r["views"]}
    check("create_drawing: tre viste Front, Top, Right", set(views) == {"Front", "Top", "Right"},
          list(views))
    check("scala automatica 1:1 su A4", r["scale"] == "1:1" and r["fits"], r["scale"])
    check("nessun problema di impaginazione", r["problems"] == [], r["problems"])
    f = r["fields"]
    check("cartiglio: titolo, autore, data, scala",
          f.get("title") == "Piastra" and f.get("creator") and f.get("scale") == "1:1"
          and f.get("date_of_issue") == datetime.date.today().strftime("%d/%m/%Y"), f)
    check("cartiglio: valori d'esempio svuotati",
          f.get("approval_person") == "" and f.get("part_material") == "", f)
    fb, tb, rb = (views[k]["box"] for k in ("Front", "Top", "Right"))
    check("proiezione europea: Top sotto Front, Right a sinistra",
          tb[3] < fb[1] and rb[2] < fb[0], (fb, tb, rb))
    check("riquadri delle viste con la scala 1:1",
          near(fb[2] - fb[0], 120) and near(fb[3] - fb[1], 20) and near(tb[3] - tb[1], 60),
          (fb, tb))

    top, front = views["Top"]["name"], views["Front"]["name"]
    fe = o.find_view_edges(top)
    kinds = sorted(e["kind"] for e in fe["edges"])
    check("find_view_edges: 4 linee e 5 cerchi nella vista dall'alto",
          kinds.count("line") == 4 and kinds.count("circle") == 5, kinds)
    dia = sorted(e["diameter"] for e in o.find_view_edges(top, "circle")["edges"])
    check("diametri dei cerchi 6 (x4) e 20", dia == [6, 6, 6, 6, 20], dia)
    vert = o.find_view_edges(front, "line", "vertical")["edges"]
    check("filtro orientamento: spigoli verticali lunghi 20",
          vert and all(near(e["length"], 20) for e in vert), vert)

    ad = o.auto_dimension(top)["dimensions"]
    vals = {(d["kind"], d["value"], d.get("count")) for d in ad}
    check("auto_dimension: ingombri 120 e 60, 4 fori da 6, foro da 20",
          vals == {("extent X", 120, None), ("extent Y", 60, None),
                   ("diameter", 6, 4), ("diameter", 20, 1)}, vals)
    raw = sorted(round(App.ActiveDocument.getObject(d["dimension"]).getRawValue(), 3) for d in ad)
    check("valori riportati uguali a quelli di TechDraw", raw == [6, 20, 60, 120], raw)
    txt = App.ActiveDocument.getObject([d for d in ad if d.get("count") == 4][0]["dimension"]).FormatSpec
    check("quota dei fori uguali con il numero (4x)", txt.startswith("4\u00d7"), ascii(txt))

    dy = o.add_dimension(front, "DistanceY", [vert[0]["id"]])
    check("add_dimension DistanceY = 20", near(dy["value"], 20), dy)
    horiz = o.find_view_edges(front, "line", "horizontal")["edges"][0]["id"]
    dl = o.add_dimension(front, "Distance", [horiz])
    check("add_dimension Distance su spigolo = 120", near(dl["value"], 120), dl)
    expect_error("riferimento inesistente", lambda: o.add_dimension(front, "Distance", ["Edge99"]),
                 "ValueError")
    expect_error("Diameter su una linea", lambda: o.add_dimension(front, "Diameter", [horiz]),
                 "ValueError")
    expect_error("tipo di quota non valido", lambda: o.add_dimension(front, "Lunghezza", [horiz]),
                 "ValueError")

    o.set_parameter("spessore", 25, "mm", None)
    App.ActiveDocument.recompute()
    v25 = o.find_view_edges(front, "line", "vertical")["edges"]
    check("vista aggiornata dal parametro (spessore 25)",
          v25 and all(near(e["length"], 25) for e in v25), v25)
    if not App.GuiUp:  # con la GUI il valore della quota si aggiorna in modo asincrono
        d25 = App.ActiveDocument.getObject(dy["dimension"]).getRawValue()
        check("quota aggiornata dal parametro (spessore 25)", near(d25, 25), d25)

    sec = o.add_section(top, "up", None, "A")
    check("add_section: sezione valida con geometria",
          sec["valid"] and len(App.ActiveDocument.getObject(sec["section"]).getVisibleEdges()) > 0, sec)
    sv = {v["name"]: v for v in sec["views"]}
    tcell, scell = sv[top]["cell"], sv[sec["section"]]["cell"]
    check("sezione accanto alla vista di base", abs(tcell[0] - scell[0]) + abs(tcell[1] - scell[1]) == 1,
          (tcell, scell))
    check("dopo la sezione nessun problema di impaginazione", sec["problems"] == [], sec["problems"])
    so = App.ActiveDocument.getObject(sec["section"])
    grp = App.ActiveDocument.getObject(r["group"])
    check("sezione con la scala delle altre viste", near(so.Scale, grp.Scale), (so.Scale, grp.Scale))

    lay = o.drawing_layout(page, "1:5")
    check("drawing_layout 1:5: scala e cartiglio aggiornati",
          lay["scale"] == "1:5" and App.ActiveDocument.getObject(page).Template.EditableTexts["scale"] == "1:5",
          lay["scale"])
    lay = o.drawing_layout(page, "auto")
    check("drawing_layout auto: di nuovo la scala automatica", lay["scale"] == sec["scale"],
          (lay["scale"], sec["scale"]))
    lay = o.drawing_layout(page, "5:1")
    check("scala troppo grande: problemi segnalati", not lay["fits"] and lay["problems"], lay["problems"])
    o.drawing_layout(page, "auto")

    tb_ = o.set_title_block(page, None, None, None, "S235JR", "CC-001")["fields"]
    check("set_title_block: materiale e numero", tb_["part_material"] == "S235JR"
          and tb_["drawing_number"] == "CC-001", tb_)
    expect_error("campo del cartiglio inesistente",
                 lambda: o.set_title_block(page, None, None, None, None, None, None, None, None,
                                           None, {"colore": "rosso"}), "ValueError")

    md = o.move_dimension(dy["dimension"], 5, -3)
    o.undo(1)
    back = App.ActiveDocument.getObject(dy["dimension"])
    check("move_dimension annullabile con undo",
          near(back.X.Value, md["x"] - 5) and near(back.Y.Value, md["y"] + 3), (back.X, md))

    ex = o.export_drawing(page, "tavole/piastra.dxf")
    check("export DXF", ex["bytes"] > 1000 and os.path.exists(ex["path"]), ex)
    expect_error("DXF esistente senza overwrite",
                 lambda: o.export_drawing(page, "tavole/piastra.dxf"), "FileExistsError")
    expect_error("export fuori dalla cartella di lavoro",
                 lambda: o.export_drawing(page, os.path.join(tempfile.gettempdir(), "x.dxf"), True),
                 "PermissionError")
    if not App.GuiUp:
        expect_error("PDF senza GUI rifiutato",
                     lambda: o.export_drawing(page, "tavole/piastra.pdf"), "RuntimeError")
    else:  # solo con la GUI (prova manuale)
        pdf = o.export_drawing(page, "tavole/piastra.pdf")
        check("export PDF (GUI)", pdf["bytes"] > 10000, pdf)
        shot = o.screenshot("page", page, 1200)
        check("screenshot della tavola (GUI)", len(shot.get("png_base64", "")) > 10000)

    st = o.get_state()
    check("get_state con tavole nel documento", st.get("ok", True) is not False, str(st)[:200])
    r3 = o.create_drawing(body, "A3_Landscape_ISO5457_minimal", ["Front", "Top", "Right"], "auto",
                          "Third angle", False, True, "Tavola terzo diedro")
    v3 = {v["kind"]: v for v in r3["views"]}
    fb, tb, rb = (v3[k]["box"] for k in ("Front", "Top", "Right"))
    check("terzo diedro: Top sopra Front, Right a destra", tb[1] > fb[3] and rb[0] > fb[2],
          (fb, tb, rb))
    check("vista isometrica presente e senza problemi",
          "Isometric" in v3 and r3["problems"] == [], r3["problems"])
    check("A3: scala piu' grande dell'A4", r3["scale"] in ("2:1", "1:1") and r3["fits"], r3["scale"])
    o.undo(1)
    check("undo di create_drawing elimina la tavola",
          App.ActiveDocument.getObject(r3["page"]) is None
          and App.ActiveDocument.getObject(page) is not None)


def run_drawing_threads():
    print("\n--- Tavole: filettature e quote (0.6.1)")
    o.new_document("TH")
    body = o.create_body("Piastra")["body"]
    sk = o.create_sketch(body, "XY_Plane")["sketch"]
    rect(sk, 0, 0, 120, 60)
    o.pad(sk, 15, False, False, "Base")
    hs = circle_sketch(body, "XY_Plane", [(8, 8), (112, 8), (8, 52), (112, 52)], 4)
    o.hole(hs, None, "M8x1.25", None, True, None, None, None, None, True, "Fori M8")
    fs = o.create_sketch(body, "XY_Plane", 15)["sketch"]
    o.add_geometry(fs, [{"type": "circle", "center": [60, 30], "r": 5}])
    o.hole(fs, None, "M10x1.0", 10, False, None, None, None, None, False, "Foro M10 cieco")
    r = o.create_drawing(body, None, None, "auto", "First angle", True, True)
    page = r["page"]
    views = {v["kind"]: v["name"] for v in r["views"]}
    top = views["Top"]
    tv = App.ActiveDocument.getObject(top)
    circ = o.find_view_edges(top, "circle")["edges"]
    th = sorted(e.get("thread", "-") for e in circ)
    check("find_view_edges riconosce i fori filettati", th == ["M10×1", "M8", "M8", "M8", "M8"], ascii(th))
    ad = o.auto_dimension(top)
    kinds = {d["kind"]: d for d in ad["dimensions"]}
    check("auto_dimension: 4x M8 e M10x1 al posto dei diametri di preforatura",
          "thread M8" in kinds and kinds["thread M8"]["count"] == 4 and "thread M10×1" in kinds
          and not any(k == "diameter" for k in kinds), ascii(list(kinds)))
    d8 = App.ActiveDocument.getObject(kinds["thread M8"]["dimension"])
    check("etichetta '4× M8' (testo imposto)", d8.Arbitrary and d8.FormatSpec == "4\u00d7 M8",
          ascii(d8.FormatSpec))
    check("foro cieco segnalato (profondita' non quotata)",
          any("M10" in w for w in ad.get("warnings", [])), ad.get("warnings"))
    arcs = sorted((round(c.Center.x, 1), round(c.Center.y, 1), round(c.Radius, 2)) for c in tv.CosmeticEdges)
    check("archi di 3/4 al diametro nominale (4 x r4, 1 x r5)",
          arcs == [(-52.0, -22.0, 4.0), (-52.0, 22.0, 4.0), (0.0, 0.0, 5.0), (52.0, -22.0, 4.0),
                   (52.0, 22.0, 4.0)], arcs)
    o.auto_dimension(top)
    check("archi non duplicati da una seconda auto_dimension", len(tv.CosmeticEdges) == 5,
          len(tv.CosmeticEdges))
    o.undo(1)

    m8 = [e for e in circ if e.get("thread") == "M8"]
    one = o.add_dimension(top, "Diameter", [m8[0]["id"]])
    check("add_dimension su un foro filettato: designazione M8", one.get("thread") == "M8", one)
    bottom = sorted([e for e in m8 if e["center"][1] < 0], key=lambda e: e["center"][0])
    dx = o.add_dimension(top, "DistanceX", [bottom[0]["id"], bottom[1]["id"]])
    raw = App.ActiveDocument.getObject(dx["dimension"]).getRawValue()
    check("distanza tra due fori = interasse 104 (anche per TechDraw)",
          near(dx["value"], 104) and near(raw, 104) and dx.get("refs_used", [""])[0].startswith("Vertex"),
          (dx, raw))
    expect_error("distanza con un solo cerchio rifiutata",
                 lambda: o.add_dimension(top, "DistanceX", [bottom[0]["id"]]), "ValueError")
    right = sorted([e for e in m8 if e["center"][0] > 0], key=lambda e: e["center"][1])
    dy = o.add_dimension(top, "DistanceY", [right[0]["id"], right[1]["id"]])
    pos = (App.ActiveDocument.getObject(dy["dimension"]).X.Value,)
    o.undo(1)
    dy2 = o.add_dimension(top, "DistanceY", [right[0]["id"], right[1]["id"]])
    check("dopo undo la quota torna nella prima fila libera",
          near(App.ActiveDocument.getObject(dy2["dimension"]).X.Value, pos[0]) and near(dy2["value"], 44),
          (pos, App.ActiveDocument.getObject(dy2["dimension"]).X.Value))
    lay = o.drawing_layout(page, "same")
    check("impaginazione senza problemi dopo drawing_layout 'same'", lay["problems"] == [],
          lay["problems"])

    # tre quote verticali sul lato destro: lo spazio verso la vista accanto cresce
    before = {v["name"]: v["box"] for v in lay["views"]}
    tv_ = App.ActiveDocument.getObject(top)
    pos_before = (tv_.X.Value, tv_.Y.Value)
    warn = None
    for _ in range(3):
        warn = o.add_dimension(top, "DistanceY", [right[0]["id"], right[1]["id"]]).get("layout_warning") or warn
    check("add_dimension non sposta le viste (0.6.4)",
          (tv_.X.Value, tv_.Y.Value) == pos_before, ((tv_.X.Value, tv_.Y.Value), pos_before))
    check("quote che chiedono spazio: avviso con i problemi", warn and warn["problems"], warn)
    lay2 = o.drawing_layout(page, "same")
    after = {v["name"]: v["box"] for v in lay2["views"]}
    iso = views["Isometric"]
    gap = after[iso][0] - after[top][2] if after[iso][0] > after[top][2] else None
    check("piu' quote sul lato: le viste si allontanano",
          lay2["problems"] == [] and (gap is None or gap > 22 + 1e-6)
          and before != after, (gap, lay2["problems"]))

    d = App.ActiveDocument.getObject(dy2["dimension"])
    tb = after[top]
    ib = after[iso]
    o.move_dimension(dy2["dimension"], (ib[0] + ib[2]) / 2 - ((tb[0] + tb[2]) / 2 + d.X.Value),
                     (ib[1] + ib[3]) / 2 - ((tb[1] + tb[3]) / 2 + d.Y.Value))
    lay3 = o.drawing_layout(page)
    check("quota spostata sulla vista accanto: problema segnalato",
          any("etichetta sulla vista" in p for p in lay3["problems"]), lay3["problems"])
    o.undo(1)

    sec = o.add_section(top, "up", None, "B")
    o.undo(1)
    lay4 = o.drawing_layout(page, "auto")
    check("undo della sezione: la tavola si reimpagina senza la vista eliminata",
          all(v["name"] != sec["section"] for v in lay4["views"]), [v["name"] for v in lay4["views"]])


def run_robustness():
    print("\n--- Diagnosi, annullamento automatico, coda, ricarica (0.6.2)")
    import threading
    import time
    import xmlrpc.client
    import claudecad_rpc as rpc
    import claudecad_state

    # modello: blocco 40x25 con spessore a parametro e raccordo r3 sugli spigoli superiori
    o.new_document("RB")
    body = o.create_body("Blocco")["body"]
    sk = o.create_sketch(body, "XY_Plane")["sketch"]
    o.add_geometry(sk, RECT)
    o.add_constraints(sk, RECT_C)
    pad = o.pad(sk, 10, False, False, "Base")["feature"]["name"]
    o.set_parameter("spessore", 10, "mm", "spessore")
    o.link_to_parameter(pad, "Length", "spessore")
    top = [e["name"] for e in o.find_edges({"type": "line", "z": 10}, None)["edges"]]
    fil = o.fillet(top, 3, "Raccordo", None)["feature"]["name"]
    v0 = volume(body)

    try:
        o.set_parameter("spessore", 2, "mm", None)
        check("parametro che rompe il raccordo: annullato", False, "nessun errore")
    except o.ModelError as e:
        d = e.details
        check("parametro che rompe il raccordo: annullato, causa = raccordo",
              d.get("rolled_back") and d["probable_cause"]["name"] == fil, d)
    p = {x["name"]: x["value"] for x in o.get_parameters()["parameters"]}
    check("dopo l'annullamento: parametro e volume invariati",
          near(p["spessore"], 10) and near(volume(body), v0), (p, volume(body), v0))
    check("dopo l'annullamento: nessun oggetto in errore", o.recompute()["ok"])

    r = o.set_parameter("spessore", 2, "mm", None, True)
    check("allow_errors: modifica mantenuta, ok=false, errore nuovo riportato",
          not r["ok"] and r["recompute"]["new_errors"][0]["name"] == fil, r.get("recompute"))
    r = o.set_parameter("spessore", 10, "mm", None)
    check("correzione: il raccordo passa tra i risolti",
          r["ok"] and any(x["name"] == fil for x in r["recompute"]["resolved"]), r.get("recompute"))
    r = o.set_parameter("spessore", 11, "mm", None)
    vv = r.get("recompute", {}).get("volumes_mm3", {}).get(body)
    check("volumi prima/dopo riportati", vv and vv[1] > vv[0], r.get("recompute"))
    o.set_parameter("spessore", 10, "mm", None)

    n_obj = len(App.ActiveDocument.Objects)
    try:
        o.fillet([top[0]], 30, "Troppo", None)
        check("feature nata non valida: annullata", False, "nessun errore")
    except o.ModelError as e:
        check("feature nata non valida: annullata e non presente nel documento",
              len(App.ActiveDocument.Objects) == n_obj, e.details.get("new_errors"))

    nc = App.ActiveDocument.getObject(sk).ConstraintCount
    try:
        o.add_constraints(sk, [{"type": "DistanceX", "args": [0, 1, 0, 2, 30], "name": "doppia"}])
        check("vincolo in conflitto: annullato", False, "nessun errore")
    except o.ModelError as e:
        sk_info = e.details["probable_cause"].get("sketch", {})
        check("vincolo in conflitto: annullato, conflitti riportati nella causa",
              App.ActiveDocument.getObject(sk).ConstraintCount == nc and sk_info.get("conflicting"),
              e.details["probable_cause"])

    res = rpc._error_result(o.ModelError("prova", {"rolled_back": True, "new_errors": []}))
    check("errore di modello trasmesso come dati strutturati",
          res["ok"] is False and res["rolled_back"] is True and "trace" not in res, res)

    # --- coda: server reale su una porta di prova, svuotata a mano (niente QTimer)
    # Dentro la GUI con l'addon installato il server dell'addon e' gia' attivo
    # (porta 9877, svuotato dal QTimer): va fermato, altrimenti start() non apre la
    # porta di prova e il QTimer esegue le chiamate che il test vuole far scadere.
    addon_server = rpc._server is not None
    if addon_server:
        rpc.stop()
    queue_timeout0 = rpc.QUEUE_TIMEOUT_S
    rpc.QUEUE_TIMEOUT_S = 0.5
    rpc.start(port=9898, use_timer=False)
    proxy = xmlrpc.client.ServerProxy("http://127.0.0.1:9898", allow_none=True)
    out = {}
    t = threading.Thread(target=lambda: out.setdefault("r", proxy.set_parameter("spessore", 12, "mm", None)))
    t.start()
    t.join(5)
    check("attesa in coda scaduta: chiamata annullata", out.get("r", {}).get("cancelled"), out)
    rpc._drain()
    p = {x["name"]: x["value"] for x in o.get_parameters()["parameters"]}
    check("la chiamata annullata non viene eseguita dopo", near(p["spessore"], 10), p)

    def slow():
        time.sleep(1.0)
        return {"ok": True, "slow": True}
    o.slow_test_op = slow
    rpc.RUN_TIMEOUTS["slow_test_op"] = 0.3
    rpc.QUEUE_TIMEOUT_S = 5.0
    out = {}
    t = threading.Thread(target=lambda: out.setdefault("r", rpc._in_main("slow_test_op")()))
    t.start()
    seen = {}
    def watch():
        time.sleep(0.5)
        seen["s"] = proxy.status()
    w = threading.Thread(target=watch)
    w.start()
    while t.is_alive():
        rpc._drain()
        time.sleep(0.02)
    w.join(5)
    r = out.get("r", {})
    check("operazione oltre il limite: risposta 'running' con call_id",
          r.get("running") and r.get("call_id"), r)
    s = seen.get("s", {})
    check("status risponde mentre FreeCAD e' occupato e indica l'operazione",
          s.get("current", {}) and s["current"]["name"] == "slow_test_op"
          and s["gui_responsive"] is False, s)
    s2 = proxy.status(r.get("call_id"))
    check("status(call_id) restituisce il risultato arrivato dopo",
          (s2.get("result") or {}).get("slow") is True, s2.get("result"))
    check("storico delle chiamate in status",
          any(h["name"] == "slow_test_op" for h in s2["history"]), s2["history"])
    check("addon_version risponde senza coda", proxy.addon_version() == o.VERSION)
    check("durata dell'operazione nel risultato (elapsed_s)",
          (s2.get("result") or {}).get("elapsed_s", 0) >= 0.9, s2.get("result"))
    out = {}
    t = threading.Thread(target=lambda: out.setdefault("r", rpc._in_main("slow_test_op")()))
    t.start()
    got = {}
    def poll():
        while "r" not in out:
            time.sleep(0.02)
        t0 = time.time()
        got["s"] = proxy.status(out["r"]["call_id"], 3)
        got["dt"] = time.time() - t0
    pt = threading.Thread(target=poll)
    pt.start()
    while pt.is_alive():
        rpc._drain()
        time.sleep(0.02)
    check("status(call_id, wait_s) aspetta la fine dell'operazione e la restituisce",
          (got["s"].get("result") or {}).get("slow") is True and got["dt"] < 2.5, (got.get("dt"), got["s"].get("result")))

    # --- ricarica
    seq_before = claudecad_state.next_seq[0]
    session = o.SESSION
    o.update_plan("prova ricarica", [{"id": "1", "title": "pad prova"}])
    o.set_step_status("1", "in_progress", None, None)
    s2k = o.create_sketch(body, "XY_Plane", 10)["sketch"]
    o.add_geometry(s2k, [{"type": "circle", "center": [20, 12], "r": 3}])
    o.pocket(s2k, 3, "length", False, False, "Tasca")
    o.set_step_status("1", "done", ["Tasca"], None)
    out = {}
    t = threading.Thread(target=lambda: out.setdefault("r", proxy.reload_addon()))
    t.start()
    while t.is_alive():
        rpc._drain()
        time.sleep(0.02)
    import claudecad_ops as o2
    rr = out.get("r", {})
    check("reload_addon: ricaricati ops e tavole, stessa sessione",
          rr.get("ok") and "claudecad_ops" in rr.get("reloaded", []) and rr.get("session") == session
          and o2.SESSION == session, rr)
    check("dopo la ricarica la numerazione continua", claudecad_state.next_seq[0] >= seq_before,
          (claudecad_state.next_seq[0], seq_before))
    rb = o2.rollback_to_step("1", False)
    check("annullamento di un passo creato prima della ricarica",
          App.ActiveDocument.getObject("Tasca") is None and "1" in rb["reset_steps"], rb)
    ok_call = {}
    t = threading.Thread(target=lambda: ok_call.setdefault("r", proxy.get_parameters()))
    t.start()
    while t.is_alive():
        rpc._drain()
        time.sleep(0.02)
    check("dopo la ricarica il server usa il codice nuovo",
          ok_call.get("r", {}).get("ok") is True, ok_call)
    def via_rpc(fn):
        box = {}
        th = threading.Thread(target=lambda: box.setdefault("r", fn()))
        th.start()
        while th.is_alive():
            rpc._drain()
            time.sleep(0.02)
        return box.get("r", {})
    gp = via_rpc(lambda: proxy.get_plan(5))
    up = via_rpc(lambda: proxy.update_plan("fase via rpc", [{"id": "1", "title": "nuovo"}], True))
    check("get_plan(log_limit) e update_plan(new_phase) via XML-RPC",
          gp.get("ok") and len(gp.get("log", [])) <= 5 and up.get("ok") and up.get("new_phase"), (gp, up))
    rpc._queue.put(rpc._Call("finta", lambda: None, ()))
    expect_error("ricarica rifiutata con chiamate in coda", rpc.reload_addon, "RuntimeError")
    rpc._drain()
    rpc.stop()
    rpc.QUEUE_TIMEOUT_S = queue_timeout0
    rpc.RUN_TIMEOUTS.pop("slow_test_op", None)
    if addon_server:
        rpc.start()  # di nuovo il server dell'addon, come prima dei test


def run_limits_063():
    print("\n--- Spigoli degeneri, smussi concentrici, scala, nomi (0.6.3)")
    o.new_document("L63")
    body = o.create_body("Blocco")["body"]
    sk = o.create_sketch(body, "XY_Plane")["sketch"]
    rect(sk, 0, 0, 40, 30)
    o.pad(sk, 20, False, False, "Base")
    edges = [e["name"] for e in o.find_edges({}, None)["edges"]]
    o.fillet(edges, 3, "Raccordi", None)
    try:
        fe = o.find_edges({}, None)
        ok = True
    except Exception as e:
        fe, ok = {"error": str(e)}, False
    check("find_edges dopo raccordi che si incontrano nei vertici",
          ok and fe.get("degenerated_skipped", 0) > 0 and fe["total_edges"] == fe["count"], fe if not ok else
          {k: fe[k] for k in ("total_edges", "count")} | {"deg": fe.get("degenerated_skipped")})
    ff = o.find_faces({}, None)
    kinds = {f["type"] for f in ff["faces"]}
    check("find_faces: facce sferiche dei vertici raccordati riconosciute",
          "sphere" in kinds and "plane" in kinds and "cylinder" in kinds, kinds)
    sph = [f["name"] for f in ff["faces"] if f["type"] == "sphere"][0]
    o.create_body("Altro")
    s2 = o.create_sketch("Body001", "XY_Plane")["sketch"]
    rect(s2, 0, 0, 10, 10)
    o.pad(s2, 5, False, False, "Cubetto")
    top2 = o.find_faces({"type": "plane", "normal": "z"}, "Body001")["faces"][0]["name"]
    expect_error("align_bodies su faccia sferica: errore chiaro",
                 lambda: o.align_bodies("Body001", top2, body, sph), "ValueError")

    # piastra con fori smussati: una quota per foro, anelli elencati
    o.new_document("SM")
    body = o.create_body("Piastra")["body"]
    sk = o.create_sketch(body, "XY_Plane")["sketch"]
    rect(sk, 0, 0, 100, 50)
    o.pad(sk, 10, False, False, "Base")
    holes = circle_sketch(body, "XY_Plane", [(15, 15), (85, 15), (15, 35), (85, 35)], 4)
    o.pocket(holes, None, "through_all", False, True, "Fori")
    rims = [e["name"] for e in o.find_edges({"type": "circle", "z": 10, "radius": 4}, None)["edges"]]
    o.chamfer(rims, 1, None, None, "Smussi", None)
    d = o.create_drawing(body)
    views = {v["kind"]: v["name"] for v in d["views"]}
    scale0 = d["scale"]
    ad = o.auto_dimension(views["Top"])
    dias = [x for x in ad["dimensions"] if x["kind"] == "diameter"]
    check("fori smussati: una sola quota di diametro (4x 8)",
          len(dias) == 1 and near(dias[0]["value"], 8) and dias[0]["count"] == 4, ad["dimensions"])
    check("anelli degli smussi elencati come non quotati",
          len(ad.get("concentric_not_dimensioned", [])) == 4, ad.get("concentric_not_dimensioned"))
    o.undo(1)
    ad2 = o.auto_dimension(views["Top"], False, True)
    check("include_concentric: quotati anche gli anelli",
          len([x for x in ad2["dimensions"] if x["kind"] == "diameter"]) == 2, ad2["dimensions"])

    # tante quote: la scala non cambia
    right = sorted([e for e in o.find_view_edges(views["Top"], "circle")["edges"]
                    if e["center"][0] > 0 and e["diameter"] < 9], key=lambda e: e["center"][1])
    last = {}
    for _ in range(12):
        last = o.add_dimension(views["Top"], "DistanceY", [right[0]["id"], right[1]["id"]])
    lay = o.drawing_layout(d["page"])
    check("molte quote: la scala resta quella iniziale", lay["scale"] == scale0, (lay["scale"], scale0))
    check("quote che non entrano: avviso invece del cambio di scala",
          "layout_warning" in last and "NON" in last["layout_warning"]["advice"], last.get("layout_warning"))

    # nomi e visibilita'
    pad = [x.Name for x in App.ActiveDocument.Objects if x.TypeId == "PartDesign::Pad"][0]
    r = o.rename_object(pad, "Piastra base")
    check("rename_object: etichetta nuova, nome interno invariato",
          App.ActiveDocument.getObject(pad).Label == "Piastra base" and r["name"] == pad, r)
    o.undo(1)
    check("rename_object annullabile", App.ActiveDocument.getObject(pad).Label == "Base")
    dp = o.create_datum_plane(body, "XY_Plane", 5, 0, 0, "Riferimento")["plane"]
    o.set_visibility([dp], False)
    check("set_visibility nasconde il piano", App.ActiveDocument.getObject(dp).Visibility is False)

    # cancellazione della tavola
    page = d["page"]
    n_model = len([x for x in App.ActiveDocument.Objects if not x.TypeId.startswith("TechDraw::")])
    vol = volume(body)
    dd = o.delete_drawing(page)
    left = [x.Name for x in App.ActiveDocument.Objects if x.TypeId.startswith("TechDraw::")]
    check("delete_drawing: nessun oggetto TechDraw rimasto, modello intatto",
          not left and near(volume(body), vol) and
          len([x for x in App.ActiveDocument.Objects if not x.TypeId.startswith("TechDraw::")]) == n_model,
          (left, dd))
    o.undo(1)
    check("delete_drawing annullabile", App.ActiveDocument.getObject(page) is not None)

    # 0.6.4: squadratura spostata (tavola creata su un altro PC) e viste non toccate
    import claudecad_drawing as dr
    pg = App.ActiveDocument.getObject(page)
    from types import SimpleNamespace as NS
    win = r"C:\Program Files\FreeCAD 1.1\data\Mod\TechDraw\Templates\ISO\A4_Landscape_ISO5457_minimal.svg"
    fake = NS(Name="Finta", Template=NS(Template=win, PageResult=pg.Template.PageResult))
    fake2 = NS(Name="Finta", Template=NS(Template=win, PageResult=""))
    p1, p2 = dr._page_template_path(fake), dr._page_template_path(fake2)
    check("percorso della squadratura di un altro PC: copia nel documento o modello omonimo",
          os.path.exists(p1) and os.path.basename(p2) == "A4_Landscape_ISO5457_minimal.svg", (p1, p2))
    spec = dr._load(App.ActiveDocument, pg)
    dr._layout(App.ActiveDocument, pg, spec, spec["scale"])
    App.ActiveDocument.recompute()
    dr._layout(App.ActiveDocument, pg, spec, spec["scale"])
    touched = [x.Name for x in App.ActiveDocument.Objects
               if x.TypeId.startswith("TechDraw::DrawProj") and "Touched" in x.State]
    check("reimpaginazione identica: nessuna vista segnata da ricalcolare", not touched, touched)


def run_assembly_070():
    print("\n--- Assiemi con vincoli (0.7.0)")
    import claudecad_assembly as ca
    o.new_document("AS")
    doc = App.ActiveDocument
    fl = o.create_body("Flangia")["body"]
    fpad = ring(fl, 40, 15, 10, "Disco")
    ru = o.create_body("Ruota")["body"]
    ring(ru, 25, 15, 8, "Corona")
    o.set_body_placement(ru, 100, 0, 0, "Z", 0)
    expect_error("add_part senza assieme", lambda: o.add_part(fl), "ValueError")
    a = o.create_assembly("Gruppo")
    p1 = o.add_part(fl)
    p2 = o.add_part(ru)
    p3 = o.add_part(ru)
    check("add_part: etichette uniche e copie contate",
          (p1["label"], p2["label"], p3["label"]) == ("Flangia_1", "Ruota_1", "Ruota_2")
          and p3["copies_of_body"] == 2, (p1, p2, p3))
    check("add_part: Body originale nascosto, Link nella posizione del Body",
          doc.getObject(ru).Visibility is False
          and near(doc.getObject(p2["part"]).Placement.Base.x, 100))
    o.ground_part("Flangia_1")
    fe = o.find_edges({"type": "circle", "radius": 15, "z": 10}, fl)["edges"][0]["name"]
    re_ = o.find_edges({"type": "circle", "radius": 15, "z": 0}, ru)["edges"][0]["name"]
    r = o.add_joint("Revolute", "Flangia_1", fe, "Ruota_1", re_)
    pl = doc.getObject(p2["part"]).Placement.Base
    check("Revolute: ruota coassiale e appoggiata sulla flangia (z=10)",
          r["check"]["ok"] and near(pl.x, 0) and near(pl.y, 0) and near(pl.z, 10), (r["check"], pl))
    check("prova preventiva eseguita in un processo separato", r["dry_run"]["result"] == "ok",
          r["dry_run"])
    check("pezzo non collegato al fisso segnalato", r["not_connected_to_ground"] == ["Ruota_2"],
          r["not_connected_to_ground"])

    n_j = len(ca._joints(doc.getObject(a["assembly"])))
    expect_error("Distance tra due cerchi rifiutato subito",
                 lambda: o.add_joint("Distance", "Flangia_1", fe, "Ruota_2", re_, 5), "ValueError")
    outer = o.find_edges({"type": "circle", "radius": 40, "z": 0}, fl)["edges"][0]["name"]
    try:
        o.add_joint("Fixed", "Flangia_1", outer, "Ruota_1", re_)
        check("vincolo in conflitto: rifiutato dalla prova preventiva", False, "nessun errore")
    except o.ModelError as e:
        check("vincolo in conflitto: rifiutato dalla prova preventiva, documento intatto",
              e.details.get("dry_run", {}).get("violated")
              and len(ca._joints(doc.getObject(a["assembly"]))) == n_j, e.details)

    # protezione dai crash: la prova in un processo separato deve accorgersi del crash
    # del solutore e rifiutare il vincolo. Il crash e' simulato (uscita del processo nella
    # fase di soluzione) perche' quello reale dipende dalla piattaforma: su Linux il caso
    # Distance tra cerchi esterni fa crashare FreeCAD 1.1.3, su Windows no.
    ro = o.find_edges({"type": "circle", "radius": 25, "z": 0}, ru)["edges"][0]["name"]
    ca._TEST_SIMULATE_CRASH = True
    try:
        o.add_joint("Fixed", "Flangia_1", fe, "Ruota_2", re_, skip_dry_run=False)
        check("crash simulato del solutore intercettato dalla prova preventiva", False, "nessun errore")
    except o.ModelError as e:
        check("crash simulato del solutore intercettato dalla prova preventiva (FreeCAD intatto)",
              "crash" in str(e) and len(ca._joints(doc.getObject(a["assembly"]))) == n_j, str(e))
    finally:
        ca._TEST_SIMULATE_CRASH = False
    # solutore senza soluzione (codice -1): vincolo rifiutato se non verificabile,
    # accettato se la verifica geometrica lo conferma
    saved_solve, saved_checks = ca._solve, ca.check_joints
    ca._solve = lambda asm: -1
    try:
        ca.check_joints = lambda asm: [dict(c, ok=None, detail="simulato") for c in saved_checks(asm)]
        try:
            o.add_joint("Revolute", "Flangia_1", fe, "Ruota_2", re_, skip_dry_run=True)
            check("solutore senza soluzione e vincolo non verificabile: rifiutato", False, "nessun errore")
        except o.ModelError as e:
            check("solutore senza soluzione e vincolo non verificabile: rifiutato, documento intatto",
                  e.details.get("solver_code") == -1
                  and len(ca._joints(doc.getObject(a["assembly"]))) == n_j, e.details)
        ca.check_joints = saved_checks
        r = o.add_joint("Revolute", "Flangia_1", fe, "Ruota_2", re_, skip_dry_run=True)
        check("solutore con codice -1 ma vincolo verificato: accettato",
              r["solver_code"] == -1 and r["check"]["ok"] is True, r)
        o.undo(1)
    finally:
        ca._solve, ca.check_joints = saved_solve, saved_checks
    # caso reale, senza il rifiuto preventivo: crash intercettato oppure vincolo valido
    saved = ca._KNOWN_CRASH
    ca._KNOWN_CRASH = set()
    try:
        r = o.add_joint("Distance", "Flangia_1", outer, "Ruota_1", ro, 0)
        ok_joint = r.get("check", {}).get("ok")
        o.undo(1)
        check("Distance tra cerchi esterni: nessun crash su questa piattaforma, vincolo verificato e annullato",
              ok_joint and len(ca._joints(doc.getObject(a["assembly"]))) == n_j, r)
    except o.ModelError as e:
        check("Distance tra cerchi esterni: rifiutato (crash, conflitto o solutore senza soluzione), "
              "FreeCAD intatto", e.details.get("rolled_back")
              and len(ca._joints(doc.getObject(a["assembly"]))) == n_j, str(e))
    finally:
        ca._KNOWN_CRASH = saved

    o.set_parameter("sp", 10, "mm", None)
    o.link_to_parameter(fpad, "Length", "sp")
    o.set_parameter("sp", 20, "mm", None)
    check("parametro della flangia: la ruota vincolata la segue (z=20)",
          near(doc.getObject(p2["part"]).Placement.Base.z, 20), doc.getObject(p2["part"]).Placement)

    ft = o.find_faces({"type": "plane", "normal": "z", "z": 20}, fl)["faces"][0]["name"]
    rb = o.find_faces({"type": "plane", "normal": "-z", "z": 0}, ru)["faces"][0]["name"]
    o.set_parameter("gioco", 5, "mm", None)
    r = o.add_joint("Distance", "Flangia_1", ft, "Ruota_2", rb, "gioco")
    check("Distance tra facce collegata al parametro", r["check"]["ok"] and r.get("expression"), r)
    o.set_parameter("gioco", 8, "mm", None)
    chk = {c["label"]: c for c in o.get_assembly()["joints"]}
    check("parametro della distanza: vincolo aggiornato a 8 mm",
          chk[r["label"]]["ok"] and "8.0000" in chk[r["label"]]["detail"], chk[r["label"]])

    bom = o.bill_of_materials()
    q = {i["label"]: i["quantity"] for i in bom["items"]}
    check("distinta base: 1 flangia, 2 ruote", q == {"Flangia": 1, "Ruota": 2} and bom["total_parts"] == 3, q)

    o.undo(1)
    o.undo(1)
    check("undo del vincolo Distance", r["joint"] not in [j.Name for j in ca._joints(doc.getObject(a["assembly"]))])

    # interferenza: seconda ruota fissata dentro il materiale della flangia
    fin = o.find_edges({"type": "circle", "radius": 15, "z": 0}, fl)["edges"][0]["name"]
    r = o.add_joint("Fixed", "Flangia_1", fin, "Ruota_2", re_)
    check("interferenza tra pezzi segnalata", any(i["part_b"] == "Ruota_2" or i["part_a"] == "Ruota_2"
                                                    for i in r["interferences"]), r["interferences"])
    sa = o.solve_assembly()
    check("solve_assembly: nessun vincolo violato, nessun pezzo libero",
          sa["violated"] == [] and sa["not_connected_to_ground"] == [], sa)


try:
    run()
    run_params()
    run_features()
    run_plan()
    run_plan_080()
    run_try_081()
    run_features_090()
    run_text_091()
    run_assembly()
    run_drawing()
    run_drawing_threads()
    run_robustness()
    run_limits_063()
    run_assembly_070()
    run_assembly_100()
    run_gears_110()
    run_delete_111()
    run_exploded_112()
except Exception:
    traceback.print_exc()
    results.append(("eccezione non prevista", False, ""))
finally:
    shutil.rmtree(WORKDIR, ignore_errors=True)

failed = [r for r in results if not r[1]]
print(f"\n{len(results) - len(failed)}/{len(results)} test superati")
sys.stdout.flush()
os._exit(1 if failed else 0)
