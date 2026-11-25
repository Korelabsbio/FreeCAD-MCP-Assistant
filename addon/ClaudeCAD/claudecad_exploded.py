"""Viste esplose (0.11.2).

Usa gli oggetti nativi del workbench Assembly di FreeCAD 1.1 (CommandCreateView):
la vista esplosa sta nel gruppo "Exploded Views" dell'assieme, ogni spostamento e'
un oggetto "Move" (tipo Normal o Radial) e la vista si modifica anche a mano con
doppio clic. Il modulo CommandCreateView si importa solo con la GUI.

L'assieme resta sempre montato: la configurazione esplosa si calcola senza spostare
i pezzi (getExplodedShape / _calculateExplodedPlacements di FreeCAD); screenshot la
applica solo per il tempo della foto, in una transazione annullata.
"""
import json
import math

import FreeCAD as App

import claudecad_assembly as ca
import claudecad_ops as o

LABEL_MODES = ("numero", "nome", "numero_nome", "nessuna")
LABELS_PROP = "ClaudeCADLabels"
SPEC_PROP = "ClaudeCADMove"
VOL_TOL = 1e-3      # mm3: compenetrazione minima segnalata
RANGE_TOL = 1e-3    # mm: pezzi alla stessa quota lungo l'asse
AXES = {"X": (1, 0, 0), "Y": (0, 1, 0), "Z": (0, 0, 1),
        "-X": (-1, 0, 0), "-Y": (0, -1, 0), "-Z": (0, 0, -1)}


def _modules():
    if not getattr(App, "GuiUp", False):
        raise RuntimeError("le viste esplose usano il comando Assembly di FreeCAD, disponibile "
                           "solo con l'interfaccia grafica: apri FreeCAD normalmente")
    import CommandCreateView as CV
    import UtilsAssembly as UA
    return CV, UA


def _is_view(x):
    return x is not None and hasattr(getattr(x, "Proxy", None), "getExplodedShape")


def _is_step(x):
    return x is not None and hasattr(getattr(x, "Proxy", None), "applyStep") and \
        hasattr(x, "MovementTransform")


def _view_group(asm):
    return next((x for x in asm.Group if x.TypeId == "Assembly::ViewGroup"), None)


def _views(asm):
    vg = _view_group(asm)
    return [x for x in vg.Group if _is_view(x)] if vg is not None else []


def _view(name=None, assembly=None):
    _modules()
    if name is None:
        asm = ca._assembly(assembly)
        vs = _views(asm)
        if not vs:
            raise ValueError(f"l'assieme {asm.Label} non ha viste esplose: usa create_exploded_view")
        if len(vs) > 1:
            raise ValueError("l'assieme ha piu' viste esplose: indica quale ("
                             + ", ".join(f"{v.Name} '{v.Label}'" for v in vs) + ")")
        return asm, vs[0]
    doc = o._doc()
    v = doc.getObject(name)
    if v is None:
        v = next((x for x in doc.Objects if x.Label == name and _is_view(x)), None)
    if not _is_view(v):
        raise ValueError(f"'{name}' non e' una vista esplosa")
    asm = v.Proxy.getAssembly(v)
    if asm is None:  # la vista sta nel ViewGroup, figlio dell'assieme
        asm = next((a for g in v.InList for a in g.InList
                    if a.isDerivedFrom("Assembly::AssemblyObject")), None)
    if asm is None:
        raise ValueError(f"la vista {v.Label} non appartiene a un assieme")
    return asm, v


def _step_parts(asm, st):
    out = []
    try:
        subs = list(st.References[1])
    except Exception:
        subs = []
    for sub in subs:
        x = asm.Document.getObject(sub.split(".")[0])
        if x is not None:
            out.append(x)
    return out


def _size(asm):
    _, UA = _modules()
    return UA.getComAndSize(asm)


# ------------------------------------------------------------ configurazione esplosa

