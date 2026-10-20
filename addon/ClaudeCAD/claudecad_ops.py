"""Operazioni esposte a Claude. Girano sempre sul thread principale.

Ogni funzione restituisce un dict serializzabile in XML-RPC
(solo str, int, float, bool, None, list, dict con chiavi stringa).
XML-RPC non supporta argomenti per nome: l'ordine dei parametri e' parte
dell'interfaccia con il server MCP.

Le operazioni che modificano il documento sono racchiuse in una transazione,
cosi' ogni passo di Claude si annulla con un solo undo.

Scrittura su disco (save_document, export): solo dentro la cartella di lavoro
(WorkspaceRoot) e mai sopra file esistenti senza overwrite=True.
"""
import base64
import math
import os
import tempfile

import FreeCAD as App
import Part
import Sketcher

VERSION = "0.2.0"

EXPORTED = [
    "version",
    "get_state",
    "new_document",
    "create_body",
    "create_datum_plane",
    "create_sketch",
    "add_geometry",
    "add_constraints",
    "set_datum",
    "delete_constraints",
    "delete_geometry",
    "sketch_status",
    "pad",
    "pocket",
    "edit_feature",
    "recompute",
    "undo",
    "save_document",
    "export",
    "screenshot",
]

ORIGIN_PLANES = ("XY_Plane", "XZ_Plane", "YZ_Plane")
SOLVE_CODES = {
    0: "ok",
    -1: "errore del solver",
    -2: "vincoli ridondanti",
    -3: "vincoli in conflitto",
    -4: "sovravincolato",
    -5: "vincoli malformati",
}
DATUM_TYPES = ("Distance", "DistanceX", "DistanceY", "Radius", "Diameter", "Angle")
PARAM_PATH = "User parameter:BaseApp/Preferences/Mod/ClaudeCAD"
DEFAULT_ROOT = r"C:\dev\cad-progetti" if os.name == "nt" else os.path.expanduser("~/cad-progetti")


# ---------------------------------------------------------------- utilita'

def _doc():
    doc = App.ActiveDocument
    if doc is None:
        raise RuntimeError("nessun documento attivo: usa new_document")
    return doc


def _obj(name):
    o = _doc().getObject(name)
    if o is None:
        raise KeyError(f"oggetto '{name}' non trovato")
    return o


def _transaction(label, fn):
    doc = _doc()
    doc.openTransaction(f"Claude: {label}")
    try:
        result = fn(doc)
        doc.commitTransaction()
        return result
    except Exception:
        doc.abortTransaction()
        raise


def _try_signatures(fn, *variants):
    """Chiama fn con la prima lista di argomenti accettata (API che variano tra versioni)."""
    last = None
    for args in variants:
        try:
            return fn(*args)
        except TypeError as e:
            last = e
    raise last


def _v(p):
    return App.Vector(float(p[0]), float(p[1]), 0)


def _r(x):
    return round(float(x), 4)


def _xy(v):
    return [_r(v.x), _r(v.y)]


def _origin_plane(body, role):
    for f in body.Origin.OriginFeatures:
        if getattr(f, "Role", "") == role:
            return f
    raise RuntimeError(f"piano {role} non trovato nell'origine di {body.Name}")


def _plane(body, name):
    """Piano d'origine (XY_Plane, XZ_Plane, YZ_Plane) oppure oggetto per nome."""
    if name in ORIGIN_PLANES:
        return _origin_plane(body, name)
    return _obj(name)


def _constraint_index(s, ref):
    """Indice di un vincolo da nome (str) o indice (int / stringa numerica)."""
    if isinstance(ref, int):
        idx = ref
    elif isinstance(ref, str) and ref.lstrip("-").isdigit():
        idx = int(ref)
    else:
        try:
            return s.getIndexByName(str(ref))
        except Exception:
            raise KeyError(f"vincolo '{ref}' non trovato in {s.Name}")
    if not 0 <= idx < len(s.Constraints):
        raise IndexError(f"indice vincolo {idx} fuori intervallo in {s.Name}")
    return idx


