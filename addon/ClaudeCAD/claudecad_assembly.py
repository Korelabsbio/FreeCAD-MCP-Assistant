"""Assiemi con vincoli (0.7.0), sul modulo Assembly di FreeCAD 1.1.

Verificato con FreeCAD 1.1.3:
- i Body entrano nell'assieme come App::Link; i nomi FaceN/EdgeN sono quelli
  di find_faces/find_edges; la posizione del pezzo e' la Placement del Link;
- AssemblyObject.solve() puo' restituire 0 anche se un vincolo resta violato:
  ogni vincolo viene quindi verificato a parte (check_joints);
- alcuni vincoli fanno crashare FreeCAD dentro il solutore (per esempio
  Distanza tra due spigoli circolari): ogni vincolo nuovo viene prima provato in
  un FreeCADCmd separato su una copia del documento (prova preventiva).
"""
import json
import math
import os
import subprocess
import tempfile
import time

import FreeCAD as App


class _Ops:
    """Accesso pigro a claudecad_ops (che importa questo modulo alla fine)."""

    def __getattr__(self, name):
        import claudecad_ops
        return getattr(claudecad_ops, name)


o = _Ops()

JOINT_TYPES = ("Fixed", "Revolute", "Cylindrical", "Slider", "Ball", "Distance",
               "Parallel", "Perpendicular", "Angle")
VALUE_PROP = {"Distance": "Distance", "Angle": "Angle"}
TOL_POS = 1e-3   # mm
TOL_ANG = 1e-3   # rad
DRYRUN_TIMEOUT_S = 120
DIR = os.path.dirname(os.path.abspath(__file__))


# ---------------------------------------------------------------- utilita'

def _assembly(name=None):
    doc = o._doc()
    if name:
        a = o._obj(name)
        if a.TypeId != "Assembly::AssemblyObject":
            raise ValueError(f"{name} non e' un assieme")
        return a
    asms = [x for x in doc.Objects if x.TypeId == "Assembly::AssemblyObject"]
    if len(asms) != 1:
        raise ValueError(f"il documento ha {len(asms)} assiemi: indica quale con assembly"
                         if asms else "nessun assieme nel documento: usa create_assembly")
    return asms[0]


def _joint_group(asm):
    for x in asm.Group:
        if x.TypeId == "Assembly::JointGroup":
            return x
    return asm.newObject("Assembly::JointGroup", "Joints")


def _parts(asm):
    return [x for x in asm.Group if x.TypeId == "App::Link"]


def _part(asm, name):
    """Pezzo dell'assieme per nome del Link, etichetta, o nome del Body collegato."""
    for x in _parts(asm):
        if name in (x.Name, x.Label) or (x.LinkedObject is not None and
                                          name in (x.LinkedObject.Name, x.LinkedObject.Label)):
            return x
    raise ValueError(f"'{name}' non e' un pezzo dell'assieme {asm.Label}: usa add_part")


def _joints(asm):
    jg = _joint_group(asm)
    return [j for j in jg.Group if hasattr(j, "JointType")]


def _grounded(asm):
    jg = _joint_group(asm)
    return [j.ObjectToGround for j in jg.Group if hasattr(j, "ObjectToGround")
            and j.ObjectToGround is not None]


def _gui():
    return bool(getattr(App, "GuiUp", False))


def _elem_kind(ref):
    sub = ref[1][0] if ref and len(ref) == 2 and ref[1] else ""
    for k in ("Face", "Edge", "Vertex"):
        if sub.split(".")[-1].startswith(k):
            return k.lower()
    return "other"


def _value(j, prop):
    v = getattr(j, prop)
    return float(getattr(v, "Value", v))


# ---------------------------------------------------------------- verifica dei vincoli

