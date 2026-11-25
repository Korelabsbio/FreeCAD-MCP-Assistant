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
    for c, j in zip(checks, _joints(asm)):
        pos = _joint_position(j)
        if pos:
            c["position"] = pos
            lim = _joint_limits(j)
            if lim:
                c["limits"] = lim
                for k, lm in lim.items():
                    if (lm["min"] is not None and pos[k] < lm["min"] - POS_TOL[k]) or \
                            (lm["max"] is not None and pos[k] > lm["max"] + POS_TOL[k]):
                        c["outside_limits"] = True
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
    import claudecad_exploded as ce
    views = ce.list_exploded_views(asm)
    if views:
        res["exploded_views"] = views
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


# ---------------------------------------------------------------- movimento dei vincoli (0.10.0)
#
# Verificato su FreeCAD 1.1.3 (Linux):
# - spostando il pezzo mobile E tutti i pezzi a valle lungo il grado di liberta' del
#   vincolo e poi risolvendo, l'assieme resta nella posizione voluta; spostando solo
#   il pezzo mobile il solutore lo riporta indietro verso i pezzi fissati a lui;
# - asm.solve() NON applica i limiti del vincolo (EnableAngleMin, LengthMax, ...): con
#   limite 60 gradi una posizione a 100 e' accettata con codice 0. I limiti sono
#   quindi controllati qui;
# - i vincoli meccanici (Gears, Belt, RackPinion, Screw) non accoppiano i movimenti
#   con asm.solve(): la ruota condotta resta ferma. Non sono esposti.

DRIVABLE = {"Revolute": ("angle",), "Slider": ("distance",), "Cylindrical": ("distance", "angle")}
UNIT = {"angle": "deg", "distance": "mm"}
LIMIT_PROPS = {"angle": ("AngleMin", "AngleMax"), "distance": ("LengthMin", "LengthMax")}
POS_TOL = {"angle": 1e-2, "distance": 1e-3}
BISECT_STEPS = 8


def _joint(asm, name):
    for j in _joints(asm):
        if name in (j.Name, j.Label):
            return j
    raise ValueError(f"'{name}' non e' un vincolo dell'assieme {asm.Label}: "
                     f"{', '.join(j.Label for j in _joints(asm)) or 'nessun vincolo'}")


def _jcs(j):
    import UtilsAssembly
    return (UtilsAssembly.getJcsGlobalPlc(j.Placement1, j.Reference1),
            UtilsAssembly.getJcsGlobalPlc(j.Placement2, j.Reference2))


def _joint_position(j):
    """Posizione del pezzo 2 rispetto al pezzo 1 lungo i gradi di liberta' del vincolo:
    angolo attorno all'asse (gradi) e/o distanza lungo l'asse (mm)."""
    kinds = DRIVABLE.get(j.JointType)
    if not kinds:
        return None
    try:
        p1, p2 = _jcs(j)
    except Exception:
        return None
    z = p1.Rotation.multVec(App.Vector(0, 0, 1))
    out = {}
    if "angle" in kinds:
        x1 = p1.Rotation.multVec(App.Vector(1, 0, 0))
        x2 = p2.Rotation.multVec(App.Vector(1, 0, 0))
        out["angle"] = o._r(math.degrees(math.atan2(x1.cross(x2).dot(z), x1.dot(x2))))
    if "distance" in kinds:
        out["distance"] = o._r((p2.Base - p1.Base).dot(z))
    return out


def _limit_value(j, prop):
    if not getattr(j, "Enable" + prop, False):
        return None
    return o._r(_value(j, prop))


def _joint_limits(j):
    kinds = DRIVABLE.get(j.JointType) or ()
    out = {}
    for k in kinds:
        lo, hi = (_limit_value(j, p) for p in LIMIT_PROPS[k])
        if lo is not None or hi is not None:
            out[k] = {"min": lo, "max": hi}
    return out


def _joint_parts(j):
    return j.Reference1[0], j.Reference2[0]