def _exploded(asm, v):
    """{nome Link: forma nella configurazione esplosa} e segmenti di esplosione."""
    final, lines = v.Proxy._calculateExplodedPlacements(v)
    by_name = {k.Name: plc for k, plc in final.items()}
    shapes = {}
    for p in ca._parts(asm):
        if p.Shape.isNull():
            continue
        s = p.Shape.copy()
        if p.Name in by_name:
            s.Placement = by_name[p.Name]
        shapes[p.Name] = s
    return shapes, lines, set(by_name)


def _common(a, b):
    if not a.BoundBox.intersect(b.BoundBox):
        return 0.0
    try:
        c = a.common(b)
        return 0.0 if c.isNull() else c.Volume
    except Exception:
        return 0.0


def _interferences(asm, shapes, moved):
    """Compenetrazioni nella configurazione esplosa, escluse quelle gia' presenti
    nell'assieme montato tra pezzi che non si sono mossi l'uno rispetto all'altro."""
    parts = {p.Name: p for p in ca._parts(asm) if p.Name in shapes}
    names = sorted(parts)
    out = []
    for i, a in enumerate(names):
        for b in names[i + 1:]:
            if a not in moved and b not in moved:
                continue
            vol = _common(shapes[a], shapes[b])
            if vol <= VOL_TOL:
                continue
            pa, pb = parts[a], parts[b]
            if vol <= _common(pa.Shape, pb.Shape) + VOL_TOL and \
                    shapes[a].Placement.isSame(pa.Shape.Placement, 1e-9) and \
                    shapes[b].Placement.isSame(pb.Shape.Placement, 1e-9):
                continue
            out.append({"part_a": pa.Label, "part_b": pb.Label, "common_volume_mm3": o._r(vol)})
    return out


def _bbox(shapes):
    bb = None
    for s in shapes.values():
        if bb is None:
            bb = App.BoundBox(s.BoundBox)
        else:
            bb.add(s.BoundBox)
    return bb


def _bb_out(bb):
    return None if bb is None else {
        "min": [o._r(bb.XMin), o._r(bb.YMin), o._r(bb.ZMin)],
        "max": [o._r(bb.XMax), o._r(bb.YMax), o._r(bb.ZMax)],
        "size": [o._r(bb.XLength), o._r(bb.YLength), o._r(bb.ZLength)]}


# ------------------------------------------------------------ etichette

def _label_texts(asm, labels):
    """{nome Link: testo}. labels: modo (numero, nome, numero_nome, nessuna) o
    dizionario {pezzo o Body: testo}."""
    items = ca.bill_of_materials(asm.Name)["items"]
    num = {it["body"]: it["item"] for it in items}
    parts = [p for p in ca._parts(asm) if p.LinkedObject is not None]
    if labels is None:
        labels = "numero"
    if isinstance(labels, dict):
        out = {}
        for key, text in labels.items():
            hits = [p for p in parts if key in (p.Name, p.Label)]
            if not hits:
                hits = [p for p in parts if key in (p.LinkedObject.Name, p.LinkedObject.Label)]
            if not hits:
                raise ValueError(f"etichetta per '{key}': non e' un pezzo ne' un Body dell'assieme")
            for p in hits:
                out[p.Name] = str(text)
        return out
    if labels not in LABEL_MODES:
        raise ValueError("labels: usa " + ", ".join(LABEL_MODES) + " o un dizionario {pezzo: testo}")
    if labels == "nessuna":
        return {}
    out = {}
    for p in parts:
        b = p.LinkedObject
        n = num.get(b.Name)
        out[p.Name] = {"numero": str(n), "nome": b.Label,
                       "numero_nome": f"{n} - {b.Label}"}[labels]
    return out


def labels_of(v):
    return dict(getattr(v, LABELS_PROP, {}) or {})


