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
import re
import tempfile

import FreeCAD as App
import Part
import Sketcher

VERSION = "0.12.0"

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
    "set_parameter",
    "get_parameters",
    "link_to_parameter",
    "unlink_parameter",
    "delete_parameter",
    "promote_to_parameters",
    "try_parameters",
    "thickness", "draft", "loft", "sweep", "helix", "add_text", "edit_text", "import_dxf",
    "revolve",
    "groove",
    "find_edges",
    "fillet",
    "chamfer",
    "hole",
    "linear_pattern",
    "polar_pattern",
    "mirror",
    "update_plan",
    "set_step_status",
    "get_plan",
    "rollback_to_step",
    "restore_rolled_back_steps",
    "list_documents",
    "set_active_document",
    "set_body_placement",
    "find_faces",
    "align_bodies",
    "check_interference",
    "create_drawing",
    "set_title_block",
    "find_view_edges",
    "add_dimension",
    "auto_dimension",
    "add_section",
    "drawing_layout",
    "move_dimension",
    "export_drawing",
    "delete_drawing",
    "rename_object",
    "set_visibility",
    "create_assembly",
    "add_part",
    "ground_part",
    "add_joint",
    "solve_assembly",
    "get_assembly",
    "bill_of_materials",
    "drive_joint",
    "set_joint_limits",
    "create_assembly_drawing",
    "add_gear",
    "gear_pair",
    "couple_joints",
    "delete_objects",
    "delete_joints",
    "remove_part",
    "create_exploded_view",
    "get_exploded_view",
    "edit_exploded_view",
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


# Numerazione delle transazioni di Claude: unica nell'intera sessione di FreeCAD e
# marcata con un identificativo di sessione. La cronologia di undo non si salva nel
# file, mentre i segni di inizio dei passi si': il codice di sessione impedisce di
# confondere numeri di sessioni diverse dopo una riapertura.
# Codice di sessione e contatore stanno in claudecad_state, che reload_addon non
# ricarica: dopo una ricarica la numerazione continua.
import claudecad_state as _state  # noqa: E402

SESSION = _state.SESSION
_SEQ_RE = re.compile(r"^Claude#([0-9a-f]+)-(\d+): ")
_next_seq = _state.next_seq


def _seq_of(name):
    """Numero della transazione se e' di Claude in questa sessione, altrimenti None."""
    m = _SEQ_RE.match(name or "")
    if not m or m.group(1) != SESSION:
        return None
    return int(m.group(2))


def _peek_seq(doc=None):
    return _next_seq[0]


class ModelError(Exception):
    """L'operazione ha reso non valido il modello ed e' stata annullata.
    details va nella risposta all'MCP (errori, causa probabile, volumi)."""

    def __init__(self, message, details):
        super().__init__(message)
        self.details = details


def _counts_for_rollback(o):
    # Le tavole TechDraw non bloccano: con la GUI il loro stato puo' essere
    # transitorio (calcolo delle linee nascoste in un thread).
    return not o.TypeId.startswith("TechDraw::")


def _snapshot(doc):
    state = {}
    for o in doc.Objects:
        try:
            state[o.Name] = bool(o.isValid())
        except Exception:
            state[o.Name] = True
    return state, _volumes(doc), _assembly_violations(doc)


def _assembly_violations(doc):
    if not any(o.TypeId == "Assembly::AssemblyObject" for o in doc.Objects):
        return {}
    import claudecad_assembly
    return claudecad_assembly.violations(doc)


def _err_info(o):
    info = {"name": o.Name, "label": o.Label, "type": o.TypeId}
    try:
        info["status"] = o.getStatusString()
    except Exception:
        pass
    if o.TypeId == "Sketcher::SketchObject":
        try:
            rep = _sketch_report(o)
            info["sketch"] = {k: rep[k] for k in ("dof", "conflicting", "redundant", "malformed")
                              if k in rep}
        except Exception:
            pass
    return info


def _diagnose(doc, before):
    """Confronto prima/dopo: errori nuovi, risolti, gia' presenti; causa probabile
    (il primo oggetto in errore che non dipende da altri oggetti in errore)."""
    valid_before, vol_before, viol_before = before
    new, resolved, persistent, drawing = [], [], [], []
    bad_now = set()
    for o in doc.Objects:
        try:
            ok = bool(o.isValid())
        except Exception:
            ok = True
        was = valid_before.get(o.Name, True)
        if not ok:
            bad_now.add(o.Name)
            if not _counts_for_rollback(o):
                drawing.append(_err_info(o))
            elif was:
                new.append(o)
            else:
                persistent.append(_err_info(o))
        elif not was and o.Name in valid_before:
            resolved.append({"name": o.Name, "label": o.Label})
    cause = None
    for o in new:
        deps = {d.Name for d in o.OutListRecursive}
        if not deps & bad_now:
            cause = _err_info(o)
            break
    vol_after = _volumes(doc)
    volumes = {k: [vol_before.get(k), v] for k, v in vol_after.items()
               if vol_before.get(k) is None or abs(vol_before[k] - v) > 1e-6}
    diag = {"new_errors": [_err_info(o) for o in new], "resolved": resolved,
            "persistent_errors": persistent}
    # vincoli d'assieme: il solutore puo' dichiarare riuscita una soluzione che
    # lascia vincoli violati; quelli violati da questa operazione sono errori nuovi
    viol_after = _assembly_violations(doc)
    new_viol = [v for k, v in viol_after.items() if k not in viol_before]
    if new_viol:
        diag["new_errors"] += [{"name": v["joint"], "label": v["label"], "type": "Joint",
                                "status": f"vincolo {v['type']} violato: {v['detail']}"}
                               for v in new_viol]
        if not cause:
            diag["probable_cause"] = diag["new_errors"][-len(new_viol)]
    if cause:
        diag["probable_cause"] = cause
    if drawing:
        diag["drawing_errors"] = drawing
    if volumes:
        diag["volumes_mm3"] = volumes
    return diag


def _transaction(label, fn, allow_errors=False):
    """Esegue fn in una transazione. Dopo il ricalcolo confronta lo stato del
    modello con quello iniziale: se l'operazione ha introdotto errori la
    transazione viene annullata (salvo allow_errors) e si solleva ModelError."""
    doc = _doc()
    if not doc.UndoMode:  # documenti aperti da file senza GUI: undo spento
        doc.UndoMode = 1
    before = _snapshot(doc)
    seq = _next_seq[0]
    _next_seq[0] = seq + 1
    doc.openTransaction(f"Claude#{SESSION}-{seq}: {label}")
    try:
        result = fn(doc)
        doc.recompute()
        diag = _diagnose(doc, before)
    except Exception as e:
        doc.abortTransaction()
        doc.recompute()
        _log_action(doc, label, "errore", str(e), seq)
        raise
    if diag["new_errors"] and not allow_errors:
        doc.abortTransaction()
        doc.recompute()
        cause = diag.get("probable_cause") or diag["new_errors"][0]
        msg = (f"operazione '{label}' annullata: rende non valido {cause['label']} "
               f"({cause.get('status', 'errore')}). Il modello e' tornato allo stato precedente.")
        _log_action(doc, label, "annullata", msg, seq)
        raise ModelError(msg, {"rolled_back": True, **diag})
    doc.commitTransaction()
    _note_first_seq(doc, seq)
    _log_action(doc, label, "ok_errori" if diag["new_errors"] else "ok", None, seq)
    if isinstance(result, dict):
        notable = any(diag.get(k) for k in ("new_errors", "resolved", "persistent_errors",
                                             "drawing_errors", "volumes_mm3"))
        if notable:
            result["recompute"] = diag
        if diag["new_errors"]:
            result["ok"] = False
    return result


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


def _expressions(o):
    """{percorso senza punto iniziale: espressione} dal motore delle espressioni."""
    out = {}
    for item in getattr(o, "ExpressionEngine", []) or []:
        path, expr = item[0], item[1]
        out[str(path).lstrip(".")] = expr
    return out


def _constraint_paths(s, idx):
    c = s.Constraints[idx]
    paths = [f"Constraints[{idx}]"]
    if c.Name:
        paths.insert(0, f"Constraints.{c.Name}")
    return paths


def _constraint_expression(s, idx, exprs=None):
    exprs = _expressions(s) if exprs is None else exprs
    for p in _constraint_paths(s, idx):
        if p in exprs:
            return exprs[p]
    return None


def _named_dimensions(s):
    dims = {}
    exprs = _expressions(s)
    for i, c in enumerate(s.Constraints):
        val = _constraint_value(c)
        if c.Name and val is not None:
            expr = _constraint_expression(s, i, exprs)
            if expr:
                val = dict(val, expression=expr)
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

_QTY_PROPS = ("Radius", "Size", "Size2", "Angle", "Diameter", "Depth",
              "HoleCutDiameter", "HoleCutDepth", "Value", "Pitch", "Height")
_PLAIN_PROPS = ("DepthType", "ThreadType", "ThreadSize", "Threaded", "HoleCutType",
                "ChamferType", "Mode", "Occurrences", "Turns", "LeftHanded", "Ruled",
                "Join", "Transition")
_PARAM_FEATURES = ("PartDesign::Fillet", "PartDesign::Chamfer", "PartDesign::LinearPattern",
                   "PartDesign::PolarPattern", "PartDesign::Mirrored", "PartDesign::Thickness",
                   "PartDesign::Draft")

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
    for name in _QTY_PROPS:
        if name in props:
            v = getattr(o, name)
            p[name] = _r(v.Value if hasattr(v, "Value") else v)
    for name in _PLAIN_PROPS:
        if name in props:
            p[name] = getattr(o, name)
    if o.TypeId in ("PartDesign::LinearPattern", "PartDesign::PolarPattern") and "Offset" in props:
        p["Offset"] = _r(o.Offset.Value)
    if "Originals" in props:
        p["originals"] = [x.Name for x in o.Originals]
    if "Base" in props and isinstance(o.Base, tuple) and o.Base and hasattr(o.Base[0], "Name"):
        p["base"] = o.Base[0].Name
        p["edges"] = list(o.Base[1])
    exprs = _expressions(o)
    if exprs:
        p["expressions"] = exprs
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
    elif o.TypeId in _PARAM_FEATURES:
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
    if "String" in o.PropertiesList and "FontFile" in o.PropertiesList:
        info["text"] = {"string": o.String, "size_mm": _r(o.Size.Value),
                        "font": os.path.basename(o.FontFile)}
        sup = o.AttachmentSupport
        info["support"] = [x[0].Name for x in sup] if sup else []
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
            expr = _constraint_expression(s, i)
            if expr:
                item["expression"] = expr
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

SUPPORTED_FREECAD = ("1.1", "26.3")


def version():
    v = App.Version()
    fc = ".".join(v[:3])
    res = {"ok": True, "addon": VERSION, "freecad": fc,
           "freecad_build": str(v[3]) if len(v) > 3 else "",
           "workspace_root": _workspace_root()}
    if ".".join(v[:2]) not in SUPPORTED_FREECAD:
        res["warning"] = (f"FreeCAD {fc} non e' tra le versioni provate con ClaudeCAD ("
                          + ", ".join(SUPPORTED_FREECAD) + "): usa una di queste")
    return res