def _moving_side(asm, j):
    """Pezzi che si muovono guidando il vincolo. Restituisce (pezzi, verso, anello):
    verso +1 se si muove il lato del pezzo 2, -1 se si muove il lato del pezzo 1
    (quando il pezzo 2 e' dal lato fisso); anello=True se i due lati sono collegati
    anche da altri vincoli (catena chiusa)."""
    part1, part2 = _joint_parts(j)
    adj = {}
    for k in _joints(asm):
        if k.Name == j.Name or getattr(k, "Suppressed", False):
            continue
        try:
            a, b = _joint_parts(k)
        except Exception:
            continue
        if a is None or b is None:
            continue
        adj.setdefault(a.Name, set()).add(b.Name)
        adj.setdefault(b.Name, set()).add(a.Name)
    grounded = {g.Name for g in _grounded(asm)}

    def side(start):
        seen, todo = {start.Name}, [start.Name]
        while todo:
            for n in adj.get(todo.pop(), ()):
                if n not in seen:
                    seen.add(n)
                    todo.append(n)
        return seen
    s2, s1 = side(part2), side(part1)
    loop = part1.Name in s2
    doc = asm.Document
    if not loop and not (s2 & grounded):
        return [doc.getObject(n) for n in sorted(s2)], 1, False
    if not loop and not (s1 & grounded):
        return [doc.getObject(n) for n in sorted(s1)], -1, False
    return [part2], 1, True


def _apply_delta(j, kind, parts, sign, delta, base):
    """Sposta i pezzi di delta lungo il grado di liberta', partendo da base
    ({nome: Placement})."""
    p1, _ = _jcs(j)
    z = p1.Rotation.multVec(App.Vector(0, 0, 1))
    if kind == "angle":
        t = App.Placement(App.Vector(0, 0, 0), App.Rotation(z, sign * delta), p1.Base)
    else:
        t = App.Placement(z * (sign * delta), App.Rotation())
    for p in parts:
        p.Placement = t.multiply(base[p.Name])


def _ang_diff(a, b):
    return (a - b + 180.0) % 360.0 - 180.0


def _pairs(asm, moving):
    names = {p.Name for p in moving}
    others = [p for p in _parts(asm) if p.Name not in names and not p.Shape.isNull()]
    return [(a, b) for a in moving if not a.Shape.isNull() for b in others]


def _collisions(pairs, baseline=()):
    out = []
    for a, b in pairs:
        try:
            common = a.Shape.common(b.Shape)
            vol = common.Volume if not common.isNull() else 0.0
        except Exception:
            continue
        if vol > 1e-6 and (a.Label, b.Label) not in baseline:
            out.append({"part_a": a.Label, "part_b": b.Label, "common_volume_mm3": o._r(vol)})
    return out


def _clearance(pairs):
    best = None
    for a, b in pairs:
        try:
            d = a.Shape.distToShape(b.Shape)[0]
        except Exception:
            continue
        best = d if best is None else min(best, d)
    return None if best is None else o._r(best)