def _set_labels(v, texts):
    if not hasattr(v, LABELS_PROP):
        v.addProperty("App::PropertyMap", LABELS_PROP, "ClaudeCAD",
                      "Etichette dei pezzi nella vista esplosa (nome del Link: testo)")
    setattr(v, LABELS_PROP, texts)


# ------------------------------------------------------------ spostamenti

def _vec(x, what):
    try:
        v = App.Vector(*[float(c) for c in x])
    except Exception:
        raise ValueError(f"{what}: servono tre numeri [x, y, z]")
    return v


def _axis(a):
    if isinstance(a, str):
        if a.upper() not in AXES:
            raise ValueError("axis: usa X, Y, Z, -X, -Y, -Z o un vettore [x, y, z]")
        return App.Vector(*AXES[a.upper()])
    v = _vec(a, "axis")
    if v.Length < 1e-9:
        raise ValueError("axis: vettore nullo")
    return v.normalize()


def _make_step(doc, asm, v, parts, kind, plc, spec):
    CV, _ = _modules()
    st = asm.newObject("App::FeaturePython", "Move")
    CV.ExplodedViewStep(st, 1 if kind == "Radial" else 0)
    CV.ViewProviderExplodedViewStep(st.ViewObject)
    st.MovementTransform = plc
    st.References = [asm, [p.Name + "." for p in parts]]
    st.addProperty("App::PropertyString", SPEC_PROP, "ClaudeCAD", "Spostamento richiesto (JSON)")
    setattr(st, SPEC_PROP, json.dumps(spec))
    st.Visibility = False
    st.Label = "Spostamento " + ", ".join(p.Label for p in parts)
    g = v.Group
    g.append(st)
    v.Group = g
    return st


def _add_move(doc, asm, v, m):
    if not isinstance(m, dict) or not m.get("parts"):
        raise ValueError("ogni spostamento: {'parts': [...], 'translate': [x,y,z]} e/o "
                         "'rotate': {'axis', 'angle_deg', 'center'}, oppure 'radial': fattore")
    names = m["parts"] if isinstance(m["parts"], (list, tuple)) else [m["parts"]]
    parts = [ca._part(asm, n) for n in names]
    if len({p.Name for p in parts}) != len(parts):
        raise ValueError("un pezzo e' ripetuto nello stesso spostamento")
    if "radial" in m:
        if "translate" in m or "rotate" in m:
            raise ValueError("radial non si combina con translate o rotate")
        k = float(m["radial"])
        if k <= 0:
            raise ValueError("radial: fattore positivo (1 = ogni pezzo si allontana dal centro "
                             "dell'assieme della sua distanza dal centro)")
        _, size = _size(asm)
        # FreeCAD: spostamento = (centro pezzo - centro assieme) * 4 * |Base| / diagonale
        plc = App.Placement(App.Vector(k * size / 4.0, 0, 0), App.Rotation())
        return _make_step(doc, asm, v, parts, "Radial", plc, {"parts": [p.Label for p in parts],
                                                              "radial": k})
    t = _vec(m.get("translate", [0, 0, 0]), "translate")
    plc = App.Placement(t, App.Rotation())
    spec = {"parts": [p.Label for p in parts], "translate": [o._r(t.x), o._r(t.y), o._r(t.z)]}
    rot = m.get("rotate")
    if rot:
        axis = _axis(rot.get("axis", "Z"))
        ang = float(rot.get("angle_deg", 0))
        if rot.get("center") is not None:
            c = _vec(rot["center"], "rotate.center")
        else:  # centro dei pezzi dove si trovano dopo gli spostamenti precedenti
            shapes, _, _ = _exploded(asm, v)
            bb = _bbox({p.Name: shapes[p.Name] for p in parts if p.Name in shapes})
            c = bb.Center if bb is not None else App.Vector()
        # prima la rotazione attorno al centro, poi la traslazione
        plc = plc.multiply(App.Placement(App.Vector(), App.Rotation(axis, ang), c))
        spec["rotate"] = {"axis": [o._r(axis.x), o._r(axis.y), o._r(axis.z)], "angle_deg": ang,
                          "center": [o._r(c.x), o._r(c.y), o._r(c.z)]}
    if plc.isIdentity():
        raise ValueError(f"spostamento nullo per {', '.join(spec['parts'])}")
    return _make_step(doc, asm, v, parts, "Normal", plc, spec)