def _constraint_value(c):
    if c.Type not in DATUM_TYPES:
        return None
    if c.Type == "Angle":
        return {"value": round(math.degrees(c.Value), 4), "unit": "deg"}
    return {"value": _r(c.Value), "unit": "mm"}


def _named_dimensions(s):
    dims = {}
    for c in s.Constraints:
        val = _constraint_value(c)
        if c.Name and val is not None:
            dims[c.Name] = val
    return dims


# ---------------------------------------------------------------- percorsi

def _workspace_root():
    root = os.environ.get("CLAUDECAD_ROOT")
    if not root:
        root = App.ParamGet(PARAM_PATH).GetString("WorkspaceRoot", DEFAULT_ROOT)
    return os.path.realpath(root)


def _inside_root(path):
    root = _workspace_root()
    real = os.path.realpath(path)
    try:
        common = os.path.commonpath([os.path.normcase(real), os.path.normcase(root)])
    except ValueError:  # unita' diverse su Windows
        return False, real, root
    return common == os.path.normcase(root), real, root


def _target_path(path, extensions, overwrite):
    if not path:
        raise ValueError("percorso mancante")
    if not os.path.isabs(path):
        path = os.path.join(_workspace_root(), path)
    ok, real, root = _inside_root(path)
    if not ok:
        raise PermissionError(f"scrittura negata fuori dalla cartella di lavoro {root}: {real}")
    ext = os.path.splitext(real)[1].lower()
    if ext not in extensions:
        raise ValueError(f"estensione '{ext}' non ammessa: usa {', '.join(extensions)}")
    if os.path.exists(real) and not overwrite:
        raise FileExistsError(f"il file esiste gia': {real}. Ripeti con overwrite=true per sovrascriverlo")
    os.makedirs(os.path.dirname(real), exist_ok=True)
    return real


# ---------------------------------------------------------------- descrizioni

def _feature_params(o):
    p = {}
    props = o.PropertiesList
    for name in ("Type", "SideType"):
        if name in props:
            p[name] = getattr(o, name)
    if "Reversed" in props:
        p["Reversed"] = bool(o.Reversed)
    if "Length" in props:
        p["length_mm"] = _r(o.Length.Value)
    if "Length2" in props and p.get("SideType") == "Two sides":
        p["length2_mm"] = _r(o.Length2.Value)
    return p


def _obj_info(o):
    info = {"name": o.Name, "label": o.Label, "type": o.TypeId,
            "valid": bool(o.isValid())}
    if not o.isValid():
        info["status"] = o.getStatusString()
    if getattr(o, "Profile", None):
        prof = o.Profile[0] if isinstance(o.Profile, tuple) else o.Profile
        info["profile"] = prof.Name
        info["params"] = _feature_params(o)
    if o.TypeId == "Sketcher::SketchObject":
        info["dof"] = o.DoF
        sup = o.AttachmentSupport
        info["support"] = [x[0].Name for x in sup] if sup else []
        info["offset_mm"] = _r(o.AttachmentOffset.Base.z)
        info["dimensions"] = _named_dimensions(o)
    if o.TypeId == "PartDesign::Plane":
        sup = o.AttachmentSupport
        info["support"] = [x[0].Name for x in sup] if sup else []
        info["offset_mm"] = _r(o.AttachmentOffset.Base.z)
        info["rotation_ypr_deg"] = [_r(a) for a in o.AttachmentOffset.Rotation.toEuler()]
    shape = getattr(o, "Shape", None)
    if shape is not None and not shape.isNull() and shape.Solids:
        info["volume_mm3"] = round(shape.Volume, 3)
    return info