def drive_joint(joint, value=None, start=None, end=None, steps=12, motion=None, keep=None,
                clearance=False, assembly=None):
    """Muove un vincolo Revolute (gradi), Slider (mm) o Cylindrical (motion: 'distance'
    o 'angle') e controlla le collisioni.
    - value: porta il vincolo a quella posizione e la mantiene (keep=False per provare
      soltanto);
    - start, end, steps: percorre l'intervallo a passi e alla fine torna alla posizione
      di partenza (keep=True per restare su end). Riporta per ogni passo interferenze
      nuove, la prima collisione (affinata per bisezione) e il tratto libero.
    Le posizioni sono assolute: la posizione attuale e' in get_assembly."""
    asm = _assembly(assembly)
    j = _joint(asm, joint)
    kinds = DRIVABLE.get(j.JointType)
    if not kinds:
        raise ValueError(f"{j.Label} e' di tipo {j.JointType}: si possono muovere solo i vincoli "
                         f"{', '.join(DRIVABLE)}")
    kind = motion or (kinds[0] if len(kinds) == 1 else None)
    if kind not in kinds:
        raise ValueError(f"{j.Label} ({j.JointType}): indica motion = {' o '.join(kinds)}")
    sweep = start is not None or end is not None
    if sweep == (value is not None):
        raise ValueError("indica value (una posizione) oppure start e end (un intervallo)")
    if sweep:
        if start is None or end is None:
            raise ValueError("per un intervallo servono sia start sia end")
        n = max(1, min(int(steps), 360))
        targets = [float(start) + (float(end) - float(start)) * i / n for i in range(n + 1)]
    else:
        targets = [float(value)]
    keep = (not sweep) if keep is None else bool(keep)
    lim = _joint_limits(j).get(kind)
    if lim:
        bad = [t for t in targets if (lim["min"] is not None and t < lim["min"] - 1e-9)
               or (lim["max"] is not None and t > lim["max"] + 1e-9)]
        if bad:
            raise ValueError(f"{j.Label}: posizione {o._r(bad[0])} {UNIT[kind]} fuori dai limiti del vincolo "
                             f"({lim['min']} .. {lim['max']}). Cambia i limiti con set_joint_limits")
    parts, sign, loop = _moving_side(asm, j)
    doc = asm.Document
    pos0 = _joint_position(j)[kind]
    base = {p.Name: p.Placement for p in _parts(asm)}
    chain = _coupled_chain(asm, j, parts)
    groups = [parts] + [c["parts"] for c in chain]
    pairs = _pairs_groups(asm, groups)
    baseline = {(c["part_a"], c["part_b"]) for c in _collisions(pairs)}

    def go(target):
        delta = _ang_diff(target, pos0) if kind == "angle" else target - pos0
        for p in _parts(asm):  # si riparte sempre dalla posizione iniziale: niente derive
            p.Placement = base[p.Name]
        _apply_delta(j, kind, parts, sign, delta, base)
        for c in chain:  # vincoli accoppiati (couple_joints): stesso istante, rapporto fisso
            _apply_delta(c["joint"], c["kind"], c["parts"], c["sign"], delta * c["factor"], base)
        code = _solve(asm)
        got = _joint_position(j)[kind]
        err = abs(_ang_diff(got, target)) if kind == "angle" else abs(got - target)
        for c in chain:
            want = c["pos0"] + delta * c["factor"]
            have = _joint_position(c["joint"])[c["kind"]]
            e = abs(_ang_diff(have, want)) if c["kind"] == "angle" else abs(have - want)
            err = max(err, e)
        return code, got, err

    def run(doc_):
        rows, first, last_free = [], None, None
        for t in targets:
            code, got, err = go(t)
            viol = [c["label"] for c in check_joints(asm) if c["ok"] is False]
            col = _collisions(pairs, baseline)
            row = {"target": o._r(t), "position": got, "reached": err <= POS_TOL[kind] and not viol,
                   "collisions": col}
            if chain:
                row["coupled"] = {c["joint"].Label: _joint_position(c["joint"])[c["kind"]] for c in chain}
            if viol:
                row["violated"] = viol
            if clearance and not col:
                row["min_clearance_mm"] = _clearance(pairs)
            rows.append(row)
            if col and first is None:
                first = {"target": o._r(t), "collisions": col}
                if last_free is not None:  # affina il punto di primo contatto
                    lo, hi = last_free, t
                    for _ in range(BISECT_STEPS):
                        mid = (lo + hi) / 2.0
                        go(mid)
                        if _collisions(pairs, baseline):
                            hi = mid
                        else:
                            lo = mid
                    first["contact_at"] = o._r(lo)
            if not col and first is None:
                last_free = t
        if keep:
            code, got, err = go(targets[-1])
        else:
            for p in _parts(asm):
                p.Placement = base[p.Name]
            _solve(asm)
        doc_.recompute()
        res = {"ok": all(r["reached"] for r in rows), "joint": j.Name, "label": j.Label,
               "type": j.JointType, "motion": kind, "unit": UNIT[kind],
               "moving_parts": [p.Label for p in parts], "start_position": pos0,
               "positions": rows, "final_position": _joint_position(j)[kind], "kept": keep}
        if lim:
            res["limits"] = lim
        if baseline:
            res["already_interfering"] = sorted(f"{a} / {b}" for a, b in baseline)
        if first:
            res["first_collision"] = first
        if sweep:
            free_to = first.get("contact_at", last_free) if first else targets[-1]
            res["free_range"] = None if (first and last_free is None) else [o._r(targets[0]), o._r(free_to)]
        if chain:
            res["coupled_joints"] = [{"joint": c["joint"].Label, "ratio": o._r(c["factor"]),
                                      "moving_parts": [p.Label for p in c["parts"]]} for c in chain]
        if loop:
            res["warning"] = ("catena chiusa: i due lati del vincolo sono collegati anche da altri "
                              "vincoli; la posizione raggiunta dipende dal solutore (vedi reached)")
        if sign < 0:
            res["note"] = "il pezzo 2 del vincolo e' dal lato fisso: si muove il lato del pezzo 1"
        return res

    label = (f"muovi {j.Label} {o._r(targets[0])}..{o._r(targets[-1])} {UNIT[kind]}" if sweep
             else f"muovi {j.Label} a {o._r(targets[0])} {UNIT[kind]}")
    if keep:
        res = o._transaction(label, run)
        if not res["ok"]:
            res["hint"] = "posizione non raggiunta: annulla con undo se non e' quella voluta"
        return res
    if not doc.UndoMode:
        doc.UndoMode = 1
    undo_top = list(doc.UndoNames)
    doc.openTransaction("ClaudeCAD prova movimento")
    try:
        res = run(doc)
    finally:
        doc.abortTransaction()
        for p in _parts(asm):
            if p.Placement != base[p.Name]:
                p.Placement = base[p.Name]
        doc.recompute()
    res["restored"] = (list(doc.UndoNames) == undo_top
                       and all(p.Placement.isSame(base[p.Name], 1e-7) for p in _parts(asm)))
    res["final_position"] = _joint_position(j)[kind]
    o._log_action(doc, "prova: " + label, "prova", None if res["restored"] else "assieme non ripristinato")
    return res