def _range(shape, axis):
    bb = shape.BoundBox
    vals = [axis.dot(App.Vector(x, y, z)) for x in (bb.XMin, bb.XMax)
            for y in (bb.YMin, bb.YMax) for z in (bb.ZMin, bb.ZMax)]
    return min(vals), max(vals)


def _auto_moves(asm, auto):
    """Spostamenti automatici lungo un asse: il pezzo fisso resta fermo, gli altri si
    impilano sopra (o sotto) con il gioco indicato. Le copie dello stesso Body alla
    stessa quota (per esempio tre satelliti) si muovono insieme."""
    if not isinstance(auto, dict):
        raise ValueError("auto: {'axis': 'Z', 'gap_mm': 10, 'fixed': pezzo (facoltativo)}")
    axis = _axis(auto.get("axis", "Z"))
    gap = float(auto.get("gap_mm", 10.0))
    if gap <= 0:
        raise ValueError("gap_mm: gioco positivo tra i pezzi esplosi")
    parts = [p for p in ca._parts(asm) if not p.Shape.isNull()]
    if auto.get("fixed"):
        fixed = [ca._part(asm, auto["fixed"])]
    else:
        g = {x.Name for x in ca._grounded(asm) if x is not None}
        fixed = [p for p in parts if p.Name in g]
        if not fixed:
            fixed = [max(parts, key=lambda p: p.Shape.Volume)]
    fixed_names = {p.Name for p in fixed}
    rng = {p.Name: _range(p.Shape, axis) for p in parts}
    lo = min(rng[n][0] for n in fixed_names)
    hi = max(rng[n][1] for n in fixed_names)
    rc = (lo + hi) / 2.0
    levels = {}
    for p in parts:
        if p.Name in fixed_names:
            continue
        a, b = rng[p.Name]
        key = (p.LinkedObject.Name if p.LinkedObject is not None else p.Name,
               round(a / RANGE_TOL), round(b / RANGE_TOL))
        levels.setdefault(key, []).append(p)
    up, down = [], []
    for ps in levels.values():
        a, b = rng[ps[0].Name]
        (up if (a + b) / 2.0 >= rc else down).append((a, b, ps))
    moves = []
    top = hi
    for a, b, ps in sorted(up, key=lambda t: (t[0], t[1])):
        off = max(0.0, top + gap - a)
        top = b + off
        if off > 1e-9:
            moves.append({"parts": [p.Name for p in ps], "translate": list(axis * off)})
    bottom = lo
    for a, b, ps in sorted(down, key=lambda t: (-t[1], -t[0])):
        off = max(0.0, b - (bottom - gap))
        bottom = a - off
        if off > 1e-9:
            moves.append({"parts": [p.Name for p in ps], "translate": list(axis * -off)})
    return moves, [p.Label for p in fixed]


# ------------------------------------------------------------ resoconto

def _step_info(asm, st, size):
    info = {"step": st.Name, "type": st.MoveType, "parts": [p.Label for p in _step_parts(asm, st)]}
    spec = getattr(st, SPEC_PROP, "")
    if spec:
        try:
            info.update({k: v for k, v in json.loads(spec).items() if k != "parts"})
        except Exception:
            pass
    if st.MoveType == "Radial":
        info["radial"] = o._r(4.0 * st.MovementTransform.Base.Length / size) if size else None
    elif "translate" not in info:  # creato a mano nel pannello di FreeCAD
        b = st.MovementTransform.Base
        r = st.MovementTransform.Rotation
        info["movement"] = {"base": [o._r(b.x), o._r(b.y), o._r(b.z)],
                            "angle_deg": o._r(math.degrees(r.Angle)),
                            "axis": [o._r(c) for c in r.Axis]}
    return info