def _geometry_info(s, i, g):
    item = {"id": i, "type": type(g).__name__,
            "construction": bool(s.getConstruction(i))}
    if isinstance(g, Part.LineSegment):
        item["start"] = _xy(g.StartPoint)
        item["end"] = _xy(g.EndPoint)
    elif isinstance(g, Part.ArcOfCircle):
        item["center"] = _xy(g.Center)
        item["radius"] = _r(g.Radius)
        item["start"] = _xy(g.StartPoint)
        item["end"] = _xy(g.EndPoint)
    elif isinstance(g, Part.Circle):
        item["center"] = _xy(g.Center)
        item["radius"] = _r(g.Radius)
    elif isinstance(g, Part.Point):
        item["point"] = [_r(g.X), _r(g.Y)]
    return item


def _sketch_report(s):
    code = s.solve()
    cons = []
    for i, c in enumerate(s.Constraints):
        item = {"id": i, "type": c.Type}
        if c.Name:
            item["name"] = c.Name
        val = _constraint_value(c)
        if val is not None:
            item.update(val)
        cons.append(item)
    return {
        "ok": code == 0,
        "solve_code": code,
        "solve_msg": SOLVE_CODES.get(code, "sconosciuto"),
        "dof": s.DoF,
        "fully_constrained": code == 0 and s.DoF == 0,
        "conflicting": list(s.ConflictingConstraints),
        "redundant": list(s.RedundantConstraints),
        "partially_redundant": list(s.PartiallyRedundantConstraints),
        "malformed": list(s.MalformedConstraints),
        "open_vertices": [_xy(p if isinstance(p, App.Vector) else App.Vector(*p))
                          for p in s.OpenVertices],
        "geometry": [_geometry_info(s, i, g) for i, g in enumerate(s.Geometry)],
        "constraints": cons,
        "dimensions": _named_dimensions(s),
    }


# ---------------------------------------------------------------- stato

def version():
    return {"ok": True, "addon": VERSION, "freecad": ".".join(App.Version()[:3]),
            "workspace_root": _workspace_root()}


def get_state():
    doc = App.ActiveDocument
    if doc is None:
        return {"ok": True, "document": None, "workspace_root": _workspace_root()}
    bodies = []
    for b in doc.Objects:
        if b.TypeId != "PartDesign::Body":
            continue
        bodies.append({
            "name": b.Name,
            "label": b.Label,
            "tip": b.Tip.Name if b.Tip else None,
            "features": [_obj_info(o) for o in b.Group if o.TypeId != "App::Origin"],
        })
    others = [_obj_info(o) for o in doc.RootObjects if o.TypeId != "PartDesign::Body"]
    state = {"ok": True, "document": doc.Name, "file": doc.FileName or None,
             "workspace_root": _workspace_root(), "bodies": bodies,
             "other_root_objects": others}
    try:  # disponibile solo con GUI
        import FreeCADGui as Gui
        gdoc = Gui.getDocument(doc.Name)
        if gdoc is not None:
            state["unsaved_changes"] = bool(gdoc.Modified)
    except Exception:
        pass
    return state


def new_document(name="Claude"):
    doc = App.newDocument(name)
    doc.UndoMode = 1
    return {"ok": True, "document": doc.Name}


def create_body(label="Body"):
    def op(doc):
        b = doc.addObject("PartDesign::Body", "Body")
        b.Label = label
        doc.recompute()
        return {"ok": True, "body": b.Name}
    return _transaction(f"crea body {label}", op)