def set_joint_limits(joint, min=None, max=None, motion=None, assembly=None):
    """Limiti di corsa di un vincolo Revolute (gradi), Slider (mm) o Cylindrical (motion
    'distance' o 'angle'). min/max: numero, nome di un parametro o espressione; None
    toglie quel limite. I limiti sono rispettati da drive_joint; il solutore di
    FreeCAD 1.1.3 non li applica quando risolve."""
    asm = _assembly(assembly)
    j = _joint(asm, joint)
    kinds = DRIVABLE.get(j.JointType)
    if not kinds:
        raise ValueError(f"{j.Label} e' di tipo {j.JointType}: limiti solo per {', '.join(DRIVABLE)}")
    kind = motion or (kinds[0] if len(kinds) == 1 else None)
    if kind not in kinds:
        raise ValueError(f"{j.Label} ({j.JointType}): indica motion = {' o '.join(kinds)}")
    doc = asm.Document
    names = {p["name"] for p in o._list_parameters(doc)}
    vals = []
    for v in (min, max):
        if isinstance(v, str):
            expr = o._qualify(v, names)
            vals.append((_eval_expr(doc, expr), expr))
        else:
            vals.append((None if v is None else float(v), None))
    (lo, _), (hi, _) = vals
    if lo is not None and hi is not None and lo >= hi:
        raise ValueError(f"min ({lo}) deve essere minore di max ({hi})")

    def op(doc_):
        for prop, (num, expr) in zip(LIMIT_PROPS[kind], vals):
            j.setExpression(prop, None)
            setattr(j, "Enable" + prop, num is not None)
            if num is not None:
                setattr(j, prop, num)
                if expr:
                    j.setExpression(prop, expr)
        doc_.recompute()
        pos = _joint_position(j)[kind]
        res = {"ok": True, "joint": j.Name, "label": j.Label, "motion": kind, "unit": UNIT[kind],
               "limits": _joint_limits(j).get(kind), "position": pos}
        if (lo is not None and pos < lo - POS_TOL[kind]) or (hi is not None and pos > hi + POS_TOL[kind]):
            res["warning"] = (f"la posizione attuale ({pos} {UNIT[kind]}) e' fuori dai limiti: "
                              "portala dentro con drive_joint")
        return res
    return o._transaction(f"limiti {j.Label}", op)