def check_joint(j):
    """Verifica geometrica di un vincolo dopo la soluzione. ok: True, False, oppure
    None se il tipo o la combinazione di riferimenti non e' verificabile."""
    import UtilsAssembly
    info = {"joint": j.Name, "label": j.Label, "type": j.JointType}
    try:
        p1 = UtilsAssembly.getJcsGlobalPlc(j.Placement1, j.Reference1)
        p2 = UtilsAssembly.getJcsGlobalPlc(j.Placement2, j.Reference2)
    except Exception as e:  # riferimenti rotti
        info.update(ok=False, detail=f"riferimenti non validi: {e}")
        return info
    z1 = p1.Rotation.multVec(App.Vector(0, 0, 1))
    z2 = p2.Rotation.multVec(App.Vector(0, 0, 1))
    d = p2.Base - p1.Base
    dist = d.Length
    cosz = max(-1.0, min(1.0, z1.dot(z2)))
    ang = math.acos(abs(cosz))  # 0 = assi paralleli (anche se opposti)
    off_axis = (d - z1 * d.dot(z1)).Length  # distanza di p2 dall'asse di p1
    t = j.JointType
    ok, detail = None, ""
    if t in ("Fixed", "Revolute"):
        ok = dist < TOL_POS and ang < TOL_ANG
        detail = f"scostamento {dist:.4f} mm, angolo tra gli assi {math.degrees(ang):.3f} gradi"
    elif t in ("Cylindrical", "Slider"):
        ok = off_axis < TOL_POS and ang < TOL_ANG
        detail = f"distanza dall'asse {off_axis:.4f} mm, angolo {math.degrees(ang):.3f} gradi"
    elif t == "Ball":
        ok = dist < TOL_POS
        detail = f"scostamento {dist:.4f} mm"
    elif t == "Parallel":
        ok = ang < TOL_ANG
        detail = f"angolo tra gli assi {math.degrees(ang):.3f} gradi"
    elif t == "Perpendicular":
        ok = abs(cosz) < TOL_ANG
        detail = f"angolo {math.degrees(math.acos(abs(cosz))):.3f} gradi"
    elif t == "Angle":
        want = abs(_value(j, "Angle"))
        got = math.degrees(math.acos(cosz))
        ok = min(abs(got - want), abs((180 - got) - want)) < math.degrees(TOL_ANG) * 10
        detail = f"angolo {got:.3f} gradi (richiesto {want:g})"
    elif t == "Distance":
        want = abs(_value(j, "Distance"))
        k1, k2 = _elem_kind(j.Reference1), _elem_kind(j.Reference2)
        if k1 == k2 == "face" and ang < TOL_ANG:
            got = abs(d.dot(z1))
            ok = abs(got - want) < TOL_POS
            detail = f"distanza tra le facce {got:.4f} mm (richiesta {want:g})"
        elif k1 == k2 == "vertex":
            ok = abs(dist - want) < TOL_POS
            detail = f"distanza {dist:.4f} mm (richiesta {want:g})"
        else:
            detail = "combinazione di riferimenti non verificabile"
    else:
        detail = "tipo non verificabile"
    info["ok"] = ok
    info["detail"] = detail
    return info


def check_joints(asm):
    return [check_joint(j) for j in _joints(asm)]


def violations(doc):
    """{nome vincolo: dettaglio} dei vincoli violati in tutti gli assiemi del
    documento; usato dalla diagnosi delle transazioni."""
    out = {}
    for a in doc.Objects:
        if a.TypeId != "Assembly::AssemblyObject":
            continue
        try:
            for c in check_joints(a):
                if c["ok"] is False:
                    out[c["joint"]] = c
        except Exception:
            pass
    return out


def _interferences(asm):
    parts = [p for p in _parts(asm) if not p.Shape.isNull()]
    out = []
    for i, a in enumerate(parts):
        for b in parts[i + 1:]:
            try:
                common = a.Shape.common(b.Shape)
                vol = common.Volume if not common.isNull() else 0.0
            except Exception:
                continue
            if vol > 1e-6:
                out.append({"part_a": a.Label, "part_b": b.Label, "common_volume_mm3": o._r(vol)})
    return out


def _report(asm, code=None):
    checks = check_joints(asm)
    grounded = {g.Name for g in _grounded(asm)}
    free = []
    for p in _parts(asm):
        if p.Name in grounded:
            continue
        try:
            if not asm.isPartConnected(p):
                free.append(p.Label)
        except Exception:
            pass
    res = {
        "assembly": asm.Name,
        "parts": [{"part": p.Name, "label": p.Label, "body": p.LinkedObject.Name
                   if p.LinkedObject else None, "grounded": p.Name in grounded,
                   "placement": o._placement_info(p.Placement)} for p in _parts(asm)],
        "joints": checks,
        "violated": [c for c in checks if c["ok"] is False],
        "unverified": [c["label"] for c in checks if c["ok"] is None],
        "not_connected_to_ground": free,
        "interferences": _interferences(asm),
    }
    if code is not None:
        res["solver_code"] = code
    if not grounded:
        res["warning"] = "nessun pezzo fisso: usa ground_part"
    return res


# ---------------------------------------------------------------- creazione dei vincoli