def create_datum_plane(body, base="XY_Plane", offset_mm=0.0, rot_x_deg=0.0,
                       rot_y_deg=0.0, label=None):
    """Piano datum agganciato a un piano d'origine o a un altro datum.
    Offset lungo la normale del piano base; rotazioni attorno agli assi
    locali X e Y del piano base."""
    def op(doc):
        b = _obj(body)
        support = _plane(b, base)
        p = b.newObject("PartDesign::Plane", "DatumPlane")
        if label:
            p.Label = label
        p.AttachmentSupport = [(support, "")]
        p.MapMode = "FlatFace"
        rot = App.Rotation(App.Vector(1, 0, 0), float(rot_x_deg)).multiply(
            App.Rotation(App.Vector(0, 1, 0), float(rot_y_deg)))
        p.AttachmentOffset = App.Placement(App.Vector(0, 0, float(offset_mm)), rot)
        doc.recompute()
        return {"ok": bool(p.isValid()), "plane": p.Name, "info": _obj_info(p)}
    return _transaction("crea piano datum", op)


# ---------------------------------------------------------------- sketch

def create_sketch(body, plane="XY_Plane", offset_mm=0.0, label=None):
    """plane: XY_Plane | XZ_Plane | YZ_Plane oppure nome di un piano datum."""
    def op(doc):
        b = _obj(body)
        support = _plane(b, plane)
        s = b.newObject("Sketcher::SketchObject", "Sketch")
        if label:
            s.Label = label
        s.AttachmentSupport = [(support, "")]
        s.MapMode = "FlatFace"
        s.AttachmentOffset = App.Placement(App.Vector(0, 0, float(offset_mm)), App.Rotation())
        doc.recompute()
        return {"ok": True, "sketch": s.Name, "support": support.Name}
    return _transaction("crea sketch", op)


def _make_geo(g):
    t = g["type"]
    if t == "line":
        return Part.LineSegment(_v(g["p1"]), _v(g["p2"]))
    if t == "circle":
        return Part.Circle(_v(g["center"]), App.Vector(0, 0, 1), float(g["r"]))
    if t == "arc":
        c = Part.Circle(_v(g["center"]), App.Vector(0, 0, 1), float(g["r"]))
        return Part.ArcOfCircle(c, math.radians(g["start_deg"]), math.radians(g["end_deg"]))
    if t == "point":
        return Part.Point(_v(g["p"]))
    raise ValueError(f"tipo geometria non supportato: {t}")


def add_geometry(sketch, items):
    def op(doc):
        s = _obj(sketch)
        ids = [s.addGeometry(_make_geo(g), bool(g.get("construction", False))) for g in items]
        doc.recompute()
        return {"ok": True, "ids": ids, "status": _sketch_report(s)}
    return _transaction("aggiungi geometria", op)


def add_constraints(sketch, items):
    def op(doc):
        s = _obj(sketch)
        ids = []
        for c in items:
            args = [int(a) for a in c.get("args", [])]
            val = c.get("value")
            if val is not None:
                if c["type"] == "Angle":
                    val = math.radians(float(val))
                args.append(float(val))
            idx = s.addConstraint(Sketcher.Constraint(c["type"], *args))
            if c.get("name"):
                s.renameConstraint(idx, c["name"])
            ids.append(idx)
        doc.recompute()
        return {"ok": True, "ids": ids, "status": _sketch_report(s)}
    return _transaction("aggiungi vincoli", op)


def set_datum(sketch, constraint, value):
    """Cambia il valore di un vincolo dimensionale (mm, oppure gradi per Angle)."""
    def op(doc):
        s = _obj(sketch)
        idx = _constraint_index(s, constraint)
        c = s.Constraints[idx]
        if c.Type not in DATUM_TYPES:
            raise ValueError(f"il vincolo {idx} ({c.Type}) non ha un valore modificabile")
        old = _constraint_value(c)
        val = math.radians(float(value)) if c.Type == "Angle" else float(value)
        s.setDatum(idx, val)
        doc.recompute()
        return {"ok": True, "constraint": idx, "name": c.Name or None, "old": old,
                "new": _constraint_value(s.Constraints[idx]), "status": _sketch_report(s)}
    return _transaction(f"quota {constraint}", op)