# ---------------------------------------------------------------- vincoli accoppiati (0.11.0)
#
# Il solutore di FreeCAD 1.1.3 non accoppia i vincoli meccanici (Gears, Belt...): il
# rapporto e' applicato da drive_joint. Sul vincolo condotto restano due proprieta'
# (salvate nel file): ClaudeCADCoupledTo (vincolo motore) e ClaudeCADRatio (posizioni
# del condotto per unita' di posizione del motore).

def _coupled(asm, driver):
    out = []
    for k in _joints(asm):
        link = getattr(k, "ClaudeCADCoupledTo", None)
        if link is not None and link.Name == driver.Name and abs(getattr(k, "ClaudeCADRatio", 0.0)) > 0:
            out.append((k, float(k.ClaudeCADRatio)))
    return out


def _coupled_chain(asm, j, driver_parts):
    """Vincoli accoppiati a j, anche a catena (j -> k -> l), con il fattore complessivo."""
    chain, todo, seen = [], [(j, 1.0)], {j.Name}
    used = {p.Name for p in driver_parts}
    while todo:
        cur, fac = todo.pop(0)
        for k, ratio in _coupled(asm, cur):
            if k.Name in seen:
                continue
            seen.add(k.Name)
            kinds = DRIVABLE.get(k.JointType)
            if not kinds:
                continue
            parts, sign, _ = _moving_side(asm, k)
            overlap = used & {p.Name for p in parts}
            if overlap:
                raise ValueError(f"{k.Label} e' accoppiato a {cur.Label} ma muove pezzi gia' mossi "
                                 f"({', '.join(sorted(overlap))}): rivedi gli accoppiamenti")
            used |= {p.Name for p in parts}
            chain.append({"joint": k, "kind": kinds[-1] if k.JointType == "Cylindrical" else kinds[0],
                          "parts": parts, "sign": sign, "factor": fac * ratio,
                          "pos0": _joint_position(k)[kinds[-1] if k.JointType == "Cylindrical" else kinds[0]]})
            todo.append((k, fac * ratio))
    return chain


def _pairs_groups(asm, groups):
    """Coppie da controllare: ogni pezzo che si muove con tutti i pezzi fuori dal suo gruppo."""
    out, seen = [], set()
    for g in groups:
        names = {p.Name for p in g}
        for a in g:
            if a.Shape.isNull():
                continue
            for b in _parts(asm):
                if b.Name in names or b.Shape.isNull():
                    continue
                key = tuple(sorted((a.Name, b.Name)))
                if key not in seen:
                    seen.add(key)
                    out.append((a, b))
    return out


def _rotation_rate(j, part):
    """Variazione della posizione angolare di j quando part ruota di +1 grado attorno a
    +Z globale (sul proprio asse). Misurata, non dedotta dalle convenzioni."""
    pos0 = _joint_position(j)["angle"]
    pl = part.Placement
    try:
        part.Placement = App.Placement(App.Vector(0, 0, 0), App.Rotation(App.Vector(0, 0, 1), 1.0),
                                       pl.Base).multiply(pl)
        pos1 = _joint_position(j)["angle"]
    finally:
        part.Placement = pl
    return _ang_diff(pos1, pos0)


def _gear_of(asm, j):
    """(Link, dati della ruota) del pezzo di j che porta una ruota creata con add_gear."""
    import claudecad_gears as cg
    for p in _joint_parts(j):
        if p is not None and p.TypeId == "App::Link" and p.LinkedObject is not None:
            gi = cg.gear_info(p.LinkedObject)
            if gi:
                return p, gi
    return None, None