def _make_joint(doc, asm, jtype, part1, ref1, part2, ref2, value):
    """Crea il vincolo; usata sia in FreeCAD sia nella prova preventiva."""
    import JointObject
    jg = _joint_group(asm)
    j = jg.newObject("App::FeaturePython", jtype)
    JointObject.Joint(j, JointObject.JointTypes.index(jtype))
    if _gui():
        try:
            JointObject.ViewProviderJoint(j.ViewObject)
        except Exception:
            pass
    if value is not None and jtype in VALUE_PROP:
        setattr(j, VALUE_PROP[jtype], float(value))
    j.Proxy.setJointConnectors(j, [[part1, [ref1, ref1]], [part2, [ref2, ref2]]])
    return j


DRYRUN_SCRIPT = r'''
import json, os, sys, traceback
spec = json.load(open(os.environ["CLAUDECAD_DRYRUN"], encoding="utf-8"))
sys.path.insert(0, spec["addon_dir"])
out = {"stage": "start"}
try:
    import FreeCAD as App
    import claudecad_assembly as ca
    doc = App.openDocument(spec["file"])
    asm = doc.getObject(spec["assembly"])
    out["stage"] = "joint"
    j = ca._make_joint(doc, asm, spec["type"], doc.getObject(spec["part1"]), spec["ref1"],
                       doc.getObject(spec["part2"]), spec["ref2"], spec["value"])
    out["stage"] = "solve"
    if spec.get("simulate_crash"):  # solo per i test: simula il crash del solutore
        os._exit(3)
    out["code"] = asm.solve()
    doc.recompute()
    out["check"] = ca.check_joints(asm)
    out["stage"] = "done"
except Exception:
    out["error"] = traceback.format_exc(limit=3)
with open(spec["out"], "w", encoding="utf-8") as fh:
    json.dump(out, fh)
'''


_TEST_SIMULATE_CRASH = False


def _solve(asm):
    """Punto unico di chiamata del solutore (i test lo sostituiscono per simulare esiti)."""
    return asm.solve()  # i test lo attivano per verificare il rilevamento dei crash


def _freecadcmd():
    home = App.getHomePath()
    for name in ("FreeCADCmd.exe", "freecadcmd.exe", "FreeCADCmd", "freecadcmd"):
        p = os.path.join(home, "bin", name)
        if os.path.exists(p):
            return p
    return None


def _dry_run(doc, asm, jtype, part1, ref1, part2, ref2, value):
    """Prova il vincolo in un FreeCADCmd separato su una copia del documento.
    Restituisce (esito, dettagli); esito: 'ok', 'crash', 'violated', 'error',
    'unavailable'."""
    exe = _freecadcmd()
    if exe is None:
        return "unavailable", {"note": "FreeCADCmd non trovato: prova preventiva saltata"}
    work = tempfile.mkdtemp(prefix="claudecad_dry_")
    copy = os.path.join(work, "copia.FCStd")
    doc.saveCopy(copy)
    spec = {"addon_dir": DIR, "file": copy, "assembly": asm.Name, "type": jtype,
            "part1": part1.Name, "ref1": ref1, "part2": part2.Name, "ref2": ref2,
            "value": value, "out": os.path.join(work, "esito.json"),
            "simulate_crash": bool(_TEST_SIMULATE_CRASH)}
    with open(os.path.join(work, "spec.json"), "w", encoding="utf-8") as fh:
        json.dump(spec, fh)
    script = os.path.join(work, "prova.py")
    with open(script, "w", encoding="utf-8") as fh:
        fh.write(DRYRUN_SCRIPT)
    env = dict(os.environ, CLAUDECAD_DRYRUN=os.path.join(work, "spec.json"))
    t0 = time.time()
    try:
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)  # Windows: niente console
        proc = subprocess.run([exe, script], env=env, capture_output=True, text=True,
                              timeout=DRYRUN_TIMEOUT_S, creationflags=flags)
        rc = proc.returncode
    except subprocess.TimeoutExpired:
        return "error", {"note": f"prova preventiva oltre {DRYRUN_TIMEOUT_S} s"}
    dt = round(time.time() - t0, 1)
    try:
        with open(spec["out"], encoding="utf-8") as fh:
            out = json.load(fh)
    except (OSError, ValueError):
        out = None
    finally:
        for f in os.listdir(work):
            try:
                os.remove(os.path.join(work, f))
            except OSError:
                pass
        try:
            os.rmdir(work)
        except OSError:
            pass
    if out is None or out.get("stage") in ("joint", "solve"):
        return "crash", {"returncode": rc, "seconds": dt,
                         "stage": out.get("stage") if out else None}
    if out.get("error"):
        return "error", {"note": out["error"][-400:], "seconds": dt}
    bad = [c for c in out.get("check", []) if c.get("ok") is False]
    if bad:
        return "violated", {"violated": bad, "solver_code": out.get("code"), "seconds": dt}
    return "ok", {"seconds": dt, "solver_code": out.get("code")}