def delete_constraints(sketch, constraints):
    """Elimina vincoli per nome o indice. Gli indici successivi slittano."""
    def op(doc):
        s = _obj(sketch)
        idxs = sorted({_constraint_index(s, c) for c in constraints}, reverse=True)
        removed = [{"id": i, "type": s.Constraints[i].Type,
                    "name": s.Constraints[i].Name or None} for i in idxs]
        for i in idxs:
            _try_signatures(s.delConstraint, (i,), (i, False))
        doc.recompute()
        return {"ok": True, "removed": removed,
                "note": "gli indici dei vincoli rimasti sono cambiati: usa quelli in status",
                "status": _sketch_report(s)}
    return _transaction("elimina vincoli", op)


def delete_geometry(sketch, ids):
    """Elimina geometrie; FreeCAD elimina anche i vincoli che le usano."""
    def op(doc):
        s = _obj(sketch)
        ids_ = sorted({int(i) for i in ids})
        for i in ids_:
            if not 0 <= i < len(s.Geometry):
                raise IndexError(f"indice geometria {i} fuori intervallo in {s.Name}")
        n_cons = len(s.Constraints)
        _try_signatures(s.delGeometries, (ids_,), (ids_, False))
        doc.recompute()
        return {"ok": True, "removed_geometry": ids_,
                "removed_constraints_count": n_cons - len(s.Constraints),
                "note": "gli indici di geometrie e vincoli rimasti sono cambiati: usa quelli in status",
                "status": _sketch_report(s)}
    return _transaction("elimina geometria", op)


def sketch_status(sketch):
    return _sketch_report(_obj(sketch))


# ---------------------------------------------------------------- feature

def _apply_extrude(f, kind, length_mm, mode, symmetric, reversed_):
    if mode is not None:
        if mode not in ("length", "through_all"):
            raise ValueError("mode deve essere 'length' o 'through_all'")
        if mode == "through_all" and kind != "Pocket":
            raise ValueError("through_all e' disponibile solo per pocket")
        f.Type = "ThroughAll" if mode == "through_all" else "Length"
    if length_mm is not None:
        f.Length = float(length_mm)
    if symmetric is not None:
        if "SideType" in f.PropertiesList:
            f.SideType = "Symmetric" if symmetric else "One side"
        else:  # FreeCAD < 1.1
            f.Midplane = bool(symmetric)
    if reversed_ is not None:
        f.Reversed = bool(reversed_)


def _feature(kind, sketch, length_mm, mode, symmetric, reversed_, label):
    mode = mode or "length"
    if mode == "length" and length_mm is None:
        raise ValueError("length_mm obbligatorio con mode='length'")

    def op(doc):
        s = _obj(sketch)
        body = s.getParentGeoFeatureGroup()
        if body is None or body.TypeId != "PartDesign::Body":
            raise RuntimeError(f"{sketch} non appartiene a un Body")
        f = body.newObject(f"PartDesign::{kind}", kind)
        if label:
            f.Label = label
        f.Profile = s
        _apply_extrude(f, kind, length_mm, mode, bool(symmetric), bool(reversed_))
        s.Visibility = False
        doc.recompute()
        return {"ok": bool(f.isValid()), "feature": _obj_info(f)}
    return _transaction(f"{kind.lower()} {sketch}", op)


def pad(sketch, length_mm, symmetric=False, reversed=False, label=None):
    return _feature("Pad", sketch, length_mm, "length", symmetric, reversed, label)


def pocket(sketch, length_mm=None, mode="length", symmetric=False, reversed=False, label=None):
    return _feature("Pocket", sketch, length_mm, mode, symmetric, reversed, label)


def edit_feature(feature, length_mm=None, mode=None, symmetric=None, reversed=None):
    """Modifica pad o pocket esistenti; i parametri None restano invariati."""
    def op(doc):
        f = _obj(feature)
        kind = f.TypeId.split("::")[-1]
        if kind not in ("Pad", "Pocket"):
            raise ValueError(f"{feature} e' {f.TypeId}: edit_feature supporta solo Pad e Pocket")
        before = _obj_info(f)
        _apply_extrude(f, kind, length_mm, mode, symmetric, reversed)
        doc.recompute()
        return {"ok": bool(f.isValid()), "before": before, "after": _obj_info(f)}
    return _transaction(f"modifica {feature}", op)