def couple_joints(driven, driver, ratio=None, remove=False, assembly=None):
    """Accoppia il vincolo driven al vincolo driver: drive_joint su driver muove anche
    driven, con driven = ratio x driver (posizioni dei vincoli). ratio=None: calcolato
    dalle ruote dentate (add_gear) dei due vincoli Revolute: -z1/z2 tra ruote esterne,
    +z1/z2 con una corona interna, con il segno corretto per gli assi e i versi dei
    vincoli. remove=True toglie l'accoppiamento."""
    asm = _assembly(assembly)
    jd, jm = _joint(asm, driven), _joint(asm, driver)
    if jd.Name == jm.Name:
        raise ValueError("un vincolo non si accoppia con se' stesso")
    for k in (jd, jm):
        if k.JointType not in DRIVABLE:
            raise ValueError(f"{k.Label} e' di tipo {k.JointType}: si accoppiano solo {', '.join(DRIVABLE)}")
    info = {}
    if not remove:
        if ratio is None:
            if jd.JointType != "Revolute" or jm.JointType != "Revolute":
                raise ValueError("rapporto automatico solo tra vincoli Revolute di ruote dentate: indica ratio")
            lm, gm = _gear_of(asm, jm)
            ld, gd = _gear_of(asm, jd)
            if gm is None or gd is None:
                raise ValueError("rapporto automatico: entrambi i vincoli devono portare una ruota creata con "
                                 "add_gear; altrimenti indica ratio")
            internal = gm["internal"] or gd["internal"]
            phys = (1.0 if internal else -1.0) * gm["teeth"] / gd["teeth"]
            sm, sd = _rotation_rate(jm, lm), _rotation_rate(jd, ld)
            if abs(sm) < 0.5 or abs(sd) < 0.5:
                raise ValueError("gli assi dei vincoli non sono quelli delle ruote (asse Z): indica ratio")
            ratio = phys * sd / sm
            info = {"gear_driver": lm.Label, "gear_driven": ld.Label, "physical_ratio": o._r(phys)}
        ratio = float(ratio)
        if ratio == 0:
            raise ValueError("ratio non puo' essere 0 (per togliere l'accoppiamento usa remove=true)")
        # niente cicli: driver non deve dipendere gia' da driven
        cur, seen = jm, set()
        while cur is not None and cur.Name not in seen:
            seen.add(cur.Name)
            if cur.Name == jd.Name:
                raise ValueError(f"{jm.Label} dipende gia' da {jd.Label}: accoppiamento circolare")
            cur = getattr(cur, "ClaudeCADCoupledTo", None)

    def op(doc):
        if not hasattr(jd, "ClaudeCADCoupledTo"):
            jd.addProperty("App::PropertyLink", "ClaudeCADCoupledTo", "ClaudeCAD", "Vincolo motore")
            jd.addProperty("App::PropertyFloat", "ClaudeCADRatio", "ClaudeCAD", "Rapporto delle posizioni")
        if remove:
            jd.ClaudeCADCoupledTo = None
            jd.ClaudeCADRatio = 0.0
            return {"ok": True, "joint": jd.Label, "removed": True}
        jd.ClaudeCADCoupledTo = jm
        jd.ClaudeCADRatio = ratio
        return dict({"ok": True, "joint": jd.Label, "driver": jm.Label, "ratio": o._r(ratio),
                     "note": "rapporto applicato da drive_joint; il solutore di FreeCAD non lo impone"}, **info)
    return o._transaction(f"accoppia {jd.Label} a {jm.Label}", op)


def rotation_hint(link, rotate_deg):
    """Per una ruota in un assieme: vincolo Revolute che la ruota sul proprio asse e
    posizione del vincolo che la porta a ruotare di rotate_deg."""
    asm = next((a for a in link.InList if a.TypeId == "Assembly::AssemblyObject"), None)
    if asm is None:
        return None
    for j in _joints(asm):
        if j.JointType != "Revolute" or link not in _joint_parts(j):
            continue
        rate = _rotation_rate(j, link)
        if abs(rate) < 0.5:
            continue
        pos = _joint_position(j)["angle"]
        return {"joint": j.Label, "position": pos, "target": o._r(pos + rotate_deg * rate)}
    return None


# ---------------------------------------------------------------- cancellazione (0.11.1)

def _any_joint(asm, name):
    """Vincolo o fissaggio (GroundedJoint) per nome o etichetta."""
    for j in _joint_group(asm).Group:
        if name in (j.Name, j.Label):
            return j
    raise ValueError(f"'{name}' non e' un vincolo dell'assieme {asm.Label}: "
                     f"{', '.join(j.Label for j in _joint_group(asm).Group) or 'nessun vincolo'}")