def _report(asm, v):
    _, size = _size(asm)
    shapes, lines, moved = _exploded(asm, v)
    texts = labels_of(v)
    parts = {p.Name: p for p in ca._parts(asm)}
    inter = _interferences(asm, shapes, moved)
    disp = {}
    for n in sorted(moved):
        if n in parts and n in shapes and not parts[n].Shape.isNull():
            disp[parts[n].Label] = o._r((shapes[n].BoundBox.Center
                                         - parts[n].Shape.BoundBox.Center).Length)
    still = [k for k, d in disp.items() if d < 0.1]
    res = {"ok": True, "view": v.Name, "label": v.Label, "assembly": asm.Name,
           "steps": [_step_info(asm, st, size) for st in v.Group if _is_step(st)],
           "moved_parts": sorted(parts[n].Label for n in moved if n in parts),
           "displacement_mm": disp,
           "labels": {parts[n].Label: t for n, t in texts.items() if n in parts},
           "exploded_bbox": _bb_out(_bbox(shapes)),
           "assembled_bbox": _bb_out(_bbox({p.Name: p.Shape for p in parts.values()
                                            if not p.Shape.isNull()})),
           "explosion_lines": len(lines), "interferences": inter}
    warn = []
    if inter:
        warn.append("nella configurazione esplosa alcuni pezzi si compenetrano: aumenta "
                    "gli spostamenti o il gioco (edit_exploded_view)")
    if still:
        warn.append("restano praticamente fermi (centro spostato meno di 0,1 mm): "
                    + ", ".join(still) + ". Lo spostamento radiale allontana dal centro "
                    "dell'assieme: i pezzi coassiali al centro non si muovono, usa translate")
    if warn:
        res["warning"] = " ".join(warn)
    return res


# ------------------------------------------------------------ comandi

def create_exploded_view(assembly=None, moves=None, auto=None, labels="numero", label=None):
    """Vista esplosa nativa di FreeCAD. moves: [{'parts': [...], 'translate': [x,y,z],
    'rotate': {'axis', 'angle_deg', 'center'}} | {'parts': [...], 'radial': fattore}],
    applicati in ordine. auto: {'axis': 'Z', 'gap_mm': 10, 'fixed': pezzo}: spostamenti
    calcolati, eseguiti prima di moves. labels: numero | nome | numero_nome | nessuna |
    {pezzo o Body: testo}. L'assieme resta montato."""
    CV, UA = _modules()
    asm = ca._assembly(assembly)
    if not [p for p in ca._parts(asm) if not p.Shape.isNull()]:
        raise ValueError(f"l'assieme {asm.Label} non ha pezzi: usa add_part")
    if not moves and not auto:
        raise ValueError("indica gli spostamenti (moves) o la modalita' automatica (auto)")
    auto_moves, fixed = _auto_moves(asm, auto) if auto else ([], [])
    all_moves = auto_moves + list(moves or [])
    if not all_moves:
        raise ValueError("la modalita' automatica non ha trovato pezzi da spostare: i pezzi sono "
                         "gia' distanziati lungo l'asse, indica moves")
    texts = _label_texts(asm, labels)

    def op(doc):
        vg = UA.getViewGroup(asm)
        v = vg.newObject("App::FeaturePython", "Exploded View")
        CV.ExplodedView(v)
        CV.ViewProviderExplodedView(v.ViewObject)
        v.Label = label or "Vista esplosa"
        for m in all_moves:
            _add_move(doc, asm, v, m)
        _set_labels(v, texts)
        return v.Name

    name = o._transaction(f"vista esplosa {label or asm.Label}", op)
    res = _report(asm, asm.Document.getObject(name))
    if auto:
        res["fixed"] = fixed
    res["note"] = ("vista nativa di FreeCAD: si modifica anche a mano con doppio clic. "
                   "Per vederla: screenshot con exploded; per la tavola: create_assembly_drawing "
                   "con exploded")
    return res