def recompute():
    doc = _doc()
    doc.recompute()
    errors = [{"name": o.Name, "label": o.Label, "status": o.getStatusString()}
              for o in doc.Objects if not o.isValid()]
    return {"ok": not errors, "errors": errors}


def undo(steps=1):
    doc = _doc()
    done = []
    for _ in range(int(steps)):
        names = doc.UndoNames
        if not names:
            break
        done.append(names[0])
        doc.undo()
    return {"ok": True, "undone": done}


# ---------------------------------------------------------------- file

def save_document(path=None, overwrite=False):
    """Senza path salva sul file gia' associato al documento (se e' dentro la
    cartella di lavoro). Con path: salva con nome, relativo alla cartella di lavoro."""
    doc = _doc()
    if not path:
        if not doc.FileName:
            raise ValueError("documento mai salvato: indica path (es. 'staffa.FCStd')")
        ok, real, root = _inside_root(doc.FileName)
        if not ok:
            raise PermissionError(f"il file del documento e' fuori dalla cartella di lavoro {root}: {real}")
        doc.save()
        return {"ok": True, "path": real}
    target = _target_path(path, (".fcstd",), bool(overwrite))
    doc.saveAs(target)
    return {"ok": True, "path": target}


def export(path, objects=None, overwrite=False, stl_tolerance_mm=0.05):
    """STEP (.step/.stp) o STL (.stl). Di default esporta il solido di ogni Body."""
    doc = _doc()
    target = _target_path(path, (".step", ".stp", ".stl"), bool(overwrite))
    if objects:
        objs = [_obj(n) for n in objects]
    else:
        objs = [o for o in doc.Objects if o.TypeId == "PartDesign::Body"]
    shapes = [o.Shape for o in objs if not o.Shape.isNull()]
    if not shapes:
        raise ValueError("nessun solido da esportare")
    shape = shapes[0] if len(shapes) == 1 else Part.makeCompound(shapes)
    result = {"ok": True, "path": target, "objects": [o.Name for o in objs]}
    if target.lower().endswith(".stl"):
        import MeshPart
        mesh = MeshPart.meshFromShape(Shape=shape, LinearDeflection=float(stl_tolerance_mm),
                                      AngularDeflection=math.radians(28.5), Relative=False)
        mesh.write(target)
        result["facets"] = mesh.CountFacets
    else:
        shape.exportStep(target)
    result["bytes"] = os.path.getsize(target)
    return result


# ---------------------------------------------------------------- vista

def screenshot(view="isometric", target=None, width=800, height=600):
    """view: isometric|front|top|right|sketch. Richiede la GUI."""
    import FreeCADGui as Gui
    gdoc = Gui.ActiveDocument
    if gdoc is None:
        raise RuntimeError("nessun documento aperto nella GUI")
    v = gdoc.ActiveView
    if view == "sketch":
        if not target:
            raise ValueError("view='sketch' richiede target = nome dello sketch")
        v.setCameraOrientation(_obj(target).getGlobalPlacement().Rotation)
    else:
        {"isometric": v.viewIsometric, "front": v.viewFront,
         "top": v.viewTop, "right": v.viewRight}[view]()
    v.fitAll()
    fd, path = tempfile.mkstemp(suffix=".png", prefix="claudecad_")
    os.close(fd)
    try:
        v.saveImage(path, int(width), int(height), "Current")
        with open(path, "rb") as fh:
            data = base64.b64encode(fh.read()).decode("ascii")
    finally:
        os.remove(path)
    return {"ok": True, "png_base64": data}