def _joint_info(j):
    if hasattr(j, "ObjectToGround"):
        return {"joint": j.Name, "label": j.Label, "type": "Grounded",
                "part": j.ObjectToGround.Label if j.ObjectToGround is not None else None}
    a, b = _joint_parts(j)
    return {"joint": j.Name, "label": j.Label, "type": j.JointType,
            "parts": [x.Label for x in (a, b) if x is not None]}


def _remove_joints(doc, asm, joints):
    names = {j.Name for j in joints}
    uncoupled = []
    for k in _joints(asm):  # accoppiamenti che usavano i vincoli eliminati
        link = getattr(k, "ClaudeCADCoupledTo", None)
        if k.Name not in names and link is not None and link.Name in names:
            k.ClaudeCADCoupledTo = None
            k.ClaudeCADRatio = 0.0
            uncoupled.append(k.Label)
    for j in joints:
        doc.removeObject(j.Name)
    return uncoupled


def delete_joints(joints, assembly=None):
    """Elimina vincoli dell'assieme, compresi i fissaggi (Grounded). Toglie gli
    accoppiamenti di couple_joints che li usavano, risolve di nuovo e riporta i pezzi
    rimasti liberi."""
    asm = _assembly(assembly)
    if isinstance(joints, str):
        joints = [joints]
    js = [_any_joint(asm, n) for n in joints]
    if not js:
        raise ValueError("indica i vincoli da eliminare")
    info = [_joint_info(j) for j in js]

    def op(doc):
        uncoupled = _remove_joints(doc, asm, js)
        doc.recompute()
        code = _solve(asm) if _joints(asm) else 0
        rep = _report(asm, code)
        res = {"ok": True, "deleted": info, "not_connected_to_ground": rep.get("not_connected_to_ground", []),
               "violated": rep.get("violated", [])}
        if uncoupled:
            res["uncoupled"] = uncoupled
        if not _grounded(asm):
            res["warning"] = "nessun pezzo e' piu' fisso: usa ground_part prima di risolvere"
        return res
    return o._transaction("elimina vincoli " + ", ".join(i["label"] for i in info), op)


def remove_part(part, with_joints=False, assembly=None):
    """Toglie un pezzo (Link) dall'assieme. Se ha vincoli li elenca e rifiuta, salvo
    with_joints=True (eliminati anche quelli). Il Body resta nel documento e torna
    visibile se nessun altro pezzo lo usa."""
    asm = _assembly(assembly)
    p = _part(asm, part)
    used = []
    for j in _joint_group(asm).Group:
        if hasattr(j, "ObjectToGround"):
            if j.ObjectToGround is not None and j.ObjectToGround.Name == p.Name:
                used.append(j)
        elif p in _joint_parts(j):
            used.append(j)
    real = [j for j in used if not hasattr(j, "ObjectToGround")]
    if real and not with_joints:
        raise PermissionError(
            f"{p.Label} ha vincoli: " + ", ".join(f"{j.Label} ({j.JointType})" for j in real)
            + ". Eliminali con delete_joints o usa with_joints=true")
    info = [_joint_info(j) for j in used]
    body = p.LinkedObject

    def op(doc):
        uncoupled = _remove_joints(doc, asm, used)
        import claudecad_exploded as ce
        dropped = ce.drop_part(doc, asm, p)
        doc.removeObject(p.Name)
        shown = False
        if body is not None and not any(x.TypeId == "App::Link" for x in body.InList):
            body.Visibility = True
            shown = True
        doc.recompute()
        code = _solve(asm) if _joints(asm) else 0
        rep = _report(asm, code)
        res = {"ok": True, "removed": p.Label, "body": body.Label if body is not None else None,
               "body_shown": shown, "deleted_joints": info,
               "not_connected_to_ground": rep.get("not_connected_to_ground", [])}
        if uncoupled:
            res["uncoupled"] = uncoupled
        if dropped:
            res["removed_exploded_steps"] = dropped
        return res
    return o._transaction(f"togli {p.Label} dall'assieme", op)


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