def get_exploded_view(view=None, assembly=None):
    asm, v = _view(view, assembly)
    return _report(asm, v)


def list_exploded_views(asm):
    """Per get_assembly: elenco breve, senza calcoli (anche senza GUI)."""
    out = []
    vg = _view_group(asm)
    for x in (vg.Group if vg is not None else []):
        if x.TypeId == "App::FeaturePython":
            out.append({"view": x.Name, "label": x.Label,
                        "steps": len([s for s in getattr(x, "Group", []) or []])})
    return out


def edit_exploded_view(view=None, add_moves=None, remove_steps=None, auto=None, labels=None,
                       assembly=None):
    """Modifica una vista esplosa. remove_steps: nomi degli spostamenti o numeri (da 1).
    auto: sostituisce tutti gli spostamenti con quelli automatici. add_moves: aggiunti in
    coda. labels: come in create_exploded_view."""
    asm, v = _view(view, assembly)
    if not (add_moves or remove_steps or auto or labels is not None):
        raise ValueError("niente da modificare: add_moves, remove_steps, auto o labels")
    steps = [s for s in v.Group if _is_step(s)]
    drop = []
    if auto:
        drop = list(steps)
    elif remove_steps:
        for r in remove_steps if isinstance(remove_steps, (list, tuple)) else [remove_steps]:
            if isinstance(r, int) or (isinstance(r, str) and r.isdigit()):
                i = int(r)
                if not 1 <= i <= len(steps):
                    raise ValueError(f"spostamento {i}: la vista ne ha {len(steps)}")
                drop.append(steps[i - 1])
            else:
                hit = next((s for s in steps if r in (s.Name, s.Label)), None)
                if hit is None:
                    raise ValueError(f"'{r}' non e' uno spostamento di {v.Label}")
                drop.append(hit)
    auto_moves, fixed = ([], [])
    texts = _label_texts(asm, labels) if labels is not None else None
    if isinstance(labels, dict):  # un dizionario aggiorna solo i pezzi indicati
        texts = {**labels_of(v), **texts}

    def op(doc):
        names = {s.Name for s in drop}
        v.Group = [s for s in v.Group if s.Name not in names]
        for n in names:
            doc.removeObject(n)
        if auto:
            am, _ = _auto_moves(asm, auto)
            for m in am:
                _add_move(doc, asm, v, m)
        for m in add_moves or []:
            _add_move(doc, asm, v, m)
        if not [s for s in v.Group if _is_step(s)]:
            raise ValueError("la vista resterebbe senza spostamenti: eliminala con delete_objects")
        if texts is not None:
            _set_labels(v, texts)
        return None

    o._transaction(f"modifica {v.Label}", op)
    res = _report(asm, v)
    if auto:
        res["fixed"] = _auto_moves(asm, auto)[1]
    return res


def drop_part(doc, asm, part):
    """Per remove_part: toglie il pezzo dagli spostamenti e dalle etichette; gli
    spostamenti rimasti vuoti vengono eliminati."""
    removed = []
    vg = _view_group(asm)
    for v in (vg.Group if vg is not None else []):
        if not hasattr(v, "Group"):
            continue
        for st in list(v.Group):
            if not hasattr(st, "References"):
                continue
            try:
                root, subs = st.References[0], list(st.References[1])
            except Exception:
                continue
            keep = [s for s in subs if s.split(".")[0] != part.Name]
            if len(keep) == len(subs):
                continue
            if keep:
                st.References = [root, keep]
            else:
                v.Group = [x for x in v.Group if x.Name != st.Name]
                removed.append(st.Name)
                doc.removeObject(st.Name)
        if hasattr(v, LABELS_PROP):
            t = labels_of(v)
            if part.Name in t:
                t.pop(part.Name)
                setattr(v, LABELS_PROP, t)
    return removed