# ---------------------------------------------------------------- strumenti

def create_assembly(label="Assieme"):
    def op(doc):
        a = doc.addObject("Assembly::AssemblyObject", "Assembly")
        a.Type = "Assembly"
        a.newObject("Assembly::JointGroup", "Joints")
        a.Label = label or "Assieme"
        return {"ok": True, "assembly": a.Name, "label": a.Label}
    return o._transaction("assieme", op)


def add_part(body, label=None, assembly=None):
    """Collega un Body all'assieme. Il Link prende la posizione attuale del Body;
    il Body originale viene nascosto (il Link lo mostra nella posizione d'assieme)."""
    asm = _assembly(assembly)
    b = o._obj(body)
    if b.TypeId != "PartDesign::Body":
        raise ValueError(f"{body} non e' un Body")
    if b.Shape.isNull() or not b.Shape.Solids:
        raise ValueError(f"{b.Name} non ha ancora un solido")

    def op(doc):
        n = sum(1 for p in _parts(asm) if p.LinkedObject == b)
        link = asm.newObject("App::Link", b.Name + "_L")
        link.LinkedObject = b
        link.Placement = b.Placement
        # le etichette devono essere uniche nel documento: il Body ha gia' la sua
        link.Label = label or f"{b.Label}_{n + 1}"
        b.Visibility = False
        doc.recompute()
        return {"ok": True, "part": link.Name, "label": link.Label, "body": b.Name,
                "copies_of_body": n + 1}
    return o._transaction(f"pezzo {body}", op)


def ground_part(part, assembly=None):
    import JointObject
    asm = _assembly(assembly)
    p = _part(asm, part)
    if p in _grounded(asm):
        return {"ok": True, "part": p.Name, "note": "gia' fisso"}

    def op(doc):
        g = _joint_group(asm).newObject("App::FeaturePython", "GroundedJoint")
        JointObject.GroundedJoint(g, p)
        if _gui():
            try:
                JointObject.ViewProviderGroundedJoint(g.ViewObject)
            except Exception:
                pass
        g.Label = f"Fisso {p.Label}"
        doc.recompute()
        return {"ok": True, "part": p.Name, "joint": g.Name}
    return o._transaction(f"fissa {part}", op)


# combinazioni note per far crashare il solutore di FreeCAD 1.1.3
_KNOWN_CRASH = {("Distance", "edge-circle", "edge-circle")}


def _ref_kind(part, ref):
    sh = part.LinkedObject.Shape
    try:
        if ref.startswith("Edge"):
            e = sh.Edges[int(ref[4:]) - 1]
            c = o._curve(e)
            return "edge-circle" if type(c).__name__ == "Circle" else "edge"
        if ref.startswith("Face"):
            sh.Faces[int(ref[4:]) - 1]
            return "face"
        if ref.startswith("Vertex"):
            sh.Vertexes[int(ref[6:]) - 1]
            return "vertex"
    except (ValueError, IndexError):
        pass
    raise ValueError(f"riferimento '{ref}' non valido per {part.Label}: usa FaceN, EdgeN o "
                     "VertexN da find_faces/find_edges sul Body")