def get_state():
    doc = App.ActiveDocument
    if doc is None:
        return {"ok": True, "document": None, "workspace_root": _workspace_root(),
                "documents": _documents_brief()}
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
    others = [_obj_info(o) for o in doc.RootObjects
              if o.TypeId != "PartDesign::Body" and o.Name != SHEET_NAME]
    for binfo in bodies:
        pl = doc.getObject(binfo["name"]).Placement
        binfo["placement"] = _placement_info(pl)
        try:
            import claudecad_gears
            gi = claudecad_gears.gear_info(doc.getObject(binfo["name"]))
            if gi:
                binfo["gear"] = gi
        except Exception:
            pass
    state = {"ok": True, "document": doc.Name, "file": doc.FileName or None,
             "documents": _documents_brief(),
             "workspace_root": _workspace_root(), "bodies": bodies,
             "parameters": _list_parameters(doc) if _sheet(doc) else [],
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


def set_datum(sketch, constraint, value, allow_errors=False):
    """Cambia il valore di un vincolo dimensionale (mm, oppure gradi per Angle)."""
    def op(doc):
        s = _obj(sketch)
        idx = _constraint_index(s, constraint)
        c = s.Constraints[idx]
        if c.Type not in DATUM_TYPES:
            raise ValueError(f"il vincolo {idx} ({c.Type}) non ha un valore modificabile")
        expr = _constraint_expression(s, idx)
        if expr:
            raise PermissionError(
                f"la quota {c.Name or idx} e' guidata dall'espressione '{expr}': "
                "cambia il parametro con set_parameter, oppure scollegala con unlink_parameter")
        old = _constraint_value(c)
        val = math.radians(float(value)) if c.Type == "Angle" else float(value)
        s.setDatum(idx, val)
        doc.recompute()
        return {"ok": True, "constraint": idx, "name": c.Name or None, "old": old,
                "new": _constraint_value(s.Constraints[idx]), "status": _sketch_report(s)}
    return _transaction(f"quota {constraint}", op, bool(allow_errors))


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


def edit_feature(feature, length_mm=None, mode=None, symmetric=None, reversed=None,
                 allow_errors=False):
    """Modifica pad o pocket esistenti; i parametri None restano invariati."""
    def op(doc):
        f = _obj(feature)
        kind = f.TypeId.split("::")[-1]
        if kind not in ("Pad", "Pocket"):
            raise ValueError(f"{feature} e' {f.TypeId}: edit_feature supporta solo Pad e Pocket")
        exprs = _expressions(f)
        if length_mm is not None and "Length" in exprs:
            raise PermissionError(
                f"Length di {feature} e' guidata dall'espressione '{exprs['Length']}': "
                "cambia il parametro con set_parameter, oppure scollegala con unlink_parameter")
        before = _obj_info(f)
        _apply_extrude(f, kind, length_mm, mode, symmetric, reversed)
        doc.recompute()
        return {"ok": bool(f.isValid()), "before": before, "after": _obj_info(f)}
    return _transaction(f"modifica {feature}", op, bool(allow_errors))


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
    doc.recompute()
    if done:
        _log_action(doc, "annulla: " + "; ".join(_short_undo(n) for n in done), "ok")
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
        _log_action(doc, f"salva {os.path.basename(real)}", "ok")
        doc.save()
        _mark_saved(doc)
        return {"ok": True, "path": real}
    target = _target_path(path, (".fcstd",), bool(overwrite))
    _log_action(doc, f"salva come {os.path.basename(target)}", "ok")
    doc.saveAs(target)
    _mark_saved(doc)
    return {"ok": True, "path": target}


def _mark_saved(doc):
    """Il salvataggio dall'API non azzera l'indicatore di modifiche della GUI
    (FreeCAD 1.1.3): senza questo, chiudendo FreeCAD chiederebbe di salvare un file
    appena salvato e get_state riporterebbe unsaved_changes."""
    if App.GuiUp:
        try:
            import FreeCADGui
            g = FreeCADGui.getDocument(doc.Name)
            if g is not None:
                g.Modified = False
        except Exception:
            pass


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

def screenshot(view="isometric", target=None, width=800, height=600, exploded=None,
               labels=True):
    """view: isometric|front|top|right|sketch|page. Richiede la GUI.
    view='page': target = nome della pagina TechDraw.
    exploded: vista esplosa da mostrare (nome, o "" per l'unica dell'assieme attivo):
    l'assieme viene esploso per la foto, con linee ed etichette (labels), e rimontato."""
    if exploded is not None:
        if view in ("page", "sketch"):
            raise ValueError("exploded vale per le viste 3D: isometric, front, top, right")
        import claudecad_exploded as ce
        return ce.with_exploded(exploded or None,
                                lambda: screenshot(view, target, width, height), bool(labels),
                                view)
    if view == "page":
        if not target:
            raise ValueError("view='page' richiede target = nome della pagina")
        return page_screenshot(target, width)
    import FreeCADGui as Gui
    gdoc = Gui.ActiveDocument
    if gdoc is None:
        raise RuntimeError("nessun documento aperto nella GUI")
    v = gdoc.ActiveView
    # senza animazione: con le animazioni di navigazione attive l'immagine poteva
    # essere salvata a meta' della rotazione (vista dall'alto inclinata)
    anim = v.isAnimationEnabled() if hasattr(v, "isAnimationEnabled") else None
    if anim:
        v.stopAnimating()
        v.setAnimationEnabled(False)
    try:
        if view == "sketch":
            if not target:
                raise ValueError("view='sketch' richiede target = nome dello sketch")
            v.setCameraOrientation(_obj(target).getGlobalPlacement().Rotation)
        else:
            {"isometric": v.viewIsometric, "front": v.viewFront,
             "top": v.viewTop, "right": v.viewRight}[view]()
        v.fitAll()
    finally:
        if anim:
            v.setAnimationEnabled(True)
    fd, path = tempfile.mkstemp(suffix=".png", prefix="claudecad_")
    os.close(fd)
    try:
        v.saveImage(path, int(width), int(height), "Current")
        with open(path, "rb") as fh:
            data = base64.b64encode(fh.read()).decode("ascii")
    finally:
        os.remove(path)
    return {"ok": True, "png_base64": data}


# ---------------------------------------------------------------- parametri
#
# Foglio "Parametri": colonna A nome, B valore (con alias = nome), C descrizione.
# Le quote si collegano con espressioni del tipo "Parametri.spessore".

SHEET_NAME = "Parametri"
PARAM_UNITS = ("mm", "deg", "")
_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_CELL_RE = re.compile(r"^[A-Za-z]{1,3}[0-9]+$")
_IDENT_RE = re.compile(r"(?<![\w.])([A-Za-z_]\w*)(?![\w(])")


def _sheet(doc=None, create=False):
    doc = doc or _doc()
    sh = doc.getObject(SHEET_NAME)
    if sh is None and create:
        sh = doc.addObject("Spreadsheet::Sheet", SHEET_NAME)
        sh.Label = SHEET_NAME
        sh.set("A1", "Parametro")
        sh.set("B1", "Valore")
        sh.set("C1", "Descrizione")
    return sh


def _param_cell(sh, name):
    try:
        cell = sh.getCellFromAlias(name)
    except Exception:
        cell = None
    return cell or None


def _param_value(sh, cell):
    v = sh.get(cell)
    return _r(v.Value) if hasattr(v, "Value") else _r(v)


def _param_unit(sh, cell):
    m = re.match(r"^=?\s*[-+0-9.eE]+\s*(\S*)\s*$", sh.getContents(cell) or "")
    return m.group(1) if m else ""


def _users(doc, name):
    """Oggetti e percorsi la cui espressione usa il parametro."""
    pat = re.compile(r"(?:\b" + SHEET_NAME + r"|<<" + SHEET_NAME + r">>)\." + re.escape(name) + r"\b")
    found = []
    for o in doc.Objects:
        for path, expr in _expressions(o).items():
            if pat.search(expr):
                found.append({"object": o.Name, "target": path, "expression": expr})
    return found


def _touch_users(doc, names):
    """Segna da ricalcolare gli oggetti con espressioni sui parametri indicati.
    FreeCAD 26.3 (snapshot del 16/9/2026) dopo la riapertura di un file non
    ricalcolava uno sketch su piano datum quando cambiava la cella del foglio:
    toccare gli utilizzatori rende il ricalcolo esplicito, con ogni versione."""
    for name in names:
        for u in _users(doc, name):
            x = doc.getObject(u["object"])
            if x is not None:
                x.touch()


def _list_parameters(doc):
    sh = _sheet(doc)
    if sh is None:
        return []
    params = []
    for cell in sh.getNonEmptyCells():
        if not cell.startswith("B") or cell == "B1":
            continue
        alias = sh.getAlias(cell)
        if not alias:
            continue
        row = cell[1:]
        desc = sh.getContents("C" + row) or ""
        params.append({"name": alias, "value": _param_value(sh, cell),
                       "unit": _param_unit(sh, cell), "description": desc.lstrip("'") or None,
                       "cell": cell, "used_by": _users(doc, alias)})
    params.sort(key=lambda p: int(p["cell"][1:]))
    return params


def _free_row(sh):
    used = {int(c[1:]) for c in sh.getNonEmptyCells() if c[:1] in "ABC" and c[1:].isdigit()}
    row = 2
    while row in used:
        row += 1
    return row


def _check_param_name(name):
    if not _NAME_RE.match(name or "") or _CELL_RE.match(name) or name == SHEET_NAME:
        raise ValueError(f"nome parametro non valido: '{name}'. Usa lettere, cifre e _, "
                         "iniziando con una lettera, e non un indirizzo di cella (es. A1)")


def _content(value, unit):
    if unit not in PARAM_UNITS:
        raise ValueError(f"unita' '{unit}' non ammessa: usa 'mm', 'deg' o '' (numero puro)")
    num = repr(float(value))
    return f"={num} {unit}".rstrip()


def _volumes(doc):
    return {b.Name: round(b.Shape.Volume, 3) for b in doc.Objects
            if b.TypeId == "PartDesign::Body" and not b.Shape.isNull() and b.Shape.Solids}


def _recompute_report(doc):
    doc.recompute()
    errors = [{"name": o.Name, "label": o.Label, "status": o.getStatusString()}
              for o in doc.Objects if not o.isValid()]
    return errors, _volumes(doc)


def _resolve_target(o, target):
    """Percorso dell'espressione per una quota di sketch o una proprieta' di feature."""
    if o.TypeId == "Sketcher::SketchObject":
        idx = _constraint_index(o, target)
        c = o.Constraints[idx]
        if c.Type not in DATUM_TYPES:
            raise ValueError(f"il vincolo {target} ({c.Type}) non ha un valore collegabile")
        if not o.getDriving(idx):
            raise ValueError(f"il vincolo {target} e' di riferimento (non guida la geometria)")
        return _constraint_paths(o, idx)[0], f"quota {c.Name or idx}"
    if target in _PLACEMENT_TARGETS and "Placement" in o.PropertiesList:
        return target, f"posizione {target}"
    if target not in o.PropertiesList:
        raise KeyError(f"{o.Name} non ha la proprieta' '{target}'")
    return target, f"proprieta' {target}"


def _qualify(expression, names):
    """Antepone 'Parametri.' ai nomi di parametro scritti senza prefisso."""
    return _IDENT_RE.sub(lambda m: f"{SHEET_NAME}.{m.group(1)}" if m.group(1) in names else m.group(1),
                         str(expression))


def get_parameters():
    doc = _doc()
    params = _list_parameters(doc)
    return {"ok": True, "sheet": SHEET_NAME if _sheet(doc) else None,
            "parameters": params, "unused": [p["name"] for p in params if not p["used_by"]]}


def set_parameter(name, value, unit="mm", description=None, allow_errors=False):
    """Crea o aggiorna un parametro nel foglio Parametri e ricalcola."""
    _check_param_name(name)
    content = _content(value, unit)

    def op(doc):
        sh = _sheet(doc, create=True)
        cell = _param_cell(sh, name)
        created = cell is None
        old = None
        if created:
            row = _free_row(sh)
            cell = f"B{row}"
            sh.set(f"A{row}", "'" + name)
            sh.set(cell, content)
            sh.setAlias(cell, name)
        else:
            old = {"value": _param_value(sh, cell), "unit": _param_unit(sh, cell)}
            sh.set(cell, content)
        if description is not None:
            sh.set("C" + cell[1:], "'" + str(description))
        _touch_users(doc, [name])
        errors, volumes = _recompute_report(doc)
        return {"ok": not errors, "parameter": name, "created": created, "old": old,
                "new": {"value": _param_value(sh, cell), "unit": _param_unit(sh, cell)},
                "used_by": _users(doc, name), "errors": errors, "volumes_mm3": volumes}
    return _transaction(f"parametro {name}", op, bool(allow_errors))


# ---------------------------------------------------------------- prova dei requisiti (0.8.1)
#
# try_parameters cambia uno o piu' parametri, ricalcola, misura e annulla sempre:
# serve a verificare che un requisito ("fori a 10 mm dai bordi") resti vero quando
# cambiano le quote principali. Non lascia traccia nel modello ne' nella cronologia.

def _holes(body):
    """Fori cilindrici completi del solido: centro, asse, diametro e distanza del centro
    dai lati dell'ingombro nelle due direzioni perpendicolari all'asse (se l'asse e'
    parallelo a X, Y o Z)."""
    shape = body.Shape
    groups = {}
    for f in shape.Faces:
        srf = _surface(f)
        if srf is None or type(srf).__name__ != "Cylinder":
            continue
        u0, u1, v0, v1 = f.ParameterRange
        p = f.valueAt((u0 + u1) / 2, (v0 + v1) / 2)
        n = f.normalAt((u0 + u1) / 2, (v0 + v1) / 2)
        ax, c = srf.Axis, srf.Center
        radial = (p - c) - ax * ((p - c).dot(ax))
        if radial.Length < 1e-9 or n.dot(radial) >= 0:  # superficie convessa: non e' un foro
            continue
        # centro del foro: proiezione dell'asse sul piano medio della faccia
        mid = c + ax * ((p - c).dot(ax))
        key = (round(abs(ax.x), 3), round(abs(ax.y), 3), round(abs(ax.z), 3),
               round(mid.x - ax.x * mid.dot(ax), 2), round(mid.y - ax.y * mid.dot(ax), 2),
               round(mid.z - ax.z * mid.dot(ax), 2), round(srf.Radius, 3))
        g = groups.setdefault(key, {"span": 0.0, "axis": ax, "point": mid, "r": srf.Radius})
        g["span"] += abs(u1 - u0)
    bb = shape.BoundBox
    lim = {"x": (bb.XMin, bb.XMax), "y": (bb.YMin, bb.YMax), "z": (bb.ZMin, bb.ZMax)}
    out = []
    for g in groups.values():
        if g["span"] < 2 * math.pi - 1e-3:  # raccordi concavi e archi: non sono fori completi
            continue
        ax, pt = g["axis"], g["point"]
        main = max(("x", abs(ax.x)), ("y", abs(ax.y)), ("z", abs(ax.z)), key=lambda t: t[1])
        hole = {"center": [_r(pt.x), _r(pt.y), _r(pt.z)], "axis": [_r(ax.x), _r(ax.y), _r(ax.z)],
                "diameter": _r(2 * g["r"])}
        if main[1] > 1 - 1e-6:
            coord = {"x": pt.x, "y": pt.y, "z": pt.z}
            d = {}
            for k in ("x", "y", "z"):
                if k != main[0]:
                    d[k + "-"] = _r(coord[k] - lim[k][0])
                    d[k + "+"] = _r(lim[k][1] - coord[k])
            hole["edge_distance"] = d
            hole["min_edge_distance"] = min(d.values())
        out.append(hole)
    out.sort(key=lambda h: (h["center"][0], h["center"][1], h["center"][2]))
    return out


def _measure(doc):
    bodies = {}
    for b in doc.Objects:
        if b.TypeId != "PartDesign::Body" or b.Shape.isNull() or not b.Shape.Solids:
            continue
        bb = b.Shape.BoundBox
        bodies[b.Name] = {"volume_mm3": round(b.Shape.Volume, 3),
                          "size": [_r(bb.XLength), _r(bb.YLength), _r(bb.ZLength)],
                          "bbox": [_r(bb.XMin), _r(bb.YMin), _r(bb.ZMin), _r(bb.XMax), _r(bb.YMax), _r(bb.ZMax)],
                          "holes": _holes(b)}
    return bodies


def try_parameters(values, body=None):
    """Prova: imposta i parametri indicati ({nome: valore, ...}, unita' gia' presenti nel
    foglio), ricalcola, misura ingombri, volumi e fori di ogni Body, poi annulla sempre.
    Restituisce le misure prima e durante la prova e gli errori che la modifica darebbe."""
    doc = _doc()
    if not isinstance(values, dict) or not values:
        raise ValueError("values: {nome_parametro: valore, ...}")
    sh = _sheet(doc)
    if sh is None:
        raise ValueError("il documento non ha il foglio Parametri")
    cells = {}
    for name, value in values.items():
        cell = _param_cell(sh, str(name))
        if cell is None:
            raise KeyError(f"parametro '{name}' inesistente")
        cells[str(name)] = (cell, _content(float(value), _param_unit(sh, cell)))
    if not doc.UndoMode:
        doc.UndoMode = 1
    before_valid = _snapshot(doc)
    before = _measure(doc)
    undo_top = list(doc.UndoNames)
    doc.openTransaction("ClaudeCAD prova parametri")
    try:
        for name, (cell, content) in cells.items():
            sh.set(cell, content)
        _touch_users(doc, cells)
        doc.recompute()
        diag = _diagnose(doc, before_valid)
        during = _measure(doc)
    finally:
        doc.abortTransaction()
        _touch_users(doc, cells)
        doc.recompute()
    restored = _measure(doc) == before and list(doc.UndoNames) == undo_top
    if body:
        _obj(body)
        before = {k: v for k, v in before.items() if k == body}
        during = {k: v for k, v in during.items() if k == body}
    label = "prova " + ", ".join(f"{k}={v}" for k, v in values.items())
    _log_action(doc, label, "prova", None if restored else "modello non ripristinato")
    res = {"ok": not diag["new_errors"], "values": {k: c.lstrip("=") for k, (_, c) in cells.items()},
           "before": before, "trial": during, "restored": restored}
    if diag["new_errors"]:
        res["errors"] = diag["new_errors"]
        res["probable_cause"] = diag.get("probable_cause")
    if not restored:
        res["warning"] = "il modello non e' tornato esattamente allo stato precedente: controlla con get_state"
    return res


def link_to_parameter(object, target, expression):
    """Collega una quota di sketch (nome/indice del vincolo) o una proprieta' di
    feature (es. Length) a un'espressione sui parametri."""
    def op(doc):
        o = _obj(object)
        path, what = _resolve_target(o, target)
        names = {p["name"] for p in _list_parameters(doc)}
        expr = _qualify(expression, names)
        refs = re.findall(SHEET_NAME + r"\.(\w+)", expr)
        missing = [r for r in refs if r not in names]
        if missing:
            raise KeyError(f"parametri inesistenti: {', '.join(missing)}. Creali con set_parameter")
        previous = _expressions(o).get(path.lstrip("."))
        o.setExpression(path, expr)
        errors, volumes = _recompute_report(doc)
        info = {"ok": not errors, "object": o.Name, "target": path, "linked": what,
                "expression": expr, "errors": errors, "volumes_mm3": volumes}
        if previous:
            info["previous_expression"] = previous
            freed = [n for n in sorted(set(re.findall(SHEET_NAME + r"\.(\w+)", previous)))
                     if n in names and not _users(doc, n)]
            if freed:
                info["now_unused"] = freed
        if o.TypeId == "Sketcher::SketchObject":
            info["status"] = _sketch_report(o)
        else:
            info["feature"] = _obj_info(o)
        return info
    return _transaction(f"collega {object}.{target}", op)


def unlink_parameter(object, target):
    """Rimuove il collegamento; la quota mantiene il valore corrente."""
    def op(doc):
        o = _obj(object)
        path, what = _resolve_target(o, target)
        if path not in _expressions(o):
            raise ValueError(f"{object}: {what} non e' collegata a un parametro")
        o.setExpression(path, None)
        errors, volumes = _recompute_report(doc)
        return {"ok": not errors, "object": o.Name, "unlinked": what,
                "errors": errors, "volumes_mm3": volumes}
    return _transaction(f"scollega {object}.{target}", op)


def delete_parameter(name, force=False):
    """Elimina un parametro. Se e' usato serve force=True, che prima scollega le quote."""
    def op(doc):
        sh = _sheet(doc)
        cell = _param_cell(sh, name) if sh else None
        if cell is None:
            raise KeyError(f"parametro '{name}' non trovato")
        users = _users(doc, name)
        if users and not force:
            raise PermissionError(
                f"il parametro '{name}' e' usato da {len(users)} quote: "
                + ", ".join(f"{u['object']}.{u['target']}" for u in users)
                + ". Scollegale con unlink_parameter o ripeti con force=true")
        for u in users:
            doc.getObject(u["object"]).setExpression(u["target"], None)
        row = cell[1:]
        try:
            sh.setAlias(cell, "")
        except Exception:
            pass  # clear() rimuove comunque anche l'alias
        for col in "ABC":
            sh.clear(col + row)
        errors, volumes = _recompute_report(doc)
        return {"ok": not errors, "deleted": name, "unlinked": users,
                "errors": errors, "volumes_mm3": volumes}
    return _transaction(f"elimina parametro {name}", op)


def promote_to_parameters(sketch, names=None):
    """Crea un parametro per ogni quota nominata dello sketch (valore attuale) e la collega.
    Se esiste gia' un parametro con lo stesso nome: collega solo se il valore coincide."""
    def op(doc):
        s = _obj(sketch)
        sh = _sheet(doc, create=True)
        wanted = set(names) if names else None
        exprs = _expressions(s)
        done, skipped = [], []
        for idx, c in enumerate(s.Constraints):
            if not c.Name or c.Type not in DATUM_TYPES:
                continue
            if wanted is not None and c.Name not in wanted:
                continue
            if _constraint_expression(s, idx, exprs):
                skipped.append({"name": c.Name, "reason": "gia' collegata"})
                continue
            if not s.getDriving(idx):
                skipped.append({"name": c.Name, "reason": "quota di riferimento"})
                continue
            try:
                _check_param_name(c.Name)
            except ValueError as e:
                skipped.append({"name": c.Name, "reason": str(e)})
                continue
            val = _constraint_value(c)
            cell = _param_cell(sh, c.Name)
            if cell is not None:
                existing = _param_value(sh, cell)
                if abs(existing - val["value"]) > 1e-6:
                    skipped.append({"name": c.Name, "reason":
                                    f"esiste gia' il parametro con valore {existing}, diverso da {val['value']}"})
                    continue
                action = "collegata a parametro esistente"
            else:
                row = _free_row(sh)
                cell = f"B{row}"
                sh.set(f"A{row}", "'" + c.Name)
                sh.set(cell, _content(val["value"], val["unit"]))
                sh.setAlias(cell, c.Name)
                doc.recompute()
                action = "parametro creato"
            s.setExpression(_constraint_paths(s, idx)[0], f"{SHEET_NAME}.{c.Name}")
            done.append({"name": c.Name, "value": val["value"], "unit": val["unit"], "action": action})
        if wanted:
            found = {d["name"] for d in done} | {k["name"] for k in skipped}
            for n in sorted(wanted - found):
                skipped.append({"name": n, "reason": "quota nominata non trovata nello sketch"})
        errors, volumes = _recompute_report(doc)
        return {"ok": not errors, "promoted": done, "skipped": skipped,
                "errors": errors, "volumes_mm3": volumes, "status": _sketch_report(s)}
    return _transaction(f"parametrizza {sketch}", op)


# ---------------------------------------------------------------- feature fase 4

_SKETCH_AXES = {"sketch_h": "H_Axis", "sketch_v": "V_Axis"}
_ORIGIN_AXES = {"X": "X_Axis", "Y": "Y_Axis", "Z": "Z_Axis"}
_ORIGIN_PLANES_SHORT = {"XY": "XY_Plane", "XZ": "XZ_Plane", "YZ": "YZ_Plane"}
_TOL = 1e-4


def _body_of(o):
    body = o.getParentGeoFeatureGroup()
    if body is None or body.TypeId != "PartDesign::Body":
        raise RuntimeError(f"{o.Name} non appartiene a un Body")
    return body


def _default_body(body=None):
    if body:
        return _obj(body)
    bodies = [o for o in _doc().Objects if o.TypeId == "PartDesign::Body"]
    if len(bodies) != 1:
        raise ValueError(f"il documento ha {len(bodies)} Body: indica quale con il parametro body")
    return bodies[0]


def _axis_ref(body, sketch, axis):
    """Riferimento (oggetto, [sottoelemento]) per assi di rivoluzione e direzioni."""
    if axis in _SKETCH_AXES:
        if sketch is None:
            raise ValueError(f"l'asse '{axis}' richiede uno sketch")
        return (sketch, [_SKETCH_AXES[axis]])
    key = str(axis).upper()
    if key in _ORIGIN_AXES:
        for f in body.Origin.OriginFeatures:
            if getattr(f, "Role", "") == _ORIGIN_AXES[key]:
                return (f, [""])
    raise ValueError(f"asse '{axis}' non valido: usa sketch_h, sketch_v, X, Y o Z")


def _plane_ref(body, plane):
    key = str(plane).upper()
    if key in _ORIGIN_PLANES_SHORT:
        return (_origin_plane(body, _ORIGIN_PLANES_SHORT[key]), [""])
    if plane in ORIGIN_PLANES:
        return (_origin_plane(body, plane), [""])
    return (_obj(plane), [""])


def _set_if(o, prop, value):
    if prop in o.PropertiesList:
        setattr(o, prop, value)
        return True
    return False


def _finish(doc, f):
    doc.recompute()
    return {"ok": bool(f.isValid()), "feature": _obj_info(f)}


# --- rivoluzioni

def _revolution(kind, sketch, axis, angle_deg, symmetric, reversed_, label):
    def op(doc):
        s = _obj(sketch)
        body = _body_of(s)
        f = body.newObject(f"PartDesign::{kind}", kind)
        if label:
            f.Label = label
        f.Profile = s
        f.ReferenceAxis = _axis_ref(body, s, axis)
        f.Angle = float(angle_deg)
        if symmetric:
            if not _set_if(f, "SideType", "Symmetric"):
                _set_if(f, "Midplane", True)
        _set_if(f, "Reversed", bool(reversed_))
        s.Visibility = False
        return _finish(doc, f)
    return _transaction(f"{kind.lower()} {sketch}", op)


def revolve(sketch, axis="sketch_v", angle_deg=360.0, symmetric=False, reversed=False, label=None):
    return _revolution("Revolution", sketch, axis, angle_deg, symmetric, reversed, label)


def groove(sketch, axis="sketch_v", angle_deg=360.0, symmetric=False, reversed=False, label=None):
    return _revolution("Groove", sketch, axis, angle_deg, symmetric, reversed, label)


# --- spigoli

_CURVE_TYPES = {"Ellipse": "ellipse", "BSplineCurve": "bspline", "BezierCurve": "bspline",
                "Hyperbola": "other", "Parabola": "other", "OffsetCurve": "other"}
_SURFACE_TYPES = {"Cone": "cone", "Sphere": "sphere", "Toroid": "torus",
                  "BSplineSurface": "bspline", "BezierSurface": "bspline"}


def _curve(e):
    """Curva dello spigolo, oppure None. Gli spigoli degeneri (lunghezza zero, nei
    vertici dove si incontrano piu' raccordi) e alcuni tipi di curva fanno fallire
    e.Curve con 'undefined curve type'."""
    if e.Degenerated:
        return None
    try:
        return e.Curve
    except Exception:
        return None


def _surface(f):
    try:
        return f.Surface
    except Exception:
        return None


def _edge_info(i, e):
    c = _curve(e)
    info = {"name": f"Edge{i + 1}", "length": _r(e.Length)}
    if c is None or not e.Vertexes:
        info["type"] = "other"
    elif isinstance(c, Part.Line):
        a, b = e.Vertexes[0].Point, e.Vertexes[-1].Point
        d = (b - a)
        if d.Length > 0:
            d.normalize()
        info.update(type="line", start=[_r(a.x), _r(a.y), _r(a.z)], end=[_r(b.x), _r(b.y), _r(b.z)],
                    direction=[_r(d.x), _r(d.y), _r(d.z)])
    elif isinstance(c, Part.Circle):
        info.update(type="circle", center=[_r(c.Center.x), _r(c.Center.y), _r(c.Center.z)],
                    radius=_r(c.Radius), axis=[_r(c.Axis.x), _r(c.Axis.y), _r(c.Axis.z)],
                    full=len(e.Vertexes) <= 1 or e.Vertexes[0].Point.isEqual(e.Vertexes[-1].Point, _TOL))
    elif type(c).__name__ == "Ellipse":
        info.update(type="ellipse", center=[_r(c.Center.x), _r(c.Center.y), _r(c.Center.z)],
                    major_radius=_r(c.MajorRadius), minor_radius=_r(c.MinorRadius),
                    axis=[_r(c.Axis.x), _r(c.Axis.y), _r(c.Axis.z)])
    else:
        info["type"] = _CURVE_TYPES.get(type(c).__name__, "other")
    bb = e.BoundBox
    info["bbox"] = [_r(bb.XMin), _r(bb.YMin), _r(bb.ZMin), _r(bb.XMax), _r(bb.YMax), _r(bb.ZMax)]
    return info


def _edge_matches(info, where, tol):
    axis_idx = {"x": 0, "y": 1, "z": 2}
    t = where.get("type")
    if t and info["type"] != t:
        return False
    par = where.get("parallel_to")  # solo linee
    if par:
        i = axis_idx[par.lower()]
        if info["type"] != "line" or abs(abs(info["direction"][i]) - 1) > tol:
            return False
    ax = where.get("axis")  # solo cerchi: asse del cerchio
    if ax:
        i = axis_idx[ax.lower()]
        if info["type"] != "circle" or abs(abs(info["axis"][i]) - 1) > tol:
            return False
    bb = info["bbox"]
    for k, i in axis_idx.items():
        if k in where:  # tutto lo spigolo alla coordinata indicata
            v = float(where[k])
            if abs(bb[i] - v) > tol or abs(bb[i + 3] - v) > tol:
                return False
        if f"{k}_min" in where and bb[i] < float(where[f"{k}_min"]) - tol:
            return False
        if f"{k}_max" in where and bb[i + 3] > float(where[f"{k}_max"]) + tol:
            return False
    if "radius" in where and (info["type"] != "circle" or abs(info["radius"] - float(where["radius"])) > tol):
        return False
    if "length" in where and abs(info["length"] - float(where["length"])) > tol:
        return False
    return True


def find_edges(where=None, body=None):
    """Spigoli del solido corrente (Tip del Body) filtrati per criteri geometrici."""
    b = _default_body(body)
    tip = b.Tip
    if tip is None or tip.Shape.isNull() or not tip.Shape.Solids:
        raise ValueError(f"{b.Name} non ha ancora un solido")
    where = dict(where or {})
    tol = float(where.pop("tolerance", 1e-3))
    # b.Shape = solido del Tip nella posizione del Body (coordinate globali), stessi nomi EdgeN
    edges, degenerated = [], 0
    for i, e in enumerate(b.Shape.Edges):
        if e.Degenerated:  # punti, non spigoli: non si raccordano ne' si quotano
            degenerated += 1
            continue
        edges.append(_edge_info(i, e))
    found = [e for e in edges if _edge_matches(e, where, tol)]
    res = {"ok": True, "body": b.Name, "solid": tip.Name, "total_edges": len(edges),
           "count": len(found), "edges": found}
    if degenerated:
        res["degenerated_skipped"] = degenerated
    return res


def _dressup(kind, edges, body, label, configure):
    def op(doc):
        b = _default_body(body)
        tip = b.Tip
        n = len(tip.Shape.Edges)
        bad = [e for e in edges if not (str(e).startswith("Edge") and str(e)[4:].isdigit()
                                         and 1 <= int(str(e)[4:]) <= n)]
        if not edges or bad:
            raise ValueError(f"spigoli non validi per {tip.Name} (Edge1..Edge{n}): {bad or 'nessuno'}. "
                             "Usa find_edges")
        f = b.newObject(f"PartDesign::{kind}", kind)
        if label:
            f.Label = label
        f.Base = (tip, [str(e) for e in edges])
        configure(f)
        return _finish(doc, f)
    return _transaction(f"{kind.lower()} {len(edges)} spigoli", op)


def fillet(edges, radius_mm, label=None, body=None):
    def cfg(f):
        f.Radius = float(radius_mm)
    return _dressup("Fillet", edges, body, label, cfg)


def chamfer(edges, size_mm, size2_mm=None, angle_deg=None, label=None, body=None):
    if size2_mm is not None and angle_deg is not None:
        raise ValueError("indica size2_mm oppure angle_deg, non entrambi")

    def cfg(f):
        if size2_mm is not None:
            f.ChamferType = "Two distances"
            f.Size2 = float(size2_mm)
        elif angle_deg is not None:
            f.ChamferType = "Distance and Angle"
            f.Angle = float(angle_deg)
        else:
            f.ChamferType = "Equal distance"
        f.Size = float(size_mm)
    return _dressup("Chamfer", edges, body, label, cfg)


# --- fori

def hole(sketch, diameter_mm=None, thread=None, depth_mm=None, through_all=False, cut=None,
         cut_diameter_mm=None, cut_depth_mm=None, countersink_angle_deg=None, reversed=False,
         label=None):
    """Foro PartDesign su ogni cerchio dello sketch. thread: es. 'M6x1.0' (senza
    geometria del filetto: diametro di preforatura). cut: counterbore | countersink."""
    if (diameter_mm is None) == (thread is None):
        raise ValueError("indica diameter_mm oppure thread, non entrambi")
    if not through_all and depth_mm is None:
        raise ValueError("indica depth_mm oppure through_all=true")
    if cut not in (None, "counterbore", "countersink"):
        raise ValueError("cut deve essere 'counterbore', 'countersink' o null")
    if cut and cut_diameter_mm is None:
        raise ValueError("cut richiede cut_diameter_mm")
    if cut == "counterbore" and cut_depth_mm is None:
        raise ValueError("counterbore richiede cut_depth_mm")

    def op(doc):
        s = _obj(sketch)
        body = _body_of(s)
        h = body.newObject("PartDesign::Hole", "Hole")
        if label:
            h.Label = label
        h.Profile = s
        try:
            h.BaseProfileType = "Circles and Arcs"
        except Exception:
            pass
        if thread:
            for ttype in ("ISOMetricProfile", "ISOMetricFineProfile"):
                h.ThreadType = ttype
                if thread in h.getEnumerationsOfProperty("ThreadSize"):
                    break
            else:
                raise ValueError(f"filettatura '{thread}' non trovata (es. M6x1.0, M8x1.25, M8x1.0)")
            h.ThreadSize = thread
            h.Threaded = True
            h.ModelThread = False
        else:
            h.ThreadType = "None"
            h.Diameter = float(diameter_mm)
        if through_all:
            h.DepthType = "ThroughAll"
        else:
            h.DepthType = "Dimension"
            h.Depth = float(depth_mm)
        h.DrillPoint = "Flat"
        if cut:
            h.HoleCutType = "Counterbore" if cut == "counterbore" else "Countersink"
            h.HoleCutDiameter = float(cut_diameter_mm)
            if cut_depth_mm is not None:
                h.HoleCutDepth = float(cut_depth_mm)
            if countersink_angle_deg is not None:
                h.HoleCutCountersinkAngle = float(countersink_angle_deg)
        else:
            h.HoleCutType = "None"
        _set_if(h, "Reversed", bool(reversed))
        s.Visibility = False
        res = _finish(doc, h)
        if thread:
            res["thread_note"] = (f"filettatura {thread} registrata senza geometria: foro al diametro "
                                  f"di preforatura {_r(h.Diameter.Value)} mm")
        return res
    return _transaction(f"foro {sketch}", op)


# --- pattern e specchiature

def _transformed(kind, features, label, configure):
    def op(doc):
        objs = [_obj(n) for n in features]
        if not objs:
            raise ValueError("indica almeno una feature")
        body = _body_of(objs[0])
        if any(_body_of(o) is not body for o in objs):
            raise ValueError("le feature devono appartenere allo stesso Body")
        f = body.newObject(f"PartDesign::{kind}", kind)
        if label:
            f.Label = label
        f.Originals = objs
        configure(f, body, objs)
        # Il Body sposta il Tip solo sulle feature "solide"; alla creazione Originals
        # e' vuoto e FreeCAD la scambia per un figlio di MultiTransform: Tip esplicito.
        body.Tip = f
        return _finish(doc, f)
    return _transaction(f"{kind} {', '.join(features)}", op)


def _sketch_of(objs):
    for o in objs:
        prof = getattr(o, "Profile", None)
        if prof:
            return prof[0] if isinstance(prof, tuple) else prof
    return None


def _pattern_mode(f, suffix, length_mm, spacing_mm):
    if (length_mm is None) == (spacing_mm is None):
        raise ValueError("indica length_mm (estensione totale) oppure spacing_mm (passo), non entrambi")
    if spacing_mm is not None:
        setattr(f, "Mode" + suffix, "Spacing")
        setattr(f, "Offset" + suffix, float(spacing_mm))
    else:
        setattr(f, "Mode" + suffix, "Extent")
        setattr(f, "Length" + suffix, float(length_mm))


def linear_pattern(features, direction, count, length_mm=None, spacing_mm=None, direction2=None,
                   count2=1, length2_mm=None, spacing2_mm=None, label=None):
    def cfg(f, body, objs):
        sk = _sketch_of(objs)
        f.Direction = _axis_ref(body, sk, direction)
        _pattern_mode(f, "", length_mm, spacing_mm)
        f.Occurrences = int(count)
        if direction2:
            f.Direction2 = _axis_ref(body, sk, direction2)
            _pattern_mode(f, "2", length2_mm, spacing2_mm)
            f.Occurrences2 = int(count2)
        # FreeCAD 1.1.3: su una feature appena creata Spacings2 viene riempito con 0.0
        # (copie a distanza zero) invece di -1.0 (= usa il passo generale). Lo forziamo.
        for suffix, n in (("", int(count)), ("2", int(count2) if direction2 else 1)):
            if "Spacings" + suffix in f.PropertiesList:
                setattr(f, "Spacings" + suffix, [-1.0] * max(n - 1, 0))
    return _transformed("LinearPattern", features, label, cfg)


def polar_pattern(features, axis, count, angle_deg=360.0, label=None):
    def cfg(f, body, objs):
        f.Axis = _axis_ref(body, _sketch_of(objs), axis)
        _set_if(f, "Mode", "Extent")
        f.Angle = float(angle_deg)
        f.Occurrences = int(count)
    return _transformed("PolarPattern", features, label, cfg)


def mirror(features, plane, label=None):
    def cfg(f, body, objs):
        f.MirrorPlane = _plane_ref(body, plane)
    return _transformed("Mirrored", features, label, cfg)


# ---------------------------------------------------------------- piano (fase 3)
#
# Il piano sta nei metadati del documento (doc.Meta["ClaudeCAD.plan"], JSON) e si
# salva con il file .FCStd. Quando un passo e' in corso, la prima transazione di
# Claude eseguita viene registrata nel passo (session + first_seq). "Annulla da
# questo passo" annulla tutto fino a quella transazione compresa, che deve essere
# ancora presente nella cronologia di undo di questa sessione.

import json  # noqa: E402

PLAN_KEY = "ClaudeCAD.plan"
STATUSES = ("planned", "in_progress", "done", "error", "skipped")
_LOCKED = ("in_progress", "done", "error")


def _load_plan(doc):
    raw = dict(doc.Meta).get(PLAN_KEY)
    if not raw:
        return None
    return json.loads(raw)


def _save_plan(doc, plan):
    plan["rev"] = int(plan.get("rev", 0)) + 1
    meta = dict(doc.Meta)
    meta[PLAN_KEY] = json.dumps(plan, ensure_ascii=False)
    doc.Meta = meta
    return plan


def plan_revision(doc=None):
    """Usato dal pannello per sapere se ridisegnare: cambia con il piano e con il registro."""
    doc = doc or App.ActiveDocument
    if doc is None:
        return None
    p = _load_plan(doc)
    return (doc.Name, p.get("rev") if p else None, _load_log(doc)["n"])


# ---------------------------------------------------------------- cancellazione (0.11.1)
#
# Verificato su FreeCAD 1.1.3: Body.removeObject su una feature in mezzo alla
# cronologia ricollega la feature successiva alla precedente (BaseFeature) e sposta il
# Tip se serve; removeObjectsFromDocument + removeObject elimina un Body con tutto il
# contenuto; tutto si annulla con un solo undo se fatto in una transazione.
# FreeCAD elenca la feature successiva tra gli oggetti che "usano" la precedente solo
# per il collegamento BaseFeature: non e' una dipendenza vera e non blocca.

_DEL_CONTAINERS = ("PartDesign::Body", "App::Origin", "App::DocumentObjectGroup", "App::Part",
                   "Assembly::JointGroup")
_DEL_SKIP_PROPS = {"BaseFeature", "Group", "Origin", "_Body", "Tip", "ExpressionEngine",
                   "InList", "OutList"}


def _linked_objects(value, out):
    if value is None:
        return
    if hasattr(value, "TypeId") and hasattr(value, "Name"):
        out.add(value.Name)
    elif isinstance(value, (list, tuple)):
        for v in value:
            _linked_objects(v, out)


def _real_links(y):
    """Oggetti a cui y e' collegato per ragioni proprie (profilo, appoggio, riferimenti,
    espressioni), escluso il solo collegamento della cronologia (BaseFeature)."""
    out = set()
    for p in y.PropertiesList:
        if p in _DEL_SKIP_PROPS:
            continue
        try:
            t = y.getTypeIdOfProperty(p)
        except Exception:
            continue
        if "Link" not in t:
            continue
        try:
            _linked_objects(getattr(y, p), out)
        except Exception:
            pass
    for _, expr in getattr(y, "ExpressionEngine", []) or []:
        for x in y.OutList:
            if re.search(r"(?<![\w<])" + re.escape(x.Name) + r"\b", expr) or f"<<{x.Label}>>" in expr:
                out.add(x.Name)
    return out


def _owned(obj):
    """L'oggetto e tutto cio' che contiene (Body con origine e feature, assieme con
    vincoli e pezzi)."""
    out = {obj.Name}
    if obj.TypeId == "PartDesign::Body":
        for x in obj.Group:
            out.add(x.Name)
        if obj.Origin is not None:
            out.add(obj.Origin.Name)
            out |= {x.Name for x in obj.Origin.OriginFeatures}
    elif obj.TypeId == "Assembly::AssemblyObject":
        for x in obj.Group:
            out.add(x.Name)
            if x.TypeId in ("Assembly::JointGroup", "Assembly::ViewGroup"):
                out |= {j.Name for j in x.Group}
    elif _is_exploded_view(obj):
        out |= {x.Name for x in obj.Group}
    return out


def _is_exploded_view(x):
    return hasattr(getattr(x, "Proxy", None), "getExplodedShape") or (
        x.TypeId == "App::FeaturePython" and any(p.TypeId == "Assembly::ViewGroup" for p in x.InList))


def _is_exploded_step(x):
    return x.TypeId == "App::FeaturePython" and hasattr(x, "MovementTransform") and \
        hasattr(x, "References")


def _is_origin_part(x):
    return x.TypeId == "App::Origin" or (x.TypeId in ("App::Line", "App::Plane") and
                                         any(p.TypeId == "App::Origin" for p in x.InList))


def _refuse_delete(obj):
    t = obj.TypeId
    if t == "Spreadsheet::Sheet" and obj.Name == SHEET_NAME:
        return "e' il foglio Parametri: usa delete_parameter per i singoli parametri"
    if t.startswith("TechDraw::"):
        return "fa parte di una tavola: usa delete_drawing"
    if _is_origin_part(obj):
        return "fa parte dell'origine di un Body e non si elimina"
    if t == "Assembly::JointGroup":
        return "e' il gruppo dei vincoli di un assieme: usa delete_joints"
    if hasattr(obj, "JointType") or hasattr(obj, "ObjectToGround"):
        return "e' un vincolo di un assieme: usa delete_joints"
    if t == "App::Link" and any(p.TypeId == "Assembly::AssemblyObject" for p in obj.InList):
        return "e' un pezzo di un assieme: usa remove_part"
    if t == "Assembly::ViewGroup":
        return "e' il gruppo delle viste esplose: elimina le singole viste"
    if _is_exploded_step(obj):
        return "e' uno spostamento di una vista esplosa: usa edit_exploded_view (remove_steps)"
    return None


def _delete_plan(doc, names, with_dependents):
    objs = [_obj(n) for n in names]
    for x in objs:
        why = _refuse_delete(x)
        if why:
            raise ValueError(f"{x.Label}: {why}")
    targets = set()
    for x in objs:
        targets |= _owned(x)
    deps_all = []
    while True:
        found = []
        for y in doc.Objects:
            if y.Name in targets or y.TypeId in _DEL_CONTAINERS:
                continue
            if _real_links(y) & targets:
                found.append(y)
        if not found:
            break
        if not with_dependents:
            raise PermissionError(
                "non eliminato: altri oggetti dipendono da quelli indicati: "
                + ", ".join(f"{y.Label} ({y.TypeId.split('::')[-1]})" for y in found)
                + ". Elimina anche quelli con with_dependents=true (vedi prima preview=true)")
        for y in found:
            why = _refuse_delete(y)
            if why:
                raise ValueError(f"{y.Label} dipende dagli oggetti da eliminare e {why}")
            deps_all.append(y)
            targets |= _owned(y)
    return objs, targets, deps_all


def _do_delete(doc, targets):
    objs = [doc.getObject(n) for n in targets if doc.getObject(n) is not None]
    tops = [x for x in objs if x.TypeId in ("PartDesign::Body", "Assembly::AssemblyObject")]
    inside = set()
    for t in tops:
        inside |= _owned(t) - {t.Name}
    # feature e oggetti sciolti: dentro un Body dall'ultima alla prima, cosi' la
    # cronologia si ricollega passo per passo
    loose = [x for x in objs if x.Name not in inside and x not in tops]

    def order(x):
        b = x.getParentGeoFeatureGroup() if hasattr(x, "getParentGeoFeatureGroup") else None
        if b is not None and b.TypeId == "PartDesign::Body":
            g = [y.Name for y in b.Group]
            return (0, b.Name, -(g.index(x.Name) if x.Name in g else 0))
        return (1, "", 0)
    for x in sorted(loose, key=order):
        b = x.getParentGeoFeatureGroup() if hasattr(x, "getParentGeoFeatureGroup") else None
        if b is not None and b.TypeId == "PartDesign::Body":
            b.removeObject(x)
        if doc.getObject(x.Name) is not None:
            doc.removeObject(x.Name)
    shown = []
    for t in tops:
        if t.TypeId == "Assembly::AssemblyObject":
            bodies = [p.LinkedObject for p in t.Group if p.TypeId == "App::Link" and p.LinkedObject is not None]
            jg = [x for x in t.Group if x.TypeId in ("Assembly::JointGroup", "Assembly::ViewGroup")]
            for g in jg:
                for j in list(g.Group):
                    doc.removeObject(j.Name)
            for x in list(t.Group):
                if doc.getObject(x.Name) is not None:
                    doc.removeObject(x.Name)
            doc.removeObject(t.Name)
            for bd in bodies:  # add_part li aveva nascosti
                if doc.getObject(bd.Name) is not None and not any(
                        l.TypeId == "App::Link" for l in bd.InList):
                    bd.Visibility = True
                    shown.append(bd.Label)
        else:
            t.removeObjectsFromDocument()
            if doc.getObject(t.Name) is not None:
                doc.removeObject(t.Name)
    return shown


def delete_objects(names, with_dependents=False, preview=False):
    """Elimina feature, sketch, piani datum, testi, Body interi (con tutto il contenuto)
    o assiemi interi (vincoli e pezzi; i Body restano). Se altri oggetti dipendono da
    quelli indicati rifiuta e li elenca, salvo with_dependents=True. Una feature in
    mezzo alla cronologia viene tolta ricollegando la successiva alla precedente.
    preview=True: esegue la cancellazione in prova, misura volumi ed errori e annulla."""
    if isinstance(names, str):
        names = [names]
    if not names:
        raise ValueError("indica gli oggetti da eliminare")
    doc = _doc()
    objs, targets, deps = _delete_plan(doc, names, bool(with_dependents))
    listing = [{"name": n, "label": doc.getObject(n).Label, "type": doc.getObject(n).TypeId}
               for n in sorted(targets)
               if doc.getObject(n) is not None and not _is_origin_part(doc.getObject(n))]
    label = "elimina " + ", ".join(x.Label for x in objs)

    # chi usava cosa, prima della cancellazione: per segnalare sketch e piani orfani
    users = {}
    for d in listing:
        o_ = doc.getObject(d["name"])
        for x in o_.OutList:
            users.setdefault(x.Name, set()).add(o_.Name)
    if preview:
        if not doc.UndoMode:
            doc.UndoMode = 1
        before = _snapshot(doc)
        vb = _volumes(doc)
        undo_top = list(doc.UndoNames)
        doc.openTransaction("ClaudeCAD prova cancellazione")
        try:
            shown = _do_delete(doc, targets)
            doc.recompute()
            diag = _diagnose(doc, before)
            orphans = _orphans(doc, users)
            changes = _vol_changes(vb, _volumes(doc))
        finally:
            doc.abortTransaction()
            doc.recompute()
        restored = all(doc.getObject(d["name"]) is not None for d in listing) and \
            list(doc.UndoNames) == undo_top
        res = {"ok": not diag["new_errors"], "preview": True, "deleted": listing,
               "dependents": [y.Label for y in deps], "volumes_mm3": changes,
               "restored": restored}
        if orphans:
            res["left_unused"] = orphans
        if shown:
            res["bodies_shown"] = shown
        if diag["new_errors"]:
            res["errors"] = [o_ if isinstance(o_, dict) else _err_info(o_) for o_ in diag["new_errors"]]
            res["probable_cause"] = diag.get("probable_cause")
        _log_action(doc, "prova: " + label, "prova", None if restored else "documento non ripristinato")
        return res

    vb = _volumes(doc)

    def op(doc_):
        shown = _do_delete(doc_, targets)
        res = {"ok": True, "deleted": listing, "dependents": [y.Label for y in deps]}
        if shown:
            res["bodies_shown"] = shown
        doc_.recompute()
        orphans = _orphans(doc_, users)
        if orphans:
            res["left_unused"] = orphans
        res["volumes_mm3"] = _vol_changes(vb, _volumes(doc_))
        return res
    return _transaction(label, op)


def _vol_changes(before, after):
    """{body: [prima, dopo]} per i Body cambiati; dopo = None se eliminato."""
    return {k: [before.get(k), after.get(k)] for k in sorted(set(before) | set(after))
            if before.get(k) is None or after.get(k) is None or abs(before[k] - after[k]) > 1e-6}


def _orphans(doc, users):
    """Sketch e piani datum usati dagli oggetti eliminati e ora senza utilizzatori."""
    out = []
    for name, by in users.items():
        x = doc.getObject(name)
        if x is None or x.TypeId not in ("Sketcher::SketchObject", "PartDesign::Plane"):
            continue
        if not [y for y in x.InList if y.TypeId not in _DEL_CONTAINERS]:
            out.append(x.Label)
    return sorted(out)


# ---------------------------------------------------------------- registro delle azioni (0.8.0)
#
# Ogni operazione di Claude (riuscita, annullata automaticamente o fallita) finisce nel
# registro, nei metadati del documento: si salva con il file e il pannello lo mostra.
# Le operazioni fatte senza un passo in corso compaiono come "fuori piano".
# I metadati non seguono l'undo e non sono transazioni: il registro non interferisce
# con l'annullamento dei passi. Le modifiche manuali dell'utente non sono registrate.

LOG_KEY = "ClaudeCAD.log"
HISTORY_KEY = "ClaudeCAD.plan_history"
LOG_MAX = 200
HISTORY_MAX = 50


def _load_log(doc):
    raw = dict(doc.Meta).get(LOG_KEY)
    if not raw:
        return {"n": 0, "entries": []}
    try:
        log = json.loads(raw)
        log.setdefault("n", 0)
        log.setdefault("entries", [])
        return log
    except Exception:
        return {"n": 0, "entries": []}


def _short_undo(name):
    return _SEQ_RE.sub("", name or "")


def _log_action(doc, label, outcome, message=None, seq=None):
    """Aggiunge una voce al registro. Non deve mai far fallire l'operazione."""
    try:
        import time
        plan = _load_plan(doc)
        step = None
        if plan:
            running = [st["id"] for st in plan["steps"]
                       if st["status"] == "in_progress" and st.get("session") == SESSION]
            step = running[-1] if running else None
        log = _load_log(doc)
        log["n"] += 1
        log["entries"].append({
            "n": log["n"], "time": time.strftime("%Y-%m-%d %H:%M:%S"), "session": SESSION,
            "seq": seq, "label": str(label), "outcome": outcome, "step": step,
            "phase": (plan or {}).get("phase", 1) if plan else 0,
            "message": (str(message)[:400] if message else None)})
        log["entries"] = log["entries"][-LOG_MAX:]
        meta = dict(doc.Meta)
        meta[LOG_KEY] = json.dumps(log, ensure_ascii=False)
        doc.Meta = meta
    except Exception:
        pass


def _load_history(doc):
    raw = dict(doc.Meta).get(HISTORY_KEY)
    try:
        return json.loads(raw) if raw else []
    except Exception:
        return []


def _archive_plan(doc, plan):
    import time
    hist = _load_history(doc)
    counts = {st: sum(1 for s in plan["steps"] if s["status"] == st) for st in STATUSES}
    hist.append({"phase": plan.get("phase", 1), "title": plan["title"],
                 "closed": time.strftime("%Y-%m-%d %H:%M:%S"),
                 "log_start": plan.get("log_start", 0), "log_end": _load_log(doc)["n"],
                 "counts": counts,
                 "steps": [{k: s.get(k) for k in ("id", "title", "parent", "status", "objects", "note")}
                           for s in plan["steps"]]})
    hist = hist[-HISTORY_MAX:]
    meta = dict(doc.Meta)
    meta[HISTORY_KEY] = json.dumps(hist, ensure_ascii=False)
    doc.Meta = meta


def _log_view(doc, plan, limit=20):
    """Voci del registro della fase corrente (dall'inizio del piano attuale)."""
    log = _load_log(doc)
    start = plan.get("log_start", 0) if plan else 0
    current = [e for e in log["entries"] if e["n"] > start]
    out = [e for e in current if not e.get("step")]
    by_step = {}
    for e in current:
        if e.get("step"):
            by_step.setdefault(e["step"], []).append(e)
    return {"entries": current[-int(limit):] if limit else [], "out_of_plan": out,
            "by_step": by_step, "total": log["n"]}


def _step(plan, step_id):
    for s in plan["steps"]:
        if s["id"] == str(step_id):
            return s
    raise KeyError(f"passo '{step_id}' non trovato nel piano")


def _plan_view(doc, plan):
    if plan is None:
        return {"ok": True, "plan": None}
    steps = []
    for s in plan["steps"]:
        v = dict(s)
        v["missing_objects"] = [n for n in s.get("objects", []) if doc.getObject(n) is None]
        steps.append(v)
    counts = {st: sum(1 for s in plan["steps"] if s["status"] == st) for st in STATUSES}
    return {"ok": True, "plan": {"title": plan["title"], "rev": plan["rev"], "steps": steps,
                                 "counts": counts}}


def get_plan(log_limit=20):
    """Piano corrente, fasi precedenti e registro delle operazioni della fase corrente."""
    doc = _doc()
    plan = _load_plan(doc)
    res = _plan_view(doc, plan)
    lv = _log_view(doc, plan, log_limit)
    if res["plan"] is not None:
        res["plan"]["phase"] = plan.get("phase", 1)
    res["history"] = [{"phase": h["phase"], "title": h["title"], "closed": h["closed"],
                       "counts": h["counts"]} for h in _load_history(doc)]
    res["log"] = lv["entries"]
    res["out_of_plan_count"] = len(lv["out_of_plan"])
    return res


def _concluded(plan):
    return all(s["status"] in ("done", "skipped", "error") for s in plan["steps"])


def update_plan(title, steps, new_phase=False):
    """Scrive o aggiorna il piano. steps: [{"id", "title", "parent"?}] nell'ordine voluto.
    I passi gia' avviati, eseguiti o in errore devono restare, con lo stesso titolo.
    new_phase=True archivia il piano attuale e ne apre uno nuovo (lavoro nuovo su un
    documento esistente). Se il piano attuale e' concluso e i passi nuovi non lo
    conservano, la nuova fase si apre da sola."""
    doc = _doc()
    current = _load_plan(doc)
    if current is not None and not new_phase:
        try:
            _check_plan_update(current, steps)
        except PermissionError as e:
            if not _concluded(current):
                raise PermissionError(f"{e}. Se inizi un lavoro nuovo, usa new_phase=true: "
                                      "il piano attuale viene archiviato come fase precedente")
            new_phase = "auto"
    phase_info = None
    if current is not None and new_phase:
        _archive_plan(doc, current)
        phase_info = {"archived_phase": current.get("phase", 1), "auto": new_phase == "auto"}
        old = {"title": title, "steps": [], "rev": current.get("rev", 0),
               "phase": current.get("phase", 1) + 1, "log_start": _load_log(doc)["n"]}
    elif current is None:
        old = {"title": title, "steps": [], "rev": 0, "phase": 1, "log_start": _load_log(doc)["n"]}
    else:
        old = current
    old_by_id = {s["id"]: s for s in old["steps"]}
    new_steps, seen = [], set()
    for raw in steps:
        sid = str(raw.get("id", "")).strip()
        stitle = str(raw.get("title", "")).strip()
        if not sid or not stitle:
            raise ValueError("ogni passo richiede id e title")
        if sid in seen:
            raise ValueError(f"id duplicato: {sid}")
        seen.add(sid)
        parent = raw.get("parent")
        parent = str(parent) if parent not in (None, "") else None
        prev = old_by_id.get(sid)
        if prev and prev["status"] in _LOCKED and prev["title"] != stitle:
            raise PermissionError(f"il passo {sid} e' {prev['status']}: il titolo non si puo' cambiare")
        step = dict(prev) if prev else {"id": sid, "status": "planned", "objects": [],
                                        "note": None, "session": None, "first_seq": None}
        step.update(title=stitle, parent=parent)
        new_steps.append(step)
    for sid, prev in old_by_id.items():
        if sid not in seen and prev["status"] in _LOCKED:
            raise PermissionError(f"il passo {sid} e' {prev['status']} e non si puo' togliere dal piano; "
                                  "usa rollback_to_step per annullarlo")
    ids = [s["id"] for s in new_steps]
    for s in new_steps:
        if s["parent"] is not None:
            if s["parent"] not in seen or s["parent"] == s["id"]:
                raise ValueError(f"il passo {s['id']} ha parent '{s['parent']}' inesistente")
            if ids.index(s["parent"]) > ids.index(s["id"]):
                raise ValueError(f"il parent {s['parent']} deve precedere il passo {s['id']}")
    plan = _save_plan(doc, {"title": str(title), "steps": new_steps, "rev": old.get("rev", 0),
                            "phase": old.get("phase", 1), "log_start": old.get("log_start", 0)})
    # last_rollback non viene copiato: modificare il piano disattiva il ripristino
    res = _plan_view(doc, plan)
    res["plan"]["phase"] = plan["phase"]
    if phase_info:
        res["new_phase"] = phase_info
    return res


def _check_plan_update(old, steps):
    """Solleva PermissionError se steps toglie o rinomina passi bloccati di old."""
    old_by_id = {s["id"]: s for s in old["steps"]}
    seen = set()
    for raw in steps:
        sid = str(raw.get("id", "")).strip()
        seen.add(sid)
        prev = old_by_id.get(sid)
        if prev and prev["status"] in _LOCKED and prev["title"] != str(raw.get("title", "")).strip():
            raise PermissionError(f"il passo {sid} e' {prev['status']}: il titolo non si puo' cambiare")
    for sid, prev in old_by_id.items():
        if sid not in seen and prev["status"] in _LOCKED:
            raise PermissionError(f"il passo {sid} e' {prev['status']} e non si puo' togliere dal piano; "
                                  "usa rollback_to_step per annullarlo")


def set_step_status(id, status, objects=None, note=None):
    """Aggiorna lo stato di un passo. Va messo 'in_progress' PRIMA di eseguirlo:
    e' il punto da cui rollback_to_step potra' annullare."""
    if status not in STATUSES:
        raise ValueError(f"stato '{status}' non valido: {', '.join(STATUSES)}")
    doc = _doc()
    plan = _load_plan(doc)
    if plan is None:
        raise ValueError("nessun piano nel documento: usa update_plan")
    s = _step(plan, id)
    plan.pop("last_rollback", None)  # cambiare uno stato disattiva il ripristino
    if status == "in_progress" and s.get("session") != SESSION:
        s["session"], s["first_seq"] = SESSION, None
    if status == "planned":
        s["session"], s["first_seq"] = None, None
    s["status"] = status
    warnings = []
    if objects is not None:
        missing = [n for n in objects if doc.getObject(n) is None]
        if missing:
            warnings.append(f"oggetti inesistenti ignorati: {', '.join(missing)}")
        s["objects"] = [n for n in objects if doc.getObject(n) is not None]
    if note is not None:
        s["note"] = str(note) or None
    if status in ("done", "error") and s.get("session") != SESSION:
        warnings.append("passo senza inizio registrato (manca in_progress): "
                        "rollback_to_step non potra' annullarlo")
    plan = _save_plan(doc, plan)
    res = _plan_view(doc, plan)
    res["step"] = s
    if warnings:
        res["warnings"] = warnings
    return res


def _note_first_seq(doc, seq):
    """Dopo ogni transazione: registra seq come prima operazione dei passi in corso."""
    try:
        plan = _load_plan(doc)
    except Exception:
        return
    if not plan:
        return
    changed = False
    for st in plan["steps"]:
        if st["status"] == "in_progress" and st.get("session") == SESSION and st.get("first_seq") is None:
            st["first_seq"] = seq
            changed = True
    if changed:
        _save_plan(doc, plan)


def rollback_to_step(id, force=False):
    """Annulla il passo indicato e tutti quelli successivi, riportando il modello allo
    stato precedente all'avvio del passo. force=True accetta di annullare anche
    modifiche manuali fatte nel frattempo."""
    doc = _doc()
    plan = _load_plan(doc)
    if plan is None:
        raise ValueError("nessun piano nel documento")
    target = _step(plan, id)
    if target.get("session") is None:
        raise ValueError(f"il passo {id} non ha un inizio registrato (mai messo in_progress): "
                         "non so fin dove annullare")
    order = [st["id"] for st in plan["steps"]]
    following = plan["steps"][order.index(target["id"]):]
    if any(st.get("session") not in (None, SESSION) for st in following):
        raise RuntimeError("il passo e' stato eseguito in una sessione precedente di FreeCAD: "
                           "la sua cronologia di undo non esiste piu'. Impossibile annullare in modo sicuro")
    firsts = [st["first_seq"] for st in following
              if st.get("session") == SESSION and st.get("first_seq") is not None]
    names = list(doc.UndoNames)  # [0] = piu' recente
    count, manual = 0, []
    if firsts:
        anchor = min(firsts)
        found = False
        for n in names:
            count += 1
            sq = _seq_of(n)
            if sq is None:
                manual.append(n)
            if sq == anchor:
                found = True
                break
        if not found:
            raise RuntimeError(f"la prima operazione del passo {id} non e' piu' nella cronologia di undo "
                               "(documento riaperto, limite di passi di undo o operazione gia' annullata): "
                               "impossibile annullare in modo sicuro")
    if manual and not force:
        raise PermissionError(f"tra le operazioni da annullare ci sono {len(manual)} modifiche manuali: "
                              + "; ".join(manual) + ". Ripeti con force=true per annullarle comunque")
    undone = []
    for _ in range(count):
        undone.append(doc.UndoNames[0])
        doc.undo()
    doc.recompute()
    plan = _load_plan(doc)  # ricaricato: l'undo non tocca i metadati, ma per sicurezza
    before = [dict(st) for st in plan["steps"][order.index(target["id"]):]]
    reset = []
    for st in plan["steps"][order.index(target["id"]):]:
        if st["status"] != "planned" or st.get("objects"):
            reset.append(st["id"])
        st.update(status="planned", objects=[], session=None, first_seq=None,
                  note="annullato" if st["id"] in reset else st.get("note"))
    plan["last_rollback"] = {
        "session": SESSION,
        "step": target["id"],
        "undone": undone,                       # [0] = la piu' recente
        "undo_top": doc.UndoNames[0] if doc.UndoNames else None,
        "steps_before": before,
    } if undone else None
    if not undone:
        plan.pop("last_rollback", None)
    plan = _save_plan(doc, plan)
    res = _plan_view(doc, plan)
    res.update(undone=undone, reset_steps=reset, volumes_mm3=_volumes(doc),
               restorable=bool(undone))
    _log_action(doc, f"annulla dal passo {target['id']} in poi ({len(undone)} operazioni)", "ok")
    return res


def can_restore(doc=None):
    """(True, info) se i passi annullati per ultimi si possono ripristinare con Ripeti,
    altrimenti (False, motivo)."""
    doc = doc or _doc()
    plan = _load_plan(doc)
    lr = (plan or {}).get("last_rollback")
    if not lr:
        return False, "nessun annullamento da ripristinare"
    if lr.get("session") != SESSION:
        return False, "l'annullamento e' di una sessione precedente di FreeCAD"
    expected = list(reversed(lr["undone"]))    # la prima da rifare e' l'ultima annullata
    redo = list(doc.RedoNames)
    if redo[:len(expected)] != expected:
        return False, ("la cronologia di Ripeti non corrisponde piu' (il modello e' stato modificato "
                       "o le operazioni sono gia' state ripetute)")
    top = doc.UndoNames[0] if doc.UndoNames else None
    if top != lr.get("undo_top"):
        return False, "dopo l'annullamento sono state fatte altre operazioni"
    return True, {"step": lr["step"], "operations": len(expected)}


def restore_rolled_back_steps():
    """Ripristina con Ripeti le operazioni dell'ultimo annullamento e rimette passi,
    stati e oggetti com'erano. Solo subito dopo l'annullamento."""
    doc = _doc()
    ok, info = can_restore(doc)
    if not ok:
        raise RuntimeError(f"ripristino non disponibile: {info}")
    plan = _load_plan(doc)
    lr = plan.pop("last_rollback")
    redone = []
    for _ in range(len(lr["undone"])):
        redone.append(doc.RedoNames[0])
        doc.redo()
    doc.recompute()
    by_id = {st["id"]: st for st in lr["steps_before"]}
    for st in plan["steps"]:
        sid = st["id"]
        if sid in by_id:
            st.clear()
            st.update(by_id[sid])
    plan = _save_plan(doc, plan)
    res = _plan_view(doc, plan)
    res.update(redone=redone, restored_steps=list(by_id), volumes_mm3=_volumes(doc))
    _log_action(doc, f"ripristina i passi annullati ({len(redone)} operazioni)", "ok")
    return res



# ---------------------------------------------------------------- documenti e corpi (0.5.4)

_PLACEMENT_TARGETS = ("Placement.Base.x", "Placement.Base.y", "Placement.Base.z",
                      "Placement.Rotation.Angle")


def _placement_info(pl):
    ax = pl.Rotation.Axis
    return {"x_mm": _r(pl.Base.x), "y_mm": _r(pl.Base.y), "z_mm": _r(pl.Base.z),
            "axis": [_r(ax.x), _r(ax.y), _r(ax.z)], "angle_deg": _r(math.degrees(pl.Rotation.Angle))}


def _documents_brief():
    active = App.ActiveDocument.Name if App.ActiveDocument else None
    out = []
    for name, d in App.listDocuments().items():
        out.append({"name": name, "label": d.Label, "file": d.FileName or None, "active": name == active,
                    "bodies": [o.Name for o in d.Objects if o.TypeId == "PartDesign::Body"],
                    "has_plan": bool(_load_plan(d))})
    return out


def list_documents():
    return {"ok": True, "documents": _documents_brief()}


def set_active_document(name):
    docs = App.listDocuments()
    if name not in docs:
        labels = {d.Label: n for n, d in docs.items()}
        if name in labels:
            name = labels[name]
        else:
            raise KeyError(f"documento '{name}' non aperto: {', '.join(docs) or 'nessuno'}")
    App.setActiveDocument(name)
    try:  # anche la GUI, se c'e'
        import FreeCADGui as Gui
        gdoc = Gui.getDocument(name)
        if gdoc is not None:
            Gui.ActiveDocument = gdoc
    except Exception:
        pass
    return {"ok": True, "active": App.ActiveDocument.Name, "documents": _documents_brief()}


def _placement_locked(o):
    exprs = _expressions(o)
    return [k for k in exprs if k.startswith("Placement")]


def set_body_placement(body, x_mm=0.0, y_mm=0.0, z_mm=0.0, axis="Z", angle_deg=0.0):
    """Posizione assoluta di un Body: traslazione e rotazione attorno a X, Y o Z."""
    axes = {"X": App.Vector(1, 0, 0), "Y": App.Vector(0, 1, 0), "Z": App.Vector(0, 0, 1)}
    if str(axis).upper() not in axes:
        raise ValueError("axis deve essere X, Y o Z")

    def op(doc):
        b = _obj(body)
        if b.TypeId != "PartDesign::Body":
            raise ValueError(f"{body} non e' un Body")
        locked = _placement_locked(b)
        if locked:
            raise PermissionError(f"la posizione di {body} e' guidata da parametri ({', '.join(locked)}): "
                                  "usa set_parameter, oppure scollega con unlink_parameter")
        old = _placement_info(b.Placement)
        b.Placement = App.Placement(App.Vector(float(x_mm), float(y_mm), float(z_mm)),
                                    App.Rotation(axes[str(axis).upper()], float(angle_deg)))
        doc.recompute()
        return {"ok": True, "body": b.Name, "old": old, "new": _placement_info(b.Placement)}
    return _transaction(f"posiziona {body}", op)


# --- facce

def _vec(v):
    return [_r(v.x), _r(v.y), _r(v.z)]


def _face_normal(f):
    u0, u1, v0, v1 = f.ParameterRange
    n = f.normalAt((u0 + u1) / 2, (v0 + v1) / 2)
    n.normalize()
    return n


def _face_info(i, f):
    s = _surface(f)
    info = {"name": f"Face{i + 1}", "area": _r(f.Area)}
    if s is None:
        info["type"] = "other"
    elif isinstance(s, Part.Plane):
        info.update(type="plane", center=_vec(f.CenterOfMass), normal=_vec(_face_normal(f)))
    elif isinstance(s, Part.Cylinder):
        info.update(type="cylinder", radius=_r(s.Radius), axis=_vec(s.Axis), axis_point=_vec(s.Center))
    else:
        info["type"] = _SURFACE_TYPES.get(type(s).__name__, "other")
        if info["type"] == "cone":
            info.update(axis=_vec(s.Axis), apex=_vec(s.Apex),
                        half_angle_deg=_r(math.degrees(s.SemiAngle)))
        elif info["type"] == "sphere":
            info.update(center=_vec(s.Center), radius=_r(s.Radius))
        elif info["type"] == "torus":
            info.update(center=_vec(s.Center), axis=_vec(s.Axis),
                        major_radius=_r(s.MajorRadius), minor_radius=_r(s.MinorRadius))
    bb = f.BoundBox
    info["bbox"] = [_r(bb.XMin), _r(bb.YMin), _r(bb.ZMin), _r(bb.XMax), _r(bb.YMax), _r(bb.ZMax)]
    return info


def _face_matches(info, where, tol):
    axis_idx = {"x": 0, "y": 1, "z": 2}
    t = where.get("type")
    if t and info["type"] != t:
        return False
    nrm = where.get("normal")  # "z", "-z", "+x", ...: solo facce piane, verso esterno
    if nrm:
        if info["type"] != "plane":
            return False
        key = nrm.lower().lstrip("+")
        sign = -1 if key.startswith("-") else 1
        i = axis_idx[key.lstrip("-")]
        if abs(info["normal"][i] - sign) > tol:
            return False
    ax = where.get("axis")  # solo cilindri
    if ax:
        i = axis_idx[ax.lower()]
        if info["type"] != "cylinder" or abs(abs(info["axis"][i]) - 1) > tol:
            return False
    bb = info["bbox"]
    for k, i in axis_idx.items():
        if k in where:
            v = float(where[k])
            if abs(bb[i] - v) > tol or abs(bb[i + 3] - v) > tol:
                return False
        if f"{k}_min" in where and bb[i] < float(where[f"{k}_min"]) - tol:
            return False
        if f"{k}_max" in where and bb[i + 3] > float(where[f"{k}_max"]) + tol:
            return False
    if "radius" in where and (info["type"] != "cylinder" or abs(info["radius"] - float(where["radius"])) > tol):
        return False
    return True


def find_faces(where=None, body=None):
    """Facce del solido del Body (coordinate globali) filtrate per criteri geometrici."""
    b = _default_body(body)
    if b.Shape.isNull() or not b.Shape.Solids:
        raise ValueError(f"{b.Name} non ha ancora un solido")
    where = dict(where or {})
    tol = float(where.pop("tolerance", 1e-3))
    faces = [_face_info(i, f) for i, f in enumerate(b.Shape.Faces)]
    found = [f for f in faces if _face_matches(f, where, tol)]
    return {"ok": True, "body": b.Name, "total_faces": len(faces), "count": len(found), "faces": found}


# --- feature avanzate di Part Design (0.9.0)
#
# Comportamenti verificati su FreeCAD 1.1.3:
# - Thickness: Reversed=True svuota verso l'interno (ingombro invariato); False aggiunge
#   materiale all'esterno. Le facce indicate vengono rimosse (aperture).
# - Draft: con la faccia di fondo (o XY_Plane) come piano neutro e angolo positivo le
#   facce laterali si inclinano verso l'interno salendo; reversed le inclina all'esterno.
# - Loft e Pipe: Profile = primo sketch, Sections = gli altri; Spine (sketch, []) usa tutti
#   gli spigoli del percorso.
# - Helix: un passo minore dell'ingombro del profilo lungo l'asse produce spire che si
#   compenetrano e FreeCAD lo dichiara comunque valido: per questo e' controllato prima.

def _faces_of_tip(body, faces, what):
    tip = body.Tip
    if tip is None or tip.Shape.isNull() or not tip.Shape.Solids:
        raise ValueError(f"{body.Name} non ha ancora un solido")
    n = len(tip.Shape.Faces)
    bad = [x for x in faces if not (str(x).startswith("Face") and str(x)[4:].isdigit()
                                    and 1 <= int(str(x)[4:]) <= n)]
    if not faces or bad:
        raise ValueError(f"facce non valide per {tip.Name} (Face1..Face{n}): {bad or 'nessuna'}. Usa find_faces")
    return tip, [str(x) for x in faces]


def thickness(faces, thickness_mm, inward=True, join="arc", label=None, body=None):
    """Svuotamento (guscio): rimuove le facce indicate (aperture, es. la faccia superiore)
    e lascia pareti di spessore thickness_mm. inward=True: verso l'interno, l'ingombro
    resta lo stesso. join: 'arc' (spigoli esterni raccordati) o 'intersection' (vivi)."""
    joins = {"arc": "Arc", "intersection": "Intersection"}
    if str(join).lower() not in joins:
        raise ValueError("join: 'arc' o 'intersection'")
    if float(thickness_mm) <= 0:
        raise ValueError("thickness_mm deve essere positivo")

    def op(doc):
        b = _default_body(body)
        tip, names = _faces_of_tip(b, faces, "thickness")
        f = b.newObject("PartDesign::Thickness", "Thickness")
        if label:
            f.Label = label
        f.Base = (tip, names)
        f.Value = float(thickness_mm)
        f.Reversed = bool(inward)
        f.Join = joins[str(join).lower()]
        return _finish(doc, f)
    return _transaction(f"svuotamento {thickness_mm} mm", op)


def draft(faces, angle_deg, neutral="XY_Plane", reversed=False, label=None, body=None):
    """Sformo: inclina le facce indicate di angle_deg rispetto al piano neutro, che resta
    invariato. neutral: piano d'origine (XY_Plane, XZ_Plane, YZ_Plane), piano datum o
    FaceN del solido. Con angolo positivo le facce si stringono allontanandosi dal piano
    neutro (verso l'interno); reversed=True le allarga."""
    if not 0 < abs(float(angle_deg)) < 89:
        raise ValueError("angle_deg tra 0 e 89 gradi")

    def op(doc):
        b = _default_body(body)
        tip, names = _faces_of_tip(b, faces, "draft")
        if str(neutral).startswith("Face"):  # prima di newObject, che sposta il Tip
            neutral_ref = (tip, _faces_of_tip(b, [neutral], "draft")[1])
        else:
            neutral_ref = _plane_ref(b, neutral)
        f = b.newObject("PartDesign::Draft", "Draft")
        if label:
            f.Label = label
        f.Base = (tip, names)
        f.Angle = float(angle_deg)
        f.NeutralPlane = neutral_ref
        f.Reversed = bool(reversed)
        return _finish(doc, f)
    return _transaction(f"sformo {angle_deg} gradi", op)


def loft(sections, ruled=False, closed=False, subtractive=False, label=None):
    """Loft tra profili chiusi su piani diversi, nell'ordine dato (almeno 2 sketch dello
    stesso Body, di solito su piani paralleli a quote diverse). ruled=True: superfici
    rigate tra un profilo e il successivo. subtractive=True: asporta materiale."""
    if not isinstance(sections, (list, tuple)) or len(sections) < 2:
        raise ValueError("sections: almeno due sketch, nell'ordine del loft")
    kind = "SubtractiveLoft" if subtractive else "AdditiveLoft"

    def op(doc):
        sks = [_obj(x) for x in sections]
        bodies = {_body_of(x).Name for x in sks}
        if len(bodies) != 1:
            raise ValueError("gli sketch del loft devono essere nello stesso Body")
        body = _body_of(sks[0])
        f = body.newObject(f"PartDesign::{kind}", kind.replace("Subtractive", "Sub").replace("Additive", ""))
        if label:
            f.Label = label
        f.Profile = sks[0]
        f.Sections = [(x, [""]) for x in sks[1:]]
        f.Ruled = bool(ruled)
        f.Closed = bool(closed)
        for x in sks:
            x.Visibility = False
        return _finish(doc, f)
    return _transaction(f"loft {len(sections)} sezioni", op)


_PIPE_MODES = {"standard": "Standard", "frenet": "Frenet", "fixed": "Fixed"}
_PIPE_TRANSITIONS = {"transformed": "Transformed", "right": "Right corner", "round": "Round corner"}


def sweep(profile, path, path_edges=None, mode="standard", transition="transformed",
          subtractive=False, label=None):
    """Sweep (PartDesign Pipe): fa scorrere il profilo chiuso lungo il percorso.
    profile: sketch del profilo, posto all'inizio del percorso e perpendicolare a esso.
    path: sketch (o spigoli di uno sketch con path_edges ["Edge1", ...]) con un percorso
    continuo. mode: 'standard', 'frenet' (consigliato per percorsi elicoidali) o 'fixed'.
    transition: raccordo tra tratti non tangenti: 'transformed', 'right', 'round'."""
    if str(mode).lower() not in _PIPE_MODES:
        raise ValueError("mode: standard, frenet o fixed")
    if str(transition).lower() not in _PIPE_TRANSITIONS:
        raise ValueError("transition: transformed, right o round")
    kind = "SubtractivePipe" if subtractive else "AdditivePipe"

    def op(doc):
        prof, spine = _obj(profile), _obj(path)
        body = _body_of(prof)
        if _body_of(spine).Name != body.Name:
            raise ValueError("profilo e percorso devono essere nello stesso Body")
        f = body.newObject(f"PartDesign::{kind}", "SubPipe" if subtractive else "Pipe")
        if label:
            f.Label = label
        f.Profile = prof
        f.Spine = (spine, [str(e) for e in (path_edges or [])])
        f.Mode = _PIPE_MODES[str(mode).lower()]
        f.Transition = _PIPE_TRANSITIONS[str(transition).lower()]
        prof.Visibility = False
        spine.Visibility = False
        return _finish(doc, f)
    return _transaction(f"sweep {profile} lungo {path}", op)


def _axis_dir(ref):
    """Direzione (nel sistema del Body) di un riferimento d'asse di _axis_ref."""
    obj, sub = ref
    if sub and sub[0] in ("V_Axis", "H_Axis"):
        local = App.Vector(0, 1, 0) if sub[0] == "V_Axis" else App.Vector(1, 0, 0)
        return obj.Placement.Rotation.multVec(local)
    return obj.Placement.Rotation.multVec(App.Vector(1, 0, 0))


def helix(profile, axis="sketch_v", pitch_mm=None, height_mm=None, turns=None,
          left_handed=False, subtractive=False, label=None):
    """Elica: fa ruotare e salire il profilo chiuso attorno all'asse (molle, spirali,
    scanalature elicoidali). axis: sketch_v, sketch_h (assi dello sketch del profilo) o
    X, Y, Z. Indica due tra pitch_mm, height_mm e turns. Il passo deve superare
    l'ingombro del profilo lungo l'asse, altrimenti le spire si compenetrano.
    Per le filettature normalizzate usa hole con thread: qui il profilo e' libero."""
    given = [x is not None for x in (pitch_mm, height_mm, turns)]
    if sum(given) != 2:
        raise ValueError("indica esattamente due tra pitch_mm, height_mm e turns")
    if pitch_mm is not None and height_mm is not None:
        mode, pitch = "pitch-height-angle", float(pitch_mm)
    elif pitch_mm is not None:
        mode, pitch = "pitch-turns-angle", float(pitch_mm)
    else:
        mode, pitch = "height-turns-angle", float(height_mm) / float(turns)
    if pitch <= 0 or (turns is not None and float(turns) <= 0) or (height_mm is not None and float(height_mm) <= 0):
        raise ValueError("passo, altezza e giri devono essere positivi")
    kind = "SubtractiveHelix" if subtractive else "AdditiveHelix"

    def op(doc):
        s = _obj(profile)
        body = _body_of(s)
        ref = _axis_ref(body, s, axis)
        d = _axis_dir(ref)
        pts = [v.Point for v in s.Shape.Vertexes]
        for e in s.Shape.Edges:
            pts += e.discretize(24)
        if not pts:
            raise ValueError(f"{s.Name} non ha geometria")
        proj = [p.dot(d) for p in pts]
        extent = max(proj) - min(proj)
        if pitch <= extent + 1e-6:
            raise ValueError(f"passo {_r(pitch)} mm non maggiore dell'ingombro del profilo lungo l'asse "
                             f"({_r(extent)} mm): le spire si compenetrerebbero. Aumenta il passo o riduci il profilo")
        f = body.newObject(f"PartDesign::{kind}", "SubHelix" if subtractive else "Helix")
        if label:
            f.Label = label
        f.Profile = s
        f.ReferenceAxis = ref
        f.Mode = mode
        if pitch_mm is not None:
            f.Pitch = float(pitch_mm)
        if height_mm is not None:
            f.Height = float(height_mm)
        if turns is not None:
            f.Turns = float(turns)
        f.LeftHanded = bool(left_handed)
        s.Visibility = False
        res = _finish(doc, f)
        res["profile_extent_along_axis_mm"] = _r(extent)
        res["pitch_mm"] = _r(f.Pitch)
        res["turns"] = _r(f.Turns)
        res["height_mm"] = _r(f.Height)
        return res
    return _transaction(f"elica {profile}", op)


# --- testo sul 3D (0.9.1)
#
# ShapeString (workbench Draft) dentro il Body, agganciato a un piano d'origine o a un
# piano datum, usato come profilo di un Pad (rilievo) o di un Pocket (incisione).
# Verificato su FreeCAD 1.1.3: le feature sono valide; le lettere sono B-spline e
# segmenti, non cerchi (le quote automatiche delle tavole non le scambiano per fori).
# Il testo si legge guardando il piano contro la sua normale; il Pad cresce lungo la
# normale, il Pocket asporta nel verso opposto.

_HALIGN = {"left": "Left", "center": "Center", "right": "Right"}
_VALIGN = {"bottom": "Bottom", "middle": "Middle", "top": "Top"}


def default_font():
    return os.path.join(App.getResourceDir(), "Mod", "TechDraw", "Resources", "fonts",
                        "osifont-lgpl3fe.ttf")


def _font_path(font):
    """None -> osifont incluso in FreeCAD; percorso di un file; oppure nome di un font
    installato (es. 'arial'), cercato nelle cartelle dei font del sistema."""
    if not font:
        p = default_font()
        if not os.path.isfile(p):
            raise FileNotFoundError(f"font predefinito non trovato: {p}")
        return p
    if os.path.isfile(font):
        return os.path.abspath(font)
    name = os.path.basename(str(font)).lower()
    dirs = [os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts"),
            os.path.join(os.environ.get("LOCALAPPDATA", ""), "Microsoft", "Windows", "Fonts"),
            os.path.join(App.getResourceDir(), "Mod", "TechDraw", "Resources", "fonts"),
            "/usr/share/fonts", os.path.expanduser("~/.fonts"), "/Library/Fonts"]
    wanted = {name} if os.path.splitext(name)[1] else {name + ".ttf", name + ".otf"}
    for d in dirs:
        if not d or not os.path.isdir(d):
            continue
        for root, _, files in os.walk(d):
            for fn in files:
                if fn.lower() in wanted:
                    return os.path.join(root, fn)
    raise FileNotFoundError(f"font '{font}' non trovato: indica il percorso del file .ttf/.otf")


def _text_plane(body, plane):
    ref = _plane_ref(body, plane)
    obj = ref[0]
    if obj.TypeId not in ("App::Plane", "PartDesign::Plane"):
        raise ValueError(f"{plane}: il testo va su un piano d'origine (XY_Plane, XZ_Plane, YZ_Plane) "
                         "o su un piano datum, non su una faccia")
    return [(obj, "")]


def _text_offset(x, y, offset_mm, angle_deg, mirror):
    rot = App.Rotation(App.Vector(0, 0, 1), float(angle_deg))
    if mirror:
        rot = App.Rotation(App.Vector(0, 1, 0), 180).multiply(rot)
    return App.Placement(App.Vector(float(x), float(y), float(offset_mm)), rot)


def _text_extent(ss):
    """Larghezza e altezza del testo nel suo piano."""
    sh = ss.Shape.copy()
    sh.transformShape(ss.Placement.inverse().toMatrix())
    bb = sh.BoundBox
    return {"width_mm": _r(bb.XLength), "height_mm": _r(bb.YLength)}


def _check_text(doc, body, f, ss, mode, v_before, bb_before):
    """Dopo il ricalcolo: il testo deve aggiungere o togliere materiale; avviso se esce
    dall'ingombro del pezzo nel suo piano."""
    if not f.isValid():
        return None, None
    dv = body.Shape.Volume - v_before
    if (mode == "emboss" and dv <= 1e-6) or (mode == "engrave" and dv >= -1e-6):
        raise ValueError(
            ("il rilievo non aggiunge materiale" if mode == "emboss" else "l'incisione non toglie materiale")
            + ": il testo non poggia sul pezzo nel verso della normale del piano. Controlla offset_mm "
            "(quota della faccia) e, se il piano guarda verso l'interno del pezzo, usa mirror=true")
    tb = ss.Shape.BoundBox
    warn = None
    if bb_before is not None:
        big = bb_before
        tol = 1e-3
        outside = (tb.XMin < big.XMin - tol or tb.XMax > big.XMax + tol or tb.YMin < big.YMin - tol
                   or tb.YMax > big.YMax + tol or tb.ZMin < big.ZMin - tol or tb.ZMax > big.ZMax + tol)
        if outside:
            warn = "il testo esce dall'ingombro del pezzo: riduci size_mm o sposta il testo"
    return dv, warn


def add_text(text, plane="XY_Plane", x=0.0, y=0.0, offset_mm=0.0, size_mm=5.0, depth_mm=1.0,
             mode="emboss", align="center", valign="middle", angle_deg=0.0, mirror=False,
             tracking_mm=0.0, font=None, label=None, body=None):
    """Testo in rilievo (mode='emboss', Pad) o inciso (mode='engrave', Pocket) su un piano
    d'origine o su un piano datum. x, y: punto di riferimento nel piano (allineato con
    align/valign); offset_mm: quota lungo la normale del piano (es. lo spessore della
    piastra per la faccia superiore); size_mm: altezza dei caratteri; depth_mm: altezza
    del rilievo o profondita' dell'incisione; angle_deg: rotazione nel piano; mirror=True
    per leggere il testo dal lato opposto del piano (es. sotto un pezzo)."""
    if not str(text).strip():
        raise ValueError("testo vuoto")
    mode = str(mode).lower()
    if mode not in ("emboss", "engrave"):
        raise ValueError("mode: 'emboss' (rilievo) o 'engrave' (incisione)")
    if str(align).lower() not in _HALIGN or str(valign).lower() not in _VALIGN:
        raise ValueError("align: left, center, right; valign: bottom, middle, top")
    if float(size_mm) <= 0 or float(depth_mm) <= 0:
        raise ValueError("size_mm e depth_mm devono essere positivi")
    font_file = _font_path(font)

    def op(doc):
        import Draft
        b = _default_body(body)
        support = _text_plane(b, plane)
        has_solid = b.Shape is not None and not b.Shape.isNull() and bool(b.Shape.Solids)
        if not has_solid:
            raise ValueError(f"{b.Name} non ha ancora un solido su cui mettere il testo")
        v_before = b.Shape.Volume
        bb_before = b.Shape.BoundBox
        ss = Draft.make_shapestring(str(text), font_file, float(size_mm), float(tracking_mm))
        b.addObject(ss)
        ss.Label = f"Testo_{label}" if label else "Testo"
        ss.Justification = f"{_VALIGN[str(valign).lower()]}-{_HALIGN[str(align).lower()]}"
        ss.JustificationReference = "Shape Height"
        ss.AttachmentSupport = support
        ss.MapMode = "FlatFace"
        ss.AttachmentOffset = _text_offset(x, y, offset_mm, angle_deg, mirror)
        kind = "PartDesign::Pad" if mode == "emboss" else "PartDesign::Pocket"
        f = b.newObject(kind, "Rilievo" if mode == "emboss" else "Incisione")
        if label:
            f.Label = label
        f.Profile = ss
        f.Length = float(depth_mm)
        f.Refine = False
        ss.Visibility = False
        doc.recompute()
        dv, warn = _check_text(doc, b, f, ss, mode, v_before, bb_before)
        res = _finish(doc, f)
        res["text"] = dict(_text_extent(ss), shapestring=ss.Name, string=ss.String,
                           font=os.path.basename(font_file))
        if dv is not None:
            res["volume_change_mm3"] = _r(dv)
        if warn:
            res["warning"] = warn
        return res
    return _transaction(f"testo '{text}' ({'rilievo' if mode == 'emboss' else 'incisione'})", op)


def edit_text(feature, text=None, size_mm=None, depth_mm=None, x=None, y=None, offset_mm=None,
              angle_deg=None, font=None):
    """Modifica un testo creato con add_text: feature = Pad/Pocket del testo o il suo
    ShapeString. Le quote collegate ai parametri si cambiano con set_parameter."""
    def op(doc):
        o = _obj(feature)
        if o.TypeId in ("PartDesign::Pad", "PartDesign::Pocket"):
            f = o
            ss = o.Profile[0] if isinstance(o.Profile, tuple) else o.Profile
        else:
            ss = o
            f = next((x_ for x_ in ss.InList if x_.TypeId in ("PartDesign::Pad", "PartDesign::Pocket")), None)
        if ss is None or "String" not in ss.PropertiesList or f is None:
            raise ValueError(f"{feature} non e' un testo creato con add_text")
        b = _body_of(f)
        locked = set(_expressions(ss)) | {"Length" for k in _expressions(f) if k == "Length"}
        for name, val, prop in (("size_mm", size_mm, "Size"), ("depth_mm", depth_mm, "Length")):
            if val is not None and prop in locked:
                raise PermissionError(f"{name} e' collegato a un parametro: usa set_parameter")
        mode = "emboss" if f.TypeId == "PartDesign::Pad" else "engrave"
        # stato prima del testo: volume del solido su cui poggia
        base = f.BaseFeature
        v_before = base.Shape.Volume if base is not None else 0.0
        bb_before = base.Shape.BoundBox if base is not None else None
        if text is not None:
            if not str(text).strip():
                raise ValueError("testo vuoto")
            ss.String = str(text)
        if size_mm is not None:
            ss.Size = float(size_mm)
        if font is not None:
            ss.FontFile = _font_path(font)
        if depth_mm is not None:
            f.Length = float(depth_mm)
        if any(v is not None for v in (x, y, offset_mm, angle_deg)):
            pl = ss.AttachmentOffset
            mirror = abs(pl.Rotation.multVec(App.Vector(0, 0, 1)).z + 1) < 1e-6
            ang = pl.Rotation.toEuler()[0]
            if mirror:
                ang = -ang
            ss.AttachmentOffset = _text_offset(
                pl.Base.x if x is None else x, pl.Base.y if y is None else y,
                pl.Base.z if offset_mm is None else offset_mm,
                ang if angle_deg is None else angle_deg, mirror)
        doc.recompute()
        dv, warn = _check_text(doc, b, f, ss, mode, v_before, bb_before)
        res = _finish(doc, f)
        res["text"] = dict(_text_extent(ss), shapestring=ss.Name, string=ss.String,
                           font=os.path.basename(ss.FontFile))
        if warn:
            res["warning"] = warn
        return res
    return _transaction(f"modifica testo {feature}", op)


# --- import DXF (0.13.0)

def _dxf_source(path):
    """Percorso di un DXF da leggere: assoluto, oppure relativo alla cartella di lavoro."""
    if not path:
        raise ValueError("percorso mancante")
    p = path if os.path.isabs(path) else os.path.join(_workspace_root(), path)
    p = os.path.realpath(p)
    if os.path.splitext(p)[1].lower() != ".dxf":
        raise ValueError("serve un file .dxf")
    if not os.path.isfile(p):
        raise FileNotFoundError(f"file non trovato: {p}")
    return p


def _dxf_edges(path):
    """Spigoli del DXF letti con l'importatore C++ di FreeCAD in un documento temporaneo."""
    import Import
    tmp = App.newDocument("ClaudeCAD_dxf_tmp", hidden=True)
    try:
        try:
            Import.readDXF(path, tmp.Name)
        except TypeError:
            Import.readDXF(path)
        tmp.recompute()
        edges = []
        for o in tmp.Objects:
            sh = getattr(o, "Shape", None)
            if sh is not None and not sh.isNull():
                edges.extend(e.copy() for e in sh.Edges)
        return edges
    finally:
        App.closeDocument(tmp.Name)


def _edge_to_sketch_geo(e):
    """Geometria di sketch per uno spigolo piano (z = 0)."""
    c = _curve(e)
    if isinstance(c, Part.Line) or isinstance(c, Part.LineSegment):
        return Part.LineSegment(e.Vertexes[0].Point, e.Vertexes[-1].Point)
    if isinstance(c, Part.Circle):
        if e.isClosed():
            return Part.Circle(c.Center, App.Vector(0, 0, 1), c.Radius)
        # angoli dai punti estremi, cosi' l'arco e' antiorario attorno a +Z come vuole lo
        # sketch, qualunque sia l'asse (anche -Z) e l'XAxis del cerchio importato
        p0, p1 = e.valueAt(e.FirstParameter), e.valueAt(e.LastParameter)
        if c.Axis.z < 0:
            p0, p1 = p1, p0
        a0 = math.atan2(p0.y - c.Center.y, p0.x - c.Center.x)
        a1 = math.atan2(p1.y - c.Center.y, p1.x - c.Center.x)
        while a1 <= a0:
            a1 += 2 * math.pi
        return Part.ArcOfCircle(Part.Circle(c.Center, App.Vector(0, 0, 1), c.Radius), a0, a1)
    if isinstance(c, Part.BSplineCurve):
        b = c.copy()
        if not (abs(e.FirstParameter - b.FirstParameter) < 1e-12 and abs(e.LastParameter - b.LastParameter) < 1e-12):
            b.segment(e.FirstParameter, e.LastParameter)
        return b
    return e.toNurbs().Edges[0].Curve


def import_dxf(path, plane="XY_Plane", x=0.0, y=0.0, offset_mm=0.0, depth_mm=1.0, mode="emboss",
               align="center", valign="middle", scale=1.0, width_mm=None, angle_deg=0.0,
               mirror=False, label=None, body=None):
    """Contorni chiusi di un DXF (es. testo convertito in tracciati e logo esportati da
    Inkscape) in uno sketch, poi in rilievo (Pad) o inciso (Pocket) su un piano d'origine
    o datum. Il disegno viene allineato con align/valign al punto x, y; scale lo scala,
    oppure width_mm fissa la larghezza. I tracciati aperti vengono scartati."""
    mode = str(mode).lower()
    if mode not in ("emboss", "engrave"):
        raise ValueError("mode: 'emboss' (rilievo) o 'engrave' (incisione)")
    if str(align).lower() not in _HALIGN or str(valign).lower() not in _VALIGN:
        raise ValueError("align: left, center, right; valign: bottom, middle, top")
    if float(depth_mm) <= 0 or float(scale) <= 0 or (width_mm is not None and float(width_mm) <= 0):
        raise ValueError("depth_mm, scale e width_mm devono essere positivi")
    src = _dxf_source(path)

    def op(doc):
        b = _default_body(body)
        support = _text_plane(b, plane)
        if b.Shape is None or b.Shape.isNull() or not b.Shape.Solids:
            raise ValueError(f"{b.Name} non ha ancora un solido su cui mettere il disegno")
        v_before = b.Shape.Volume
        bb_before = b.Shape.BoundBox
        edges = _dxf_edges(src)
        App.setActiveDocument(doc.Name)
        if not edges:
            raise ValueError("il DXF non contiene geometria importabile")
        closed, open_count = [], 0
        for group in Part.sortEdges(edges):
            w = Part.Wire(group)
            if w.isClosed():
                closed.append(w)
            else:
                open_count += 1
        if not closed:
            raise ValueError(f"nessun contorno chiuso nel DXF ({open_count} tracciati aperti): "
                             "in Inkscape converti il testo e i tratti in tracciati chiusi")
        comp = Part.makeCompound(closed)
        bb = comp.BoundBox
        k = float(width_mm) / bb.XLength if width_mm is not None else float(scale)
        ax = {"left": bb.XMin, "center": (bb.XMin + bb.XMax) / 2, "right": bb.XMax}[str(align).lower()]
        ay = {"bottom": bb.YMin, "middle": (bb.YMin + bb.YMax) / 2, "top": bb.YMax}[str(valign).lower()]
        # traslazione e scala uniforme (similitudine): linee e archi restano tali
        comp = comp.copy()
        comp.translate(App.Vector(-ax, -ay, -bb.ZMin))
        if abs(k - 1.0) > 1e-12:
            comp.scale(k, App.Vector(0, 0, 0))
        sk = b.newObject("Sketcher::SketchObject", "DXF")
        sk.Label = f"DXF_{label}" if label else f"DXF_{os.path.splitext(os.path.basename(src))[0]}"
        sk.AttachmentSupport = support
        sk.MapMode = "FlatFace"
        sk.AttachmentOffset = _text_offset(x, y, offset_mm, angle_deg, mirror)
        geos = [_edge_to_sketch_geo(e) for e in comp.Edges if not e.Degenerated and e.Length > 1e-9]
        sk.addGeometry(geos, False)
        kind = "PartDesign::Pad" if mode == "emboss" else "PartDesign::Pocket"
        f = b.newObject(kind, "RilievoDXF" if mode == "emboss" else "IncisioneDXF")
        if label:
            f.Label = label
        f.Profile = sk
        f.Length = float(depth_mm)
        f.Refine = False
        sk.Visibility = False
        doc.recompute()
        if not f.isValid():
            raise ValueError("il profilo del DXF non genera un solido valido: contorni che si "
                             "intersecano o sovrapposti (controlla il disegno in Inkscape)")
        dv, warn = _check_text(doc, b, f, sk, mode, v_before, bb_before)
        res = _finish(doc, f)
        cb = comp.BoundBox
        res["dxf"] = {"file": src, "sketch": sk.Name, "edges": len(geos), "closed_contours": len(closed),
                      "open_paths_skipped": open_count, "scale": _r(k),
                      "width_mm": _r(cb.XLength), "height_mm": _r(cb.YLength)}
        if dv is not None:
            res["volume_change_mm3"] = _r(dv)
        if warn:
            res["warning"] = warn
        if open_count:
            res["note"] = f"{open_count} tracciati aperti scartati (solo i contorni chiusi diventano solidi)"
        return res
    return _transaction(f"import DXF {os.path.basename(src)} ({'rilievo' if mode == 'emboss' else 'incisione'})", op)


# --- allineamento

def _subshape(body, ref):
    sh = body.Shape
    ref = str(ref)
    try:
        if ref.startswith("Edge"):
            return "edge", sh.Edges[int(ref[4:]) - 1]
        if ref.startswith("Face"):
            return "face", sh.Faces[int(ref[4:]) - 1]
    except (ValueError, IndexError):
        pass
    raise ValueError(f"riferimento '{ref}' non valido per {body.Name}: usa EdgeN o FaceN da find_edges/find_faces")


def _ref_geometry(body, ref):
    """(tipo, punto, direzione). Per cerchi e facce piane la direzione e' la normale
    esterna del corpo (cosi' 'contatto' significa facce una contro l'altra)."""
    kind, sub = _subshape(body, ref)
    if kind == "face":
        s = _surface(sub)
        if isinstance(s, Part.Plane):
            return "plane", App.Vector(sub.CenterOfMass), _face_normal(sub)
        if isinstance(s, Part.Cylinder):
            a = App.Vector(s.Axis)
            a.normalize()
            return "cylinder", App.Vector(s.Center), a
        raise ValueError(f"{ref}: solo facce piane o cilindriche")
    c = _curve(sub)
    if c is None:
        raise ValueError(f"{ref}: spigolo degenere o di tipo non riconosciuto: scegline un altro")
    if isinstance(c, Part.Circle):
        axis = App.Vector(c.Axis)
        axis.normalize()
        direction = axis
        for f in body.Shape.ancestorsOfType(sub, Part.Face):
            if isinstance(_surface(f), Part.Plane):
                n = _face_normal(f)
                if abs(abs(n.dot(axis)) - 1) < 1e-6:
                    direction = n
                    break
        return "circle", App.Vector(c.Center), direction
    if isinstance(c, Part.Line):
        a, b = sub.Vertexes[0].Point, sub.Vertexes[-1].Point
        d = b - a
        d.normalize()
        return "line", App.Vector(a), d
    raise ValueError(f"{ref}: solo spigoli circolari o dritti")


def _min_rotation(src, dst):
    if (src - dst).Length < 1e-9:
        return App.Rotation()
    return App.Rotation(src, dst)


def _interference(a, b):
    common = a.Shape.common(b.Shape)
    vol = common.Volume if not common.isNull() else 0.0
    dist = a.Shape.distToShape(b.Shape)[0]
    return {"common_volume_mm3": round(vol, 3), "min_distance_mm": _r(dist),
            "interfere": vol > 1e-6}


_PAIRS = {("circle", "circle"), ("plane", "plane"), ("circle", "plane"),
          ("cylinder", "cylinder"), ("line", "line")}


def _alignment_transform(mk, mp, md, fk, fp, fd, off, flip):
    """Placement globale g da applicare al corpo mobile (nuovo = g * vecchio).
    mp/md e fp/fd: punto e direzione dei riferimenti mobile e fisso (globali)."""
    if mk in ("cylinder", "line"):
        # assi senza verso: rotazione minima verso +fd o -fd; flip sceglie l'altro
        target = fd if md.dot(fd) >= 0 else fd * -1
        if flip:
            target = target * -1
    else:
        target = fd if flip else fd * -1  # contatto: normali esterne opposte
    rot = _min_rotation(md, target)
    # la rotazione avviene attorno a mp, che quindi resta fermo; poi traslazione t
    if mk == fk == "circle":
        t = (fp + fd * off) - mp  # centri sovrapposti, offset lungo la normale fissa
    elif mk == fk and mk in ("cylinder", "line"):
        v = mp - fp  # proiezione sull'asse fisso: posizione assiale invariata, poi offset
        t = (fp + fd * v.dot(fd) + fd * off) - mp
    else:  # appoggio su un piano: solo lungo la normale (spostamento minimo nel piano)
        t = fd * (off - (mp - fp).dot(fd))
    return App.Placement(t + mp - rot.multVec(mp), rot)


def align_bodies(moving_body, moving_ref, fixed_body, fixed_ref, offset_mm=0.0, flip=False):
    """Sposta moving_body allineando un suo riferimento (EdgeN/FaceN) a uno di fixed_body."""
    def op(doc):
        mb, fb = _obj(moving_body), _obj(fixed_body)
        for b in (mb, fb):
            if b.TypeId != "PartDesign::Body":
                raise ValueError(f"{b.Name} non e' un Body")
        if mb is fb:
            raise ValueError("moving_body e fixed_body devono essere diversi")
        locked = _placement_locked(mb)
        if locked:
            raise PermissionError(f"la posizione di {moving_body} e' guidata da parametri ({', '.join(locked)}): "
                                  "scollegala con unlink_parameter prima di allinearla")
        mk, mp, md = _ref_geometry(mb, moving_ref)
        fk, fp, fd = _ref_geometry(fb, fixed_ref)
        if (mk, fk) not in _PAIRS:
            raise ValueError(f"combinazione non supportata: {mk} -> {fk}. Ammesse: cerchio->cerchio, "
                             "piano->piano, cerchio->piano, cilindro->cilindro, linea->linea")
        g = _alignment_transform(mk, mp, md, fk, fp, fd, float(offset_mm), bool(flip))
        old = _placement_info(mb.Placement)
        mb.Placement = g.multiply(mb.Placement)
        doc.recompute()
        return {"ok": True, "pair": f"{mk}->{fk}", "body": mb.Name, "old": old,
                "new": _placement_info(mb.Placement), "interference": _interference(mb, fb)}
    return _transaction(f"allinea {moving_body} a {fixed_body}", op)


def check_interference(body_a, body_b):
    a, b = _obj(body_a), _obj(body_b)
    for x in (a, b):
        if x.Shape.isNull() or not x.Shape.Solids:
            raise ValueError(f"{x.Name} non ha un solido")
    return dict({"ok": True, "body_a": a.Name, "body_b": b.Name}, **_interference(a, b))


# ---------------------------------------------------------------- messe in tavola

from claudecad_drawing import (  # noqa: E402,F401
    add_dimension, add_section, auto_dimension, create_assembly_drawing, create_drawing, drawing_layout,
    delete_drawing, export_drawing, find_view_edges, move_dimension, page_screenshot,
    set_title_block)


# ---------------------------------------------------------------- nomi e visibilita' (0.6.3)

def rename_object(object, label):
    """Cambia l'etichetta (Label) mostrata nell'albero. Il nome interno (Name) non
    cambia: riferimenti, espressioni e piano continuano a funzionare."""
    label = str(label).strip()
    if not label:
        raise ValueError("etichetta vuota")
    o = _obj(object)

    def op(doc):
        old = o.Label
        o.Label = label
        res = {"ok": True, "name": o.Name, "old_label": old, "label": o.Label}
        if o.Label != label:
            res["note"] = f"FreeCAD ha reso unica l'etichetta: '{o.Label}'"
        others = [x.Name for x in doc.Objects if x is not o and x.Label == o.Label]
        if others:
            res["warning"] = f"etichetta gia' usata anche da: {', '.join(others)}"
        return res
    return _transaction(f"rinomina {object}", op)


def set_visibility(objects, visible):
    """Mostra o nasconde oggetti (piani di riferimento, sketch, corpi). Non e' una
    modifica del modello: non passa dall'undo."""
    if isinstance(objects, str):
        objects = [objects]
    objs = [_obj(n) for n in objects]
    for o in objs:
        o.Visibility = bool(visible)
    return {"ok": True, "visible": bool(visible), "objects": [o.Name for o in objs]}


# ---------------------------------------------------------------- assiemi (0.7.0)
# claudecad_assembly non e' nell'elenco dei moduli ricaricati da claudecad_rpc
# (che cambierebbe solo riavviando FreeCAD): lo ricarica ops quando e' ricaricato.
import sys as _sys  # noqa: E402

if "claudecad_gears" in _sys.modules:
    import importlib as _importlib
    _importlib.reload(_sys.modules["claudecad_gears"])

from claudecad_gears import add_gear, gear_pair  # noqa: E402,F401

if "claudecad_exploded" in _sys.modules:
    import importlib as _importlib
    _importlib.reload(_sys.modules["claudecad_exploded"])

from claudecad_exploded import (  # noqa: E402,F401
    create_exploded_view, edit_exploded_view, get_exploded_view)

if "claudecad_assembly" in _sys.modules:
    import importlib as _importlib
    _importlib.reload(_sys.modules["claudecad_assembly"])

from claudecad_assembly import (  # noqa: E402,F401
    add_joint, add_part, bill_of_materials, couple_joints, create_assembly, delete_joints,
    drive_joint, get_assembly, ground_part, remove_part, set_joint_limits, solve_assembly)