# ------------------------------------------------------------ esplosione temporanea

def _label_point(shape, center):
    """Punto sulla superficie del pezzo vicino al centro del suo ingombro."""
    import Part
    c = shape.BoundBox.Center
    try:
        d, pts, _ = shape.distToShape(Part.Vertex(c))
        return pts[0][0]
    except Exception:
        return c


def _make_labels(asm, v, shapes, rot):
    """Etichette di annotazione (App::AnnotationLabel: testo sempre rivolto verso lo
    schermo, con linea di richiamo fino al pezzo). Il testo sta di lato al pezzo, dalla
    parte opposta al centro dell'assieme rispetto alla camera (rot)."""
    texts = labels_of(v)
    if not texts:
        return []
    doc = asm.Document
    bb = _bbox(shapes)
    center = bb.Center
    size = max(bb.DiagonalLength, 1.0)
    right = rot.multVec(App.Vector(1, 0, 0))
    up = rot.multVec(App.Vector(0, 1, 0))
    made = []
    for name, text in texts.items():
        s = shapes.get(name)
        if s is None or not text:
            continue
        p = _label_point(s, center)
        side = 1 if (p - center).dot(right) >= 0 else -1
        lab = doc.addObject("App::AnnotationLabel", "Etichetta")
        lab.LabelText = [str(text)]
        lab.BasePosition = p
        lab.TextPosition = p + right * (side * size * 0.22) + up * (size * 0.06)
        vo = lab.ViewObject
        if vo is not None:
            for prop, val in (("FontSize", 13), ("TextColor", (1.0, 1.0, 1.0)),
                              ("BackgroundColor", (0.2, 0.2, 0.25)), ("Frame", True)):
                try:
                    setattr(vo, prop, val)
                except Exception:
                    pass
        made.append(lab.Name)
    return made


CAMERAS = {"isometric": "viewIsometric", "front": "viewFront", "top": "viewTop",
           "right": "viewRight"}


def with_exploded(view, fn, show_labels=True, camera="isometric"):
    """Esegue fn con l'assieme esploso (spostamenti, linee ed etichette) e lo rimonta.
    I simboli dei vincoli, che restano nella posizione montata, sono nascosti.
    Tutto avviene in una transazione annullata: nessuna traccia nell'undo, nel log ne'
    nelle modifiche del documento."""
    import FreeCADGui as Gui
    asm, v = _view(view)
    doc = asm.Document
    gdoc = Gui.getDocument(doc.Name)
    was_modified = gdoc.Modified if gdoc is not None else None
    if not doc.UndoMode:
        doc.UndoMode = 1
    shapes, _, _ = _exploded(asm, v)
    steps = [s for s in v.Group if _is_step(s)]
    jg = next((x for x in asm.Group if x.TypeId == "Assembly::JointGroup"), None)
    doc.openTransaction("ClaudeCAD vista esplosa temporanea")
    try:
        v.Proxy.saveAssemblyAndExplode(v)
        for st in steps:
            st.Visibility = True
        if jg is not None:
            jg.Visibility = False
        if show_labels:
            av = gdoc.ActiveView
            getattr(av, CAMERAS.get(camera, "viewIsometric"))()
            _make_labels(asm, v, shapes, av.getCameraOrientation())
        Gui.Selection.clearSelection()
        Gui.updateGui()
        return fn()
    finally:
        try:
            for st in steps:
                st.Visibility = False
            v.Proxy.restoreAssembly(v)
        finally:
            doc.abortTransaction()
            Gui.Selection.clearSelection()
            if gdoc is not None and was_modified is not None:
                gdoc.Modified = was_modified
            Gui.updateGui()


def exploded_placements(view):
    """Per la tavola: {nome Link: forma esplosa} e testi delle etichette."""
    asm, v = _view(view)
    shapes, _, _ = _exploded(asm, v)
    return asm, v, shapes, labels_of(v)