def add_joint(type, part1, ref1, part2, ref2, value=None, label=None, assembly=None,
              skip_dry_run=False):
    """Vincolo tra due pezzi. ref1/ref2: FaceN, EdgeN, VertexN del Body (come in
    find_faces/find_edges). value: distanza (mm) o angolo (gradi) per Distance e
    Angle; puo' essere il nome di un parametro o un'espressione sui parametri."""
    if type not in JOINT_TYPES:
        raise ValueError(f"tipo '{type}' non ammesso: {', '.join(JOINT_TYPES)}")
    asm = _assembly(assembly)
    p1, p2 = _part(asm, part1), _part(asm, part2)
    if p1 == p2:
        raise ValueError("i due riferimenti devono essere su pezzi diversi")
    k1, k2 = _ref_kind(p1, ref1), _ref_kind(p2, ref2)
    if (type, k1, k2) in _KNOWN_CRASH or (type, k2, k1) in _KNOWN_CRASH:
        raise ValueError(f"{type} tra due spigoli circolari puo' far crashare il solutore di "
                         "FreeCAD 1.1.3: usa facce piane, oppure un vincolo Revolute/"
                         "Cylindrical sui fori")
    if type in VALUE_PROP and value is None:
        raise ValueError(f"{type} richiede value")
    doc = o._doc()
    expr, num = None, value
    if isinstance(value, str):
        names = {p["name"] for p in o._list_parameters(doc)}
        expr = o._qualify(value, names)
        num = _eval_expr(doc, expr)

    t0 = time.time()
    dry, dry_info = ("skipped", {}) if skip_dry_run else \
        _dry_run(doc, asm, type, p1, ref1, p2, ref2, num)
    if dry == "crash":
        raise o.ModelError(
            f"vincolo {type} rifiutato: nella prova preventiva il solutore di FreeCAD si e' "
            "bloccato (crash). Il documento non e' stato toccato: scegli altri riferimenti "
            "o un altro tipo di vincolo.", {"rolled_back": True, "dry_run": dry_info})
    if dry == "violated":
        raise o.ModelError(
            f"vincolo {type} rifiutato: nella prova preventiva il solutore non riesce a "
            "soddisfarlo insieme agli altri vincoli (conflitto).",
            {"rolled_back": True, "dry_run": dry_info})

    def op(doc):
        j = _make_joint(doc, asm, type, p1, ref1, p2, ref2, num)
        if label:
            j.Label = label
        if expr and type in VALUE_PROP:
            j.setExpression(VALUE_PROP[type], expr)
        doc.recompute()
        code = _solve(asm)
        rep = _report(asm, code)
        mine = [c for c in rep["joints"] if c["joint"] == j.Name]
        if rep["violated"]:
            raise o.ModelError(
                f"vincolo {type} annullato: dopo la soluzione restano vincoli violati "
                f"({', '.join(c['label'] for c in rep['violated'])})",
                {"rolled_back": True, "violated": rep["violated"]})
        if code != 0 and not (mine and mine[0].get("ok") is True):
            # osservato su Windows (FreeCAD 1.1.3): Distance tra cerchi esterni, il
            # solutore fallisce (codice -1) e il vincolo non e' verificabile
            raise o.ModelError(
                f"vincolo {type} annullato: il solutore non ha trovato una soluzione "
                f"(codice {code}) e il vincolo non si puo' verificare geometricamente. "
                "Scegli altri riferimenti (facce piane, Revolute/Cylindrical sui fori)",
                {"rolled_back": True, "solver_code": code, "check": mine[0] if mine else None})
        res = {"ok": True, "joint": j.Name, "label": j.Label, "type": type,
               "check": mine[0] if mine else None, "solver_code": code,
               "interferences": rep["interferences"],
               "not_connected_to_ground": rep["not_connected_to_ground"]}
        if expr:
            res["expression"] = expr
        return res

    res = o._transaction(f"vincolo {type}", op)
    res["dry_run"] = dict(dry_info, result=dry)
    res["seconds"] = round(time.time() - t0, 1)
    return res


def _eval_expr(doc, expr):
    """Valore numerico (mm o gradi) di un'espressione sui parametri."""
    sh = o._sheet(doc)
    if sh is None:
        raise ValueError("nessun foglio Parametri nel documento")
    v = sh.evalExpression(expr)
    return float(getattr(v, "Value", v))


def solve_assembly(assembly=None):
    asm = _assembly(assembly)

    def op(doc):
        code = asm.solve()
        doc.recompute()
        return dict({"ok": True}, **_report(asm, code))
    res = o._transaction("risolvi assieme", op)
    if res.get("violated"):
        res["ok"] = False
    return res


def get_assembly(assembly=None):
    asm = _assembly(assembly)
    return dict({"ok": True, "label": asm.Label}, **_report(asm))


def bill_of_materials(assembly=None):
    asm = _assembly(assembly)
    rows = {}
    for p in _parts(asm):
        b = p.LinkedObject
        if b is None:
            continue
        r = rows.setdefault(b.Name, {"body": b.Name, "label": b.Label, "quantity": 0,
                                     "volume_mm3": o._r(b.Shape.Volume) if not b.Shape.isNull() else None,
                                     "parts": []})
        r["quantity"] += 1
        r["parts"].append(p.Label)
    items = sorted(rows.values(), key=lambda r: r["label"])
    for i, r in enumerate(items, 1):
        r["item"] = i
    return {"ok": True, "assembly": asm.Name, "items": items,
            "total_parts": sum(r["quantity"] for r in items)}
