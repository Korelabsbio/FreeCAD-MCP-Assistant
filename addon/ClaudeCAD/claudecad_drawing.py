"""Messe in tavola TechDraw (0.6.0).

Viste in un gruppo di proiezioni (DrawProjGroup) con distribuzione manuale:
la scala e le posizioni le calcola questo modulo a partire dagli ingombri del
solido, cosi' il risultato non dipende dal calcolo delle linee nascoste, che con
la GUI di FreeCAD gira in un thread separato.

Coordinate delle viste: 2D, non in scala, origine al centro della vista, y verso
l'alto. Coordinate della pagina: mm, origine in basso a sinistra, y verso l'alto.
"""
import datetime
import json
import math
import os
import re
import time

import FreeCAD as App


class _Ops:
    """Accesso pigro a claudecad_ops (che importa questo modulo alla fine)."""

    def __getattr__(self, name):
        import claudecad_ops
        return getattr(claudecad_ops, name)


o = _Ops()

TEMPLATE_DIR = os.path.join(App.getResourceDir(), "Mod", "TechDraw", "Templates", "ISO")
DEFAULT_TEMPLATE = "A4_Landscape_ISO5457_minimal"
DEFAULT_AUTHOR = "Kore Anodos"
ISO_SCALES = (50, 20, 10, 5, 2, 1, 0.5, 0.2, 0.1, 0.05, 0.02, 0.01, 0.005, 0.002, 0.001)  # ISO 5455
PROJECTIONS = ("First angle", "Third angle")
VIEW_NAMES = ("Front", "Top", "Right", "Left", "Bottom", "Rear")
GAP = 22.0      # mm di pagina tra le viste (spazio per due file di quote)
MARGIN = 8.0    # mm tra le viste e il bordo dell'area utile
DIM_STEP = 7.0  # mm tra file di quote parallele
DIM_FIRST = 8.0
ROUND_EXTRA = 5.0  # le etichette di diametri e raggi sono inclinate: piu' spazio
LABEL_W, LABEL_H = 14.0, 6.0  # ingombro approssimato di un'etichetta di quota
THREAD_WEIGHT = 0.25  # linea sottile dell'arco di 3/4 (ISO 6410)
DIM_TYPES = ("Distance", "DistanceX", "DistanceY", "Radius", "Diameter", "Angle")
SECTION_DIRS = ("right", "left", "up", "down")
META = "ClaudeCAD.drawing."

# cella (colonna, riga) di ogni vista; riga positiva = in alto
CELLS = {
    "First angle": {"Front": (0, 0), "Top": (0, -1), "Bottom": (0, 1), "Right": (-1, 0),
                    "Left": (1, 0), "Rear": (2, 0)},
    "Third angle": {"Front": (0, 0), "Top": (0, 1), "Bottom": (0, -1), "Right": (1, 0),
                    "Left": (-1, 0), "Rear": (2, 0)},
}
ISO_CELLS = ((1, 1), (1, -1), (-1, 1), (-1, -1), (1, 0), (2, 0), (2, 1), (2, -1), (-2, 0))

# nomi dei campi del cartiglio: chiave di comodo -> nomi possibili nei modelli
FIELD_ALIASES = {
    "title": ("title",),
    "author": ("creator", "created_by", "author", "author_name", "drawn_by"),
    "date": ("date_of_issue", "issue_date", "date", "fc-date"),
    "scale": ("scale", "fc-sc"),
    "material": ("part_material", "material"),
    "drawing_number": ("drawing_number", "fc-dn", "number"),
    "revision": ("revision_index", "revision"),
    "approved_by": ("approval_person", "approved_by"),
    "document_type": ("document_type",),
    "tolerances": ("general_tolerances",),
    "sheet": ("sheet_number", "sheet"),
    "language": ("language_code",),
}
# campi con valori d'esempio nei modelli ISO, svuotati alla creazione
EXAMPLE_FIELDS = ("approval_person", "part_material", "drawing_number", "revision_index",
                  "legal_owner_1", "legal_owner_2", "legal_owner_3", "legal_owner_4",
                  "supplementary_title_1", "supplementary_title_2", "responsible_department",
                  "document_status")


# ---------------------------------------------------------------- utilita'

def _gui_up():
    return bool(getattr(App, "GuiUp", False))


def _wait_views(views, timeout=30.0):
    """Con la GUI le linee nascoste si calcolano in un thread (QtConcurrent):
    aspetta che il pool di thread sia fermo e che ogni vista abbia geometria."""
    if not _gui_up():
        return True
    from PySide import QtCore, QtGui
    pool = QtCore.QThreadPool.globalInstance()
    t0 = time.time()
    quiet = 0
    while time.time() - t0 < timeout:
        QtGui.QApplication.processEvents()
        busy = pool.activeThreadCount() > 0
        empty = any(len(v.getVisibleEdges()) == 0 for v in views
                    if v.TypeId != "TechDraw::DrawViewSection" or v.isValid())
        quiet = 0 if (busy or empty) else quiet + 1
        if quiet >= 3 and time.time() - t0 > 0.1:
            return True
        time.sleep(0.03)
    return False


def _refresh_views(views):
    """Con la GUI, un ricalcolo che arriva mentre il thread delle linee nascoste
    lavora ancora viene saltato e la vista resta con la geometria precedente
    (per esempio con la scala vecchia). Dopo l'attesa si forza un ricalcolo."""
    if not _gui_up():
        return True
    _wait_views(views)
    for v in views:
        v.touch()
    o._doc().recompute()
    return _wait_views(views)


def _ensure_fresh(v):
    ready = _wait_views([v])
    if _gui_up() and _stale(v):
        ready = _refresh_views([v])
    return ready


def _stale(v):
    """Geometria non coerente con l'ingombro atteso (tipicamente scala vecchia)."""
    try:
        ext = _extent(v, 0)
        w, _ = _view_size(v)
    except Exception:
        return False
    return w > 1e-6 and ext / w > 1.02


def _page(name):
    p = o._obj(name)
    if p.TypeId != "TechDraw::DrawPage":
        raise ValueError(f"{name} non e' una pagina TechDraw")
    return p


def _view(name):
    v = o._obj(name)
    if not v.isDerivedFrom("TechDraw::DrawViewPart"):
        raise ValueError(f"{name} non e' una vista di un solido")
    return v


def _page_of(v):
    for x in v.InList:
        if x.TypeId == "TechDraw::DrawPage":
            return x
        if x.TypeId == "TechDraw::DrawProjGroup":
            return _page_of(x)
    raise RuntimeError(f"{v.Name} non e' su una pagina")


def _load(doc, page):
    raw = doc.Meta.get(META + page.Name)
    if not raw:
        raise ValueError(f"{page.Name} non e' stata creata con create_drawing")
    spec = json.loads(raw)
    # Meta non segue l'undo: toglie le viste che non esistono piu'
    spec["cells"] = {n: c for n, c in spec["cells"].items() if doc.getObject(n) is not None}
    spec.pop("dims", None)
    return spec


def _save(doc, page, spec):
    meta = dict(doc.Meta)
    meta[META + page.Name] = json.dumps(spec)
    doc.Meta = meta


def _scale_text(s):
    if s >= 1:
        return f"{s:g}:1"
    return f"1:{1 / s:g}"


def _parse_scale(text):
    if text in (None, "", "auto"):
        return None
    if isinstance(text, (int, float)):
        return float(text)
    m = re.match(r"^\s*(\d+(?:\.\d+)?)\s*:\s*(\d+(?:\.\d+)?)\s*$", str(text))
    if not m:
        raise ValueError(f"scala '{text}' non valida: usa 'auto' o la forma '1:2'")
    return float(m.group(1)) / float(m.group(2))


def _template_path(name):
    if os.path.isabs(name) and os.path.exists(name):
        return name
    base = name if name.lower().endswith(".svg") else name + ".svg"
    path = os.path.join(TEMPLATE_DIR, base)
    if not os.path.exists(path):
        avail = sorted(f[:-4] for f in os.listdir(TEMPLATE_DIR) if f.endswith(".svg"))
        raise ValueError(f"modello '{name}' non trovato. Disponibili: {', '.join(avail)}")
    return path


def _template_frames(path):
    """Area di disegno e cartiglio dal file SVG (coordinate SVG: y verso il basso)."""
    txt = open(path, encoding="utf-8").read()
    vb = re.search(r'viewBox="([\d.\s-]+)"', txt)
    w, h = (float(x) for x in vb.group(1).split()[2:4])

    def rect(rid):
        m = re.search(r'<rect[^>]*id="%s"[^>]*>' % rid, txt)
        if not m:
            return None
        tag = m.group(0)
        return [float(re.search(r'\b%s="([\d.]+)"' % k, tag).group(1))
                for k in ("x", "y", "width", "height")]

    frame = rect("drawing_space_frame") or [20.0, 10.0, w - 30.0, h - 20.0]
    title = rect("title_block_frame")
    if title:
        # i modelli ISO hanno etichette e simbolo di proiezione sopra il cartiglio:
        # la zona riservata parte dal testo piu' alto della meta' inferiore del foglio
        low = []
        for tag in re.findall(r'<text\b[^>]*>', txt):
            mx = re.search(r'\bx="([\d.]+)"', tag)
            my = re.search(r'\by="([\d.]+)"', tag)
            if not (mx and my):
                continue
            x, y = float(mx.group(1)), float(my.group(1))
            if title[0] - 1 <= x <= title[0] + title[2] and frame[1] + frame[3] / 2 < y < title[1]:
                low.append(y)
        if low:
            top = min(low) - 6.0
            title = [title[0], top, title[2], title[1] + title[3] - top]
    return w, h, frame, title


def _page_template_path(page):
    """File SVG della squadratura. Template e' il percorso sul PC dove la tavola e'
    stata creata: su un altro PC o dopo una reinstallazione puo' non esistere.
    Si usano allora la copia inclusa nel documento (PageResult) o il modello con lo
    stesso nome nella cartella dei modelli di questa installazione."""
    t = page.Template
    candidates = [getattr(t, "Template", ""), getattr(t, "PageResult", "")]
    base = os.path.basename(str(getattr(t, "Template", "")).replace("\\", "/"))
    if base:
        candidates.append(os.path.join(TEMPLATE_DIR, base))
    for c in candidates:
        if c and os.path.exists(c):
            return c
    raise FileNotFoundError(f"squadratura della pagina {page.Name} non trovata ({base})")


def _usable_area(path):
    """Rettangolo utile in coordinate di pagina (x0, y0, x1, y1): l'area di disegno
    senza la fascia orizzontale occupata dal cartiglio."""
    w, h, (fx, fy, fw, fh), title = _template_frames(path)
    x0, x1 = fx + MARGIN, fx + fw - MARGIN
    y_top = h - fy - MARGIN
    y_bot = h - (fy + fh) + MARGIN
    if title:
        y_bot = max(y_bot, h - title[1] + MARGIN)
    return x0, y_bot, x1, y_top


def _vec(v):
    return App.Vector(float(v[0]), float(v[1]), float(v[2]))


def _size(shape, direction, xdir):
    """Ingombro 2D non in scala di un solido visto lungo direction."""
    d = App.Vector(direction).normalize()
    x = App.Vector(xdir).normalize()
    up = d.cross(x).normalize()
    bb = shape.BoundBox
    xs, ys = [], []
    for cx in (bb.XMin, bb.XMax):
        for cy in (bb.YMin, bb.YMax):
            for cz in (bb.ZMin, bb.ZMax):
                p = App.Vector(cx, cy, cz)
                xs.append(p.dot(x))
                ys.append(p.dot(up))
    return max(xs) - min(xs), max(ys) - min(ys)


def _src_shape(s):
    """Forma di una sorgente; per una vista esplosa la forma esplosa calcolata da FreeCAD."""
    if hasattr(getattr(s, "Proxy", None), "getExplodedShape"):
        try:
            return s.Proxy.getExplodedShape(s)
        except Exception:
            return None
    return s.Shape if hasattr(s, "Shape") else None


def _source_shape(v):
    shapes = [sh for sh in (_src_shape(s) for s in v.Source) if sh is not None and not sh.isNull()]
    if not shapes:
        raise ValueError(f"{v.Name}: sorgente senza solido")
    if len(shapes) == 1:
        return shapes[0]
    import Part
    return Part.makeCompound(shapes)


def _view_size(v):
    return _size(_source_shape(v), v.Direction, v.XDirection)


# ---------------------------------------------------------------- impaginazione

def _grid(doc, page, cells, scale=None):
    """Scala e centri di colonne e righe per un insieme di celle {vista: (c, r)}."""
    path = _page_template_path(page)
    x0, y0, x1, y1 = _usable_area(path)
    sizes = {name: _view_size(doc.getObject(name)) for name in cells}
    cols = sorted({c for c, r in cells.values()})
    rows = sorted({r for c, r in cells.values()}, reverse=True)
    colw = {c: max(sizes[n][0] for n, (cc, r) in cells.items() if cc == c) for c in cols}
    rowh = {r: max(sizes[n][1] for n, (c, rr) in cells.items() if rr == r) for r in rows}
    # spazio tra colonne e righe: almeno GAP, di piu' se le quote gia' presenti
    # sui lati affacciati lo richiedono (gli scostamenti delle quote sono in mm di
    # pagina, quindi non dipendono dalla scala)
    need = {n: _dim_needs(page, doc.getObject(n)) for n in cells}

    def side_need(names, side):
        return max([need[n][side] for n in names] + [0.0])

    colgap = {c: max(GAP, side_need([n for n, (cc, r) in cells.items() if cc == c], "right") +
                     side_need([n for n, (cc, r) in cells.items() if cc == cols[i + 1]], "left") + 4.0)
              for i, c in enumerate(cols[:-1])}
    rowgap = {r: max(GAP, side_need([n for n, (c, rr) in cells.items() if rr == r], "bottom") +
                     side_need([n for n, (c, rr) in cells.items() if rr == rows[i + 1]], "top") + 4.0)
              for i, r in enumerate(rows[:-1])}

    # quote sui lati esterni del blocco: anche loro devono stare nell'area utile
    out_l = side_need([n for n, (c, r) in cells.items() if c == cols[0]], "left")
    out_r = side_need([n for n, (c, r) in cells.items() if c == cols[-1]], "right")
    out_t = side_need([n for n, (c, r) in cells.items() if r == rows[0]], "top")
    out_b = side_need([n for n, (c, r) in cells.items() if r == rows[-1]], "bottom")

    def extent(s):
        return (s * sum(colw.values()) + sum(colgap.values()) + out_l + out_r,
                s * sum(rowh.values()) + sum(rowgap.values()) + out_t + out_b)

    avail_w, avail_h = x1 - x0, y1 - y0
    if scale is None:
        fits = [s for s in ISO_SCALES
                if extent(s)[0] <= avail_w and extent(s)[1] <= avail_h]
        s = fits[0] if fits else ISO_SCALES[-1]
    else:
        s = scale
    tw, th = extent(s)
    fit = tw <= avail_w + 1e-6 and th <= avail_h + 1e-6
    # centri di colonne e righe, blocco centrato nell'area utile
    cx, x = {}, x0 + (avail_w - tw) / 2 + out_l
    for c in cols:
        cx[c] = x + s * colw[c] / 2
        x += s * colw[c] + colgap.get(c, 0.0)
    cy, y = {}, y1 - (avail_h - th) / 2 - out_t
    for r in rows:
        cy[r] = y - s * rowh[r] / 2
        y -= s * rowh[r] + rowgap.get(r, 0.0)
    return s, fit, cx, cy


def _best_cell(doc, page, spec, name, candidates):
    """Tra le celle libere candidate sceglie quella che permette la scala piu'
    grande; a parita' vale l'ordine dei candidati."""
    used = {tuple(c) for c in spec["cells"].values()}
    best = None
    for cell in candidates:
        if tuple(cell) in used:
            continue
        cells = {n: tuple(c) for n, c in spec["cells"].items()}
        cells[name] = tuple(cell)
        s, fit, _, _ = _grid(doc, page, cells, spec.get("scale_fixed"))
        key = (fit, s)
        if best is None or key > best[0]:
            best = (key, tuple(cell))
    return list(best[1])


def _layout(doc, page, spec, scale=None):
    """Sceglie la scala (la piu' grande della serie ISO 5455 che entra) e mette
    ogni vista nella sua cella. Restituisce (scala, entra)."""
    cells = {name: tuple(c) for name, c in spec["cells"].items()}
    views = {name: doc.getObject(name) for name in cells}
    s, fit, cx, cy = _grid(doc, page, cells, scale)
    group = doc.getObject(spec["group"])
    for v in views.values():
        old = v.getScale()
        if old > 0 and abs(old - s) > 1e-9:
            _rescale_dims(page, v, old, s)
    # Ogni assegnazione, anche con lo stesso valore, segna la vista da ricalcolare;
    # il ricalcolo di una vista ricalcola anche tutte le sue quote, e su un pezzo con
    # molte quote costa decine di secondi. Si assegna solo cio' che cambia.
    _set(group, "AutoDistribute", False)
    _set(group, "ScaleType", "Custom")
    _set(group, "Scale", s)
    front = cells[spec["front"]]
    gx, gy = cx[front[0]], cy[front[1]]
    _set(group, "X", gx)
    _set(group, "Y", gy)
    for name, (c, r) in cells.items():
        v = views[name]
        if v in group.Views:
            _set(v, "X", cx[c] - gx)
            _set(v, "Y", cy[r] - gy)
        else:
            _set(v, "ScaleType", "Custom")
            _set(v, "Scale", s)
            _set(v, "X", cx[c])
            _set(v, "Y", cy[r])
    spec["scale"] = s
    return s, fit


def _set(obj, prop, value):
    """Assegna solo se il valore cambia (vedi _layout)."""
    cur = getattr(obj, prop)
    cur = getattr(cur, "Value", cur)
    if isinstance(value, (int, float)) and not isinstance(value, bool) \
            and isinstance(cur, (int, float)) and not isinstance(cur, bool):
        if abs(float(cur) - float(value)) <= 1e-6:
            return False
    elif cur == value:
        return False
    setattr(obj, prop, value)
    return True


def _dim_view(d):
    refs = d.References2D
    return refs[0][0] if refs else None


def _view_dims(page, v):
    out = []
    for x in page.Views:
        if x.isDerivedFrom("TechDraw::DrawViewDimension"):
            dv = _dim_view(x)
            if dv is not None and dv.Name == v.Name:
                out.append(x)
    return out


def _dim_side(v, d, s=None):
    """Lato della vista su cui sta l'etichetta e distanza dal bordo (mm di pagina)."""
    s = v.getScale() if s is None else s
    w, h = _view_size(v)
    x, y = d.X.Value, d.Y.Value
    if y > s * h / 2:
        return "top", y - s * h / 2
    if y < -s * h / 2:
        return "bottom", -y - s * h / 2
    if x > s * w / 2:
        return "right", x - s * w / 2
    if x < -s * w / 2:
        return "left", -x - s * w / 2
    return None, 0.0


def _dim_needs(page, v):
    """Spazio occupato dalle quote su ogni lato della vista (mm di pagina)."""
    need = {"top": 0.0, "bottom": 0.0, "left": 0.0, "right": 0.0}
    for d in _view_dims(page, v):
        side, off = _dim_side(v, d)
        if side:
            need[side] = max(need[side], off + LABEL_H)
    return need


def _free_offset(page, v, side, base, exclude=None):
    """Prima fila libera su un lato: le quote non si sovrappongono anche dopo
    undo o cancellazioni, perche' si guarda dove stanno davvero."""
    used = []
    for d in _view_dims(page, v):
        if exclude is not None and d.Name == exclude.Name:
            continue
        sd, off = _dim_side(v, d)
        if sd == side:
            used.append(off)
    i = 0
    while True:
        off = base + DIM_STEP * i
        if all(abs(off - u) >= DIM_STEP * 0.9 for u in used):
            return off
        i += 1


def _rescale_dims(page, v, s_old, s_new):
    """Cambio di scala: le quote restano alla stessa distanza dal bordo della vista."""
    w, h = _view_size(v)
    k = s_new / s_old
    for d in _view_dims(page, v):
        side, off = _dim_side(v, d, s_old)
        x, y = d.X.Value, d.Y.Value
        if side == "top":
            d.X, d.Y = x * k, s_new * h / 2 + off
        elif side == "bottom":
            d.X, d.Y = x * k, -(s_new * h / 2 + off)
        elif side == "right":
            d.X, d.Y = s_new * w / 2 + off, y * k
        elif side == "left":
            d.X, d.Y = -(s_new * w / 2 + off), y * k
        else:
            d.X, d.Y = x * k, y * k


def _view_center(doc, spec, v):
    group = doc.getObject(spec["group"])
    if v in group.Views:
        return group.X.Value + v.X.Value, group.Y.Value + v.Y.Value
    return v.X.Value, v.Y.Value


def _view_boxes(doc, spec):
    """Rettangolo di ogni vista sulla pagina (x0, y0, x1, y1)."""
    group = doc.getObject(spec["group"])
    out = {}
    for name in spec["cells"]:
        v = doc.getObject(name)
        w, h = _view_size(v)
        s = spec["scale"]
        if v in group.Views:
            x, y = group.X.Value + v.X.Value, group.Y.Value + v.Y.Value
        else:
            x, y = v.X.Value, v.Y.Value
        out[name] = (x - s * w / 2, y - s * h / 2, x + s * w / 2, y + s * h / 2)
    return out


def _kind(v):
    if v.TypeId == "TechDraw::DrawViewSection":
        return "Section"
    if v.TypeId == "TechDraw::DrawProjGroupItem":
        return v.Type
    return "Isometric" if v.Name.startswith("Isometric") else "View"


def _layout_report(doc, page, spec):
    x0, y0, x1, y1 = _usable_area(_page_template_path(page))
    boxes = _view_boxes(doc, spec)
    problems = []
    for n, (a, b, c, d) in boxes.items():
        if a < x0 - 0.5 or b < y0 - 0.5 or c > x1 + 0.5 or d > y1 + 0.5:
            problems.append(f"{doc.getObject(n).Label}: fuori dall'area utile")
    names = list(boxes)
    for i, n in enumerate(names):
        for m in names[i + 1:]:
            p, q = boxes[n], boxes[m]
            if p[0] < q[2] and q[0] < p[2] and p[1] < q[3] and q[1] < p[3]:
                problems.append(f"{doc.getObject(n).Label} e {doc.getObject(m).Label} si sovrappongono")
                continue
            gx = max(q[0] - p[2], p[0] - q[2])
            gy = max(q[1] - p[3], p[1] - q[3])
            if max(gx, gy) < GAP / 2:
                problems.append(f"{doc.getObject(n).Label} e {doc.getObject(m).Label}: "
                                f"distanza {max(gx, gy):.1f} mm, poco spazio per le quote "
                                "(usa drawing_layout con scale='auto')")
    labels = []
    for n in names:
        v = doc.getObject(n)
        vx, vy = _view_center(doc, spec, v)
        for d in _view_dims(page, v):
            side, _ = _dim_side(v, d)
            if d.Type in ("Radius", "Diameter", "Angle"):
                hw = hh = LABEL_W / 2 * 0.7071  # testo inclinato a 45 gradi
            elif side in ("left", "right"):
                hw, hh = LABEL_H / 2, LABEL_W / 2
            else:
                hw, hh = LABEL_W / 2, LABEL_H / 2
            lx, ly = vx + d.X.Value, vy + d.Y.Value
            box = (lx - hw, ly - hh, lx + hw, ly + hh)
            labels.append((d, v, box))
            if box[0] < x0 - 0.5 or box[1] < y0 - 0.5 or box[2] > x1 + 0.5 or box[3] > y1 + 0.5:
                problems.append(f"quota {d.Label} ({v.Label}): etichetta fuori dall'area utile")
            for m in names:
                if m == n:
                    continue
                q = boxes[m]
                if box[0] < q[2] and q[0] < box[2] and box[1] < q[3] and q[1] < box[3]:
                    problems.append(f"quota {d.Label} ({v.Label}): etichetta sulla vista "
                                    f"{doc.getObject(m).Label} (usa move_dimension o "
                                    "drawing_layout con scale='auto')")
    for i, (d1, v1, b1) in enumerate(labels):
        for d2, v2, b2 in labels[i + 1:]:
            if b1[0] < b2[2] and b2[0] < b1[2] and b1[1] < b2[3] and b2[1] < b1[3]:
                problems.append(f"etichette delle quote {d1.Label} e {d2.Label} vicine o "
                                "sovrapposte: controlla con lo screenshot (move_dimension)")
    return {
        "scale": _scale_text(spec["scale"]),
        "usable_area": [o._r(x) for x in (x0, y0, x1, y1)],
        "views": [{"name": n, "label": doc.getObject(n).Label, "kind": _kind(doc.getObject(n)),
                   "cell": spec["cells"][n], "box": [o._r(x) for x in boxes[n]]} for n in names],
        "problems": problems,
    }


# ---------------------------------------------------------------- cartiglio

def _author():
    a = App.ParamGet(o.PARAM_PATH).GetString("Author", "")
    if not a:
        a = App.ParamGet("User parameter:BaseApp/Preferences/Document").GetString("prefAuthor", "")
    return a or DEFAULT_AUTHOR


def _field_key(texts, key):
    if key in texts:
        return key
    for alias in FIELD_ALIASES.get(key, ()):
        if alias in texts:
            return alias
    return None


def _set_fields(template, values):
    texts = dict(template.EditableTexts)
    unknown = []
    for key, val in values.items():
        if val is None:
            continue
        k = _field_key(texts, key)
        if k is None:
            unknown.append(key)
            continue
        texts[k] = str(val)
    if unknown:
        raise ValueError(f"campi non presenti nel modello: {', '.join(unknown)}. "
                         f"Disponibili: {', '.join(sorted(texts))}")
    template.EditableTexts = texts
    return texts


# ---------------------------------------------------------------- strumenti

def create_drawing(body=None, template=DEFAULT_TEMPLATE, views=None, scale="auto",
                   projection="First angle", hidden_lines=True, isometric=False, label=None,
                   _sources=None, _title=None, _iso_sources=None):
    """_sources/_title/_iso_sources: uso interno (tavola d'assieme: i pezzi
    dell'assieme; l'isometrica puo' mostrare la vista esplosa)."""
    import TechDraw  # noqa: F401  (registra i tipi TechDraw)
    template = template or DEFAULT_TEMPLATE
    projection = projection or "First angle"
    views = list(views or ["Front", "Top", "Right"])
    bad = [v for v in views if v not in VIEW_NAMES]
    if bad:
        raise ValueError(f"viste non valide: {bad}. Ammesse: {', '.join(VIEW_NAMES)}")
    if "Front" not in views:
        raise ValueError("la vista Front e' obbligatoria: e' il riferimento del gruppo")
    if projection not in PROJECTIONS:
        raise ValueError(f"projection: usa {' o '.join(PROJECTIONS)}")
    tpath = _template_path(template)
    fixed = _parse_scale(scale)
    if _sources:
        sources, title, src_name = list(_sources), _title, body
    else:
        src = o._default_body(body)
        if src.Shape.isNull() or not src.Shape.Solids:
            raise ValueError(f"{src.Name} non ha un solido")
        sources, title, src_name = [src], src.Label, src.Name

    def op(doc):
        page = doc.addObject("TechDraw::DrawPage", "Page")
        page.Label = label or f"Tavola {title}"
        tpl = doc.addObject("TechDraw::DrawSVGTemplate", "Template")
        tpl.Template = tpath
        page.Template = tpl
        group = doc.addObject("TechDraw::DrawProjGroup", "ProjGroup")
        page.addView(group)
        group.Source = sources
        group.ProjectionType = projection
        group.AutoDistribute = False
        cells = {}
        front = None
        for name in ["Front"] + [v for v in views if v != "Front"]:
            item = group.addProjection(name)
            item.HardHidden = bool(hidden_lines)
            cells[item.Name] = list(CELLS[projection][name])
            if name == "Front":
                front = item.Name
        if isometric:
            iso = doc.addObject("TechDraw::DrawViewPart", "Isometric")
            iso.Source = list(_iso_sources or sources)
            iso.Direction = App.Vector(1, -1, 1)
            iso.XDirection = App.Vector(1, 1, 0)
            iso.HardHidden = False
            iso.ScaleType = "Custom"
            page.addView(iso)
            iso.Label = "Isometrica"
        spec = {"group": group.Name, "front": front, "body": src_name, "cells": cells,
                "projection": projection, "dims": {}, "scale_fixed": fixed}
        if isometric:
            cells[iso.Name] = _best_cell(doc, page, spec, iso.Name, ISO_CELLS)
        s, fit = _layout(doc, page, spec, fixed)  # prima del ricalcolo: scala definitiva
        _save(doc, page, spec)
        doc.recompute()
        texts = dict(tpl.EditableTexts)
        for k in EXAMPLE_FIELDS:
            if k in texts:
                texts[k] = ""
        tpl.EditableTexts = texts
        _set_fields(tpl, {k: v for k, v in {
            "title": title, "author": _author(),
            "date": datetime.date.today().strftime("%d/%m/%Y"), "scale": _scale_text(s),
            "language": "IT", "sheet": "1 / 1"}.items() if _field_key(texts, k)})
        doc.recompute()
        return page, spec, fit

    page, spec, fit = o._transaction("Tavola", op)
    doc = o._doc()
    views_ok = _refresh_views([doc.getObject(n) for n in spec["cells"]])
    if _gui_up():
        _show_page(page)  # apre la pagina nella GUI
    report = _layout_report(doc, page, spec)
    if _template_frames(tpath)[3] is None and not re.search(r"blank|notitleblock", tpath):
        report["warning"] = ("cartiglio non riconosciuto in questo modello: l'impaginazione "
                             "non lo evita; preferisci i modelli ISO5457")
    return {"ok": True, "page": page.Name, "template": page.Template.Name,
            "group": spec["group"], "fits": fit, "geometry_ready": views_ok,
            "fields": dict(page.Template.EditableTexts), **report}


def set_title_block(page, title=None, author=None, date=None, material=None,
                    drawing_number=None, revision=None, approved_by=None,
                    document_type=None, tolerances=None, fields=None):
    p = _page(page)
    values = {"title": title, "author": author, "date": date, "material": material,
              "drawing_number": drawing_number, "revision": revision,
              "approved_by": approved_by, "document_type": document_type,
              "tolerances": tolerances}
    values.update(fields or {})

    def op(doc):
        texts = _set_fields(p.Template, values)
        doc.recompute()
        return texts

    texts = o._transaction("Cartiglio", op)
    return {"ok": True, "page": p.Name, "fields": texts}


def _edge_info(i, e, visible):
    try:
        c = None if e.Degenerated else e.Curve
    except Exception:  # 'undefined curve type'
        c = None
    kind = type(c).__name__ if c is not None else "None"
    info = {"id": f"Edge{i}", "visible": visible, "length": o._r(e.Length)}
    pts = [p.Point for p in e.Vertexes]
    if kind in ("Line", "LineSegment"):
        a, b = pts[0], pts[-1]
        info["kind"] = "line"
        info["p1"], info["p2"] = o._xy(a), o._xy(b)
        dx, dy = abs(b.x - a.x), abs(b.y - a.y)
        tol = max(1e-6, 1e-5 * max(dx, dy))
        info["orientation"] = ("horizontal" if dy < tol else "vertical" if dx < tol
                               else "oblique")
    elif kind == "Circle" and pts:
        closed = len(pts) < 2 or (pts[0] - pts[-1]).Length < 1e-6
        info["kind"] = "circle" if closed else "arc"
        info["center"] = o._xy(c.Center)
        info["radius"] = o._r(c.Radius)
        info["diameter"] = o._r(2 * c.Radius)
        if not closed:
            info["p1"], info["p2"] = o._xy(pts[0]), o._xy(pts[-1])
    else:
        info["kind"] = "other"
        if pts:
            info["p1"], info["p2"] = o._xy(pts[0]), o._xy(pts[-1])
    return info


def _view_edges(v, include_hidden=False):
    nvis = len(v.getVisibleEdges())
    nhid = len(v.getHiddenEdges()) if include_hidden else 0
    out = []
    for i in range(nvis + nhid):
        try:
            e = v.getEdgeByIndex(i)
        except Exception:
            break
        out.append((e, _edge_info(i, e, i < nvis)))
    return out


def find_view_edges(view, kind=None, orientation=None, min_length=None, radius=None,
                    include_hidden=False, include_vertices=False):
    """Spigoli di una vista in coordinate 2D non in scala (origine al centro della
    vista, y in alto): non sono le coordinate del modello."""
    v = _view(view)
    ready = _ensure_fresh(v)
    tmap = _thread_map(v)
    found = []
    for e, info in _view_edges(v, include_hidden):
        t = _thread_of(tmap, info)
        if t:
            info["thread"] = t["thread"]
        if kind and info["kind"] != kind:
            continue
        if orientation and info.get("orientation") != orientation:
            continue
        if min_length is not None and info["length"] < float(min_length) - 1e-6:
            continue
        if radius is not None and abs(info.get("radius", -1) - float(radius)) > 1e-3:
            continue
        found.append(info)
    result = {"ok": True, "view": v.Name, "label": v.Label, "scale": o._r(v.getScale()),
              "geometry_ready": ready, "count": len(found), "edges": found}
    if include_vertices:
        verts, i = [], 0
        while True:
            try:
                p = v.getVertexByIndex(i).Point
            except Exception:
                break
            verts.append({"id": f"Vertex{i}", "p": o._xy(p)})
            i += 1
        result["vertices"] = verts
    return result


def _ref_point(v, ref):
    if ref.startswith("Edge"):
        e = v.getEdgeByIndex(int(ref[4:]))
        if type(e.Curve).__name__ == "Circle":
            return e.Curve.Center, e
        return (e.Vertexes[0].Point + e.Vertexes[-1].Point) * 0.5, e
    if ref.startswith("Vertex"):
        return v.getVertexByIndex(int(ref[6:])).Point, None
    raise ValueError(f"riferimento '{ref}' non valido: usa EdgeN o VertexN")


def _place_dimension(doc, page, spec, v, d, dtype, refs):
    """Quote lineari fuori dalla vista, nella prima fila libera del lato piu'
    vicino; diametri e raggi in una fascia sotto la vista."""
    s = v.getScale()
    w, h = _view_size(v)
    pts = [_ref_point(v, r) for r in refs]
    mid = pts[0][0] if len(pts) == 1 else (pts[0][0] + pts[1][0]) * 0.5
    if dtype in ("Radius", "Diameter", "Angle"):
        # etichetta sotto la vista, linea di richiamo a 45 gradi verso l'esterno:
        # le linee della stessa meta' della vista sono parallele e non si incrociano
        off = _free_offset(page, v, "bottom", DIM_FIRST + ROUND_EXTRA, exclude=d)
        depth = s * h / 2 + off + s * mid.y
        sgn = 1.0 if mid.x >= 0 else -1.0
        d.X = s * mid.x + sgn * depth
        d.Y = -(s * h / 2 + off)
        return
    horizontal = dtype == "DistanceX"
    if dtype == "Distance":
        if len(pts) == 2:
            a, b = pts[0][0], pts[1][0]
        else:
            e = pts[0][1]
            a, b = e.Vertexes[0].Point, e.Vertexes[-1].Point
        horizontal = abs(b.x - a.x) >= abs(b.y - a.y)
    if horizontal:
        side = "top" if mid.y >= 0 else "bottom"
        off = _free_offset(page, v, side, DIM_FIRST, exclude=d)
        y = s * h / 2 + off
        d.X, d.Y = s * mid.x, y if side == "top" else -y
    else:
        side = "right" if mid.x >= 0 else "left"
        off = _free_offset(page, v, side, DIM_FIRST, exclude=d)
        x = s * w / 2 + off
        d.X, d.Y = (x if side == "right" else -x), s * mid.y


def move_dimension(dimension, dx=0.0, dy=0.0):
    """Sposta l'etichetta di una quota di (dx, dy) mm sulla pagina."""
    d = o._obj(dimension)
    if not d.isDerivedFrom("TechDraw::DrawViewDimension"):
        raise ValueError(f"{dimension} non e' una quota")

    def op(doc):
        d.X = d.X.Value + float(dx)
        d.Y = d.Y.Value + float(dy)
        doc.recompute()

    o._transaction("Sposta quota", op)
    return {"ok": True, "dimension": d.Name, "x": o._r(d.X.Value), "y": o._r(d.Y.Value)}


def _new_dimension(doc, page, spec, v, dtype, refs):
    d = doc.addObject("TechDraw::DrawViewDimension", "Dimension")
    d.Type = dtype
    d.MeasureType = "Projected"
    d.References2D = [(v, r) for r in refs]
    page.addView(d)
    _place_dimension(doc, page, spec, v, d, dtype, refs)
    return d


def add_dimension(view, type, refs, label=None):
    if type not in DIM_TYPES:
        raise ValueError(f"tipo di quota '{type}' non valido: usa {', '.join(DIM_TYPES)}")
    if isinstance(refs, str):
        refs = [refs]
    refs = list(refs)
    if not 1 <= len(refs) <= 2:
        raise ValueError("refs: uno o due riferimenti (EdgeN o VertexN)")
    v = _view(view)
    page = _page_of(v)
    _ensure_fresh(v)
    n_edges = len(v.getVisibleEdges()) + len(v.getHiddenEdges())
    for r in refs:
        if r.startswith("Edge") and not (r[4:].isdigit() and int(r[4:]) < n_edges):
            raise ValueError(f"{r} non esiste nella vista {v.Label}: usa find_view_edges")
    if type in ("Radius", "Diameter"):
        if len(refs) != 1 or not refs[0].startswith("Edge") or \
                type_name(v.getEdgeByIndex(int(refs[0][4:]))) != "Circle":
            raise ValueError(f"{type} richiede un solo spigolo circolare")

    circle_refs = [r for r in refs if r.startswith("Edge")
                   and type_name(v.getEdgeByIndex(int(r[4:]))) == "Circle"]
    if type in ("Distance", "DistanceX", "DistanceY") and circle_refs and len(refs) == 1:
        raise ValueError("per una distanza da un cerchio servono due riferimenti; "
                         "per la misura del cerchio usa Diameter")
    thread = einfo = None
    if type == "Diameter":
        einfo = _edge_info(int(refs[0][4:]), v.getEdgeByIndex(int(refs[0][4:])), True)
        thread = _thread_of(_thread_map(v), einfo)

    def op(doc):
        spec = _load(doc, page)
        use = list(refs)
        if type in ("Distance", "DistanceX", "DistanceY"):
            use = [_center_vertex(v, v.getEdgeByIndex(int(r[4:])).Curve.Center) if r in circle_refs
                   else r for r in refs]
        d = _new_dimension(doc, page, spec, v, type, use)
        if label:
            d.Label = label
        if thread:
            d.Arbitrary = True
            d.FormatSpec = thread["thread"]
            _thread_arc(v, einfo, thread["nominal"])
        doc.recompute()
        layout_warning = _check_layout(doc, page)
        doc.recompute()
        return d, layout_warning

    d, layout_warning = o._transaction("Quota", op)
    value = _measure(v, type, refs)
    result = {"ok": True, "dimension": d.Name, "view": v.Name, "type": type,
              "refs": refs, "value": o._r(value)}
    used = [sub for _, subs in d.References2D
            for sub in (subs if isinstance(subs, (list, tuple)) else [subs])]
    if list(used) != list(refs):
        result["refs_used"] = list(used)
        result["note"] = "distanza tra i centri dei cerchi (vertici aggiunti nei centri)"
    if thread:
        result["thread"] = thread["thread"]
        if not thread["through"]:
            result["warning"] = "foro filettato cieco: la profondita' della filettatura non e' quotata"
    if layout_warning:
        result["layout_warning"] = layout_warning
    if type in ("Distance", "DistanceX", "DistanceY") and abs(value) < 1e-6:
        result["warning"] = "valore nullo: i riferimenti non hanno distanza in questa direzione"
    return result


def _measure(v, dtype, refs):
    """Valore della quota calcolato dalla geometria della vista (non in scala).
    Con la GUI getRawValue() puo' restituire per qualche istante un valore
    calcolato sulla geometria precedente: questo calcolo non ne dipende."""
    if dtype in ("Radius", "Diameter"):
        r = v.getEdgeByIndex(int(refs[0][4:])).Curve.Radius
        return r if dtype == "Radius" else 2 * r
    if dtype == "Angle":
        e1, e2 = (v.getEdgeByIndex(int(r[4:])) for r in refs)
        d1 = e1.Vertexes[-1].Point - e1.Vertexes[0].Point
        d2 = e2.Vertexes[-1].Point - e2.Vertexes[0].Point
        return math.degrees(d1.getAngle(d2))
    if len(refs) == 1:
        e = v.getEdgeByIndex(int(refs[0][4:]))
        a, b = e.Vertexes[0].Point, e.Vertexes[-1].Point
    else:
        a, b = (_ref_point(v, r)[0] for r in refs)
    if dtype == "DistanceX":
        return abs(b.x - a.x)
    if dtype == "DistanceY":
        return abs(b.y - a.y)
    return (b - a).Length


def _extent(v, direction):
    xs, ys = [], []
    for i in range(len(v.getVisibleEdges())):
        bb = v.getEdgeByIndex(i).BoundBox
        xs += [bb.XMin, bb.XMax]
        ys += [bb.YMin, bb.YMax]
    return (max(xs) - min(xs)) if direction == 0 else (max(ys) - min(ys))


def type_name(e):
    try:
        return type(e.Curve).__name__
    except Exception:
        return "None"


def _thread_label(h):
    """Designazione ISO: M8 per il passo grosso, M10×1 per il passo fine."""
    m = re.match(r"^M(\d+(?:\.\d+)?)x(\d+(?:\.\d+)?)$", h.ThreadSize)
    if not m:
        return h.ThreadSize, None
    nominal = float(m.group(1))
    if "Fine" in h.ThreadType:
        pitch = f"{float(m.group(2)):g}".replace(".", ",")
        return f"M{m.group(1)}×{pitch}", nominal
    return f"M{m.group(1)}", nominal


def _thread_map(v):
    """Cerchi della vista che sono fori filettati (feature Hole con Threaded):
    lista di (centro 2D, diametro di preforatura, designazione, diametro nominale,
    passante, nome della feature). Copre i fori disegnati negli sketch delle Hole,
    non le loro copie create da pattern o specchiature."""
    out = []
    try:
        origin = v.projectPoint(v.getGeometricCenter())
    except Exception:
        return out
    for src in v.Source:
        group = src.Group if src.TypeId == "PartDesign::Body" else []
        for h in group:
            if h.TypeId != "PartDesign::Hole" or not getattr(h, "Threaded", False):
                continue
            label, nominal = _thread_label(h)
            if nominal is None:
                continue
            sketch, subs = h.Profile if h.Profile else (None, [])
            if sketch is None:
                continue
            pl = sketch.getGlobalPlacement()
            for i, g in enumerate(sketch.Geometry):
                if type(g).__name__ != "Circle":
                    continue
                if subs and subs != [""] and f"Edge{i + 1}" not in subs:
                    continue
                p = v.projectPoint(pl.multVec(g.Center)) - origin
                out.append(((p.x, p.y), h.Diameter.Value, label, nominal,
                            h.DepthType == "ThroughAll", h.Name))
    return out


def _thread_of(tmap, info):
    if info.get("kind") != "circle":
        return None
    cx, cy = info["center"]
    for (x, y), dia, label, nominal, through, name in tmap:
        if abs(x - cx) < 0.05 and abs(y - cy) < 0.05 and abs(dia - info["diameter"]) < 0.05:
            return {"thread": label, "nominal": nominal, "through": through, "hole": name}
    return None


def _thread_arc(v, info, nominal):
    """Arco sottile di 3/4 al diametro nominale (rappresentazione ISO 6410 del
    foro filettato visto in pianta); non lo duplica se esiste gia'."""
    cx, cy = info["center"]
    r = nominal / 2
    for ce in v.CosmeticEdges:
        c = ce.Center
        if abs(c.x - cx) < 0.05 and abs(c.y - cy) < 0.05 and abs(ce.Radius - r) < 0.05:
            return None
    # FreeCAD 1.1 ricava il tipo di linea degli spigoli cosmetici dalla preferenza
    # CenterLineStyle (tratteggiata) al momento della creazione, e lo stile passato
    # da Python non lo cambia: la preferenza viene messa a "continua" per la sola
    # creazione e poi ripristinata.
    grp = App.ParamGet("User parameter:BaseApp/Preferences/Mod/TechDraw/Decorations")
    had = "CenterLineStyle" in grp.GetInts()
    old = grp.GetInt("CenterLineStyle", 2)
    grp.SetInt("CenterLineStyle", 1)
    try:
        return v.makeCosmeticCircleArc(App.Vector(cx, cy, 0), r, 90.0, 360.0, 1, THREAD_WEIGHT)
    finally:
        if had:
            grp.SetInt("CenterLineStyle", old)
        else:
            grp.RemInt("CenterLineStyle")


def _center_vertex(v, center):
    """Vertice cosmetico nel centro di un cerchio (TechDraw misura la distanza tra
    due cerchi da bordo a bordo, non tra i centri). Restituisce 'VertexN'."""
    def find():
        i = 0
        while True:
            try:
                p = v.getVertexByIndex(i).Point
            except Exception:
                return None
            if abs(p.x - center.x) < 1e-4 and abs(p.y - center.y) < 1e-4:
                return f"Vertex{i}"
            i += 1
    ref = find()
    if ref:
        return ref
    v.makeCosmeticVertex(App.Vector(center.x, center.y, 0))
    v.recompute()
    ref = find()
    if ref is None:
        raise RuntimeError("vertice nel centro del cerchio non creato")
    return ref


LAYOUT_ADVICE = ("le quote chiedono piu' spazio o escono dall'area utile: le viste NON sono "
                 "state spostate. drawing_layout(page, 'same') riposiziona le viste a scala "
                 "invariata (su pezzi con molte quote puo' richiedere tempo); in alternativa "
                 "move_dimension, una scala piu' piccola o un foglio A3")


def _check_layout(doc, page):
    """Dopo nuove quote: nessuno spostamento automatico delle viste (spostare una
    vista la ricalcola insieme a tutte le sue quote). Restituisce None se la tavola
    non ha problemi, altrimenti avviso e problemi."""
    spec = _load(doc, page)
    problems = _layout_report(doc, page, spec)["problems"]
    if not problems:
        return None
    return {"advice": LAYOUT_ADVICE, "problems": problems}


def _refresh_page(page):
    doc = o._doc()
    spec = _load(doc, page)
    _refresh_views([doc.getObject(n) for n in spec["cells"]])


def _outermost(v, ids):
    """Tra cerchi uguali, il piu' vicino al bordo inferiore (dove vanno le
    etichette), a parita' il piu' a sinistra."""
    def key(i):
        c = v.getEdgeByIndex(int(i[4:])).Curve.Center
        return (round(c.y, 3), round(c.x, 3))
    return min(ids, key=key)


def _concentric_rings(infos):
    """Cerchi con lo stesso centro: il piu' piccolo e' il foro, gli altri sono anelli
    di smussi, svasature o lamature. Restituisce gli id degli anelli."""
    by_center = {}
    for info in infos:
        cx, cy = info["center"]
        by_center.setdefault((round(cx / 0.05), round(cy / 0.05)), []).append(info)
    rings = set()
    for group in by_center.values():
        if len(group) > 1:
            group.sort(key=lambda i: i["diameter"])
            rings.update(i["id"] for i in group[1:])
    return rings


def auto_dimension(view, arcs=False, include_concentric=False):
    """Ingombri orizzontale e verticale; un diametro per ogni misura di foro
    (con il numero di fori); con arcs=True anche un raggio per ogni misura di arco.
    Dei cerchi concentrici quota solo il piu' piccolo (il foro): gli anelli di
    smussi e svasature sono elencati come non quotati, salvo include_concentric."""
    import TechDraw
    v = _view(view)
    page = _page_of(v)
    _ensure_fresh(v)
    edges = _view_edges(v)
    tmap = _thread_map(v)
    circles, arcs_by_r, threads = {}, {}, {}
    rings = set() if include_concentric else \
        _concentric_rings([i for _, i in edges if i["kind"] == "circle"])
    skipped = []
    for e, info in edges:
        if info["kind"] == "circle" and info["id"] in rings:
            skipped.append({"id": info["id"], "diameter": info["diameter"],
                            "center": info["center"]})
            continue
        if info["kind"] == "circle":
            t = _thread_of(tmap, info)
            if t:
                threads.setdefault(t["thread"], (t, []))[1].append(info)
            else:
                circles.setdefault(info["diameter"], []).append(info["id"])
        elif info["kind"] == "arc":
            arcs_by_r.setdefault(info["radius"], []).append(info["id"])

    warnings = []

    def op(doc):
        spec = _load(doc, page)
        made = []
        for direction, dtype in ((0, "DistanceX"), (1, "DistanceY")):
            d = TechDraw.makeExtentDim(v, [], direction)
            if d is None:
                continue
            if d not in page.Views:
                page.addView(d)
            # ingombro: sempre fuori dalla vista, lato alto / sinistro
            s = v.getScale()
            w, h = _view_size(v)
            side = "top" if direction == 0 else "left"
            d.X, d.Y = 0.0, 0.0
            off = _free_offset(page, v, side, DIM_FIRST, exclude=d)
            if direction == 0:
                d.X, d.Y = 0.0, s * h / 2 + off
            else:
                d.X, d.Y = -(s * w / 2 + off), 0.0
            made.append((d, "extent " + ("X" if direction == 0 else "Y"), None,
                         _extent(v, direction)))
        # un'etichetta per misura; i cerchi piu' a sinistra prendono le file piu'
        # vicine alla vista, cosi' le linee di richiamo (verso destra) non si incrociano
        groups = [("d", dia, None, ids) for dia, ids in circles.items()] + \
                 [("t", name, t, [i["id"] for i in infos]) for name, (t, infos) in threads.items()]
        groups = [(kind, key, t, ids, _outermost(v, ids)) for kind, key, t, ids in groups]
        groups.sort(key=lambda g: v.getEdgeByIndex(int(g[4][4:])).Curve.Center.x)
        for kind, key, t, ids, rep in groups:
            d = _new_dimension(doc, page, spec, v, "Diameter", [rep])
            if kind == "d":
                if len(ids) > 1:
                    d.FormatSpec = f"{len(ids)}× " + d.FormatSpec
                made.append((d, "diameter", len(ids), key))
                continue
            d.Arbitrary = True
            d.FormatSpec = (f"{len(ids)}× " if len(ids) > 1 else "") + key
            for i in threads[key][1]:
                _thread_arc(v, i, t["nominal"])
            made.append((d, "thread " + key, len(ids), t["nominal"]))
            if not t["through"]:
                warnings.append(f"{key}: foro cieco, profondita' della filettatura non quotata")
        if arcs:
            for r, ids in sorted(arcs_by_r.items()):
                d = _new_dimension(doc, page, spec, v, "Radius", [_outermost(v, ids)])
                if len(ids) > 1:
                    d.FormatSpec = f"{len(ids)}× " + d.FormatSpec
                made.append((d, "radius", len(ids), r))
        doc.recompute()
        layout_warning = _check_layout(doc, page)
        doc.recompute()
        return made, layout_warning

    made, layout_warning = o._transaction("Quote automatiche", op)
    result = {"ok": True, "view": v.Name,
              "dimensions": [{"dimension": d.Name, "kind": k, "value": o._r(val),
                              **({"count": n} if n else {})} for d, k, n, val in made]}
    if warnings:
        result["warnings"] = warnings
    if skipped:
        result["concentric_not_dimensioned"] = skipped
    if layout_warning:
        result["layout_warning"] = layout_warning
    return result


def add_section(view, direction="right", origin=None, label="A"):
    """Sezione della vista: il piano di taglio passa per origin (coordinate del
    modello; di default il centro del solido) ed e' perpendicolare all'asse
    orizzontale (right/left) o verticale (up/down) della vista; direction e' il
    verso in cui si guarda."""
    import TechDraw  # noqa: F401
    direction = direction or "right"
    label = label or "A"
    if direction not in SECTION_DIRS:
        raise ValueError(f"direction: usa {', '.join(SECTION_DIRS)}")
    base = _view(view)
    page = _page_of(base)
    doc = o._doc()
    spec = _load(doc, page)
    shape = _source_shape(base)
    org = _vec(origin) if origin is not None else shape.BoundBox.Center
    d = App.Vector(base.Direction).normalize()
    x = App.Vector(base.XDirection).normalize()
    up = d.cross(x).normalize()
    normal, xdir = {"right": (-x, d), "left": (x, -d),
                    "up": (-up, x), "down": (up, x)}[direction]

    def op(doc):
        spec = _load(doc, page)
        bc, br = spec["cells"][base.Name]
        candidates = [(bc + k, br) for k in (1, 2, 3, 4)] + [(bc - k, br) for k in (1, 2, 3)] + \
            [(bc, br - k) for k in (1, 2, 3)] + [(bc, br + k) for k in (1, 2, 3)]
        sec = doc.addObject("TechDraw::DrawViewSection", "Section")
        sec.Source = base.Source
        sec.BaseView = base
        sec.SectionNormal = normal
        sec.Direction = normal
        sec.XDirection = xdir
        sec.SectionOrigin = org
        sec.SectionSymbol = label
        sec.ScaleType = "Custom"
        sec.Scale = base.getScale()
        page.addView(sec)
        sec.Label = f"Sezione {label}-{label}"
        doc.recompute()
        spec["cells"][sec.Name] = _best_cell(doc, page, spec, sec.Name, candidates)
        s, fit = _layout(doc, page, spec, spec.get("scale_fixed"))
        _save(doc, page, spec)
        _update_scale_field(page, s)
        doc.recompute()
        return sec, spec, fit

    sec, spec, fit = o._transaction("Sezione", op)
    ready = _refresh_views([doc.getObject(n) for n in spec["cells"]])
    return {"ok": True, "section": sec.Name, "label": sec.Label, "base": base.Name,
            "origin": [o._r(c) for c in org], "normal": [o._r(c) for c in normal],
            "valid": bool(sec.isValid()), "geometry_ready": ready, "fits": fit,
            **_layout_report(doc, page, spec)}


def _update_scale_field(page, s):
    texts = dict(page.Template.EditableTexts)
    k = _field_key(texts, "scale")
    if k and texts[k] != _scale_text(s):
        texts[k] = _scale_text(s)
        page.Template.EditableTexts = texts


def drawing_layout(page, scale=None):
    """Senza scale: descrive l'impaginazione e i problemi (viste fuori area o
    sovrapposte). Con scale ('auto', '1:2' o 'same' = scala attuale): reimpagina."""
    p = _page(page)
    doc = o._doc()
    spec = _load(doc, p)
    if scale is None:
        return {"ok": True, "page": p.Name, **_layout_report(doc, p, spec)}
    same = str(scale).strip().lower() == "same"
    fixed = spec.get("scale") if same else _parse_scale(scale)
    old_scale = spec.get("scale")

    def op(doc):
        sp = _load(doc, p)
        if not same:
            sp["scale_fixed"] = fixed
        s, fit = _layout(doc, p, sp, fixed)
        _save(doc, p, sp)
        _update_scale_field(p, s)
        doc.recompute()
        return sp, fit

    spec, fit = o._transaction("Impaginazione", op)
    views = [doc.getObject(n) for n in spec["cells"]]
    if old_scale is None or abs(old_scale - spec["scale"]) > 1e-9:
        _refresh_views(views)  # scala cambiata: geometria da ricalcolare
    else:
        _wait_views(views)
    return {"ok": True, "page": p.Name, "fits": fit, **_layout_report(doc, p, spec)}


def export_drawing(page, path, overwrite=False):
    """PDF e SVG richiedono la GUI di FreeCAD; DXF funziona anche senza."""
    import TechDraw
    p = _page(page)
    target = o._target_path(path, (".pdf", ".svg", ".dxf"), bool(overwrite))
    doc = o._doc()
    spec = _load(doc, p)
    ext = os.path.splitext(target)[1].lower()
    if ext == ".dxf":
        TechDraw.writeDXFPage(p, target)
    else:
        if not _gui_up():
            raise RuntimeError("PDF e SVG richiedono la GUI di FreeCAD; senza GUI usa .dxf")
        import TechDrawGui
        _open_page(p)
        _wait_views([doc.getObject(n) for n in spec["cells"]])
        if ext == ".pdf":
            TechDrawGui.exportPageAsPdf(p, target)
        else:
            TechDrawGui.exportPageAsSvg(p, target)
    if not os.path.exists(target) or os.path.getsize(target) == 0:
        raise RuntimeError(f"esportazione fallita: {target} non scritto")
    return {"ok": True, "page": p.Name, "path": target, "bytes": os.path.getsize(target)}


def _show_page(p):
    """Apre la pagina nella GUI. Dalla 26.3 il doppio clic apre la pagina solo se
    nelle preferenze di TechDraw e' attivo il cambio di workbench al clic: si usa
    show() del ViewProvider, che crea la scheda della pagina in ogni versione.
    Senza la scheda l'esportazione PDF di FreeCAD 26.3 termina il programma."""
    vo = getattr(p, "ViewObject", None)
    if vo is None:
        return False
    try:
        vo.show()
    except Exception:
        try:
            vo.doubleClicked()
        except Exception:
            return False
    try:
        import TechDrawGui
        return TechDrawGui.getSceneForPage(p) is not None
    except Exception:
        return True


def _open_page(p):
    from PySide import QtGui
    if not _show_page(p):
        raise RuntimeError(f"non riesco ad aprire la pagina {p.Label} nella GUI di FreeCAD")
    for _ in range(10):
        QtGui.QApplication.processEvents()


def _page_scene(p):
    """Scena Qt della pagina. TechDrawGui.getSceneForPage restituisce la scena con il
    tipo TechDraw; con la build 26.3 provata (PySide6 6.11) l'involucro Python di quel
    tipo non e' disponibile ("Failed to wrap object"): in quel caso la scena si prende
    dalla vista grafica (QGraphicsView, tipo Qt standard) della scheda della pagina."""
    import TechDrawGui
    try:
        sc = TechDrawGui.getSceneForPage(p)
        if sc is not None:
            return sc
    except Exception:
        pass
    import FreeCADGui as Gui
    from PySide import QtWidgets
    mw = Gui.getMainWindow()
    area = mw.findChild(QtWidgets.QMdiArea)
    subs = area.subWindowList() if area is not None else []
    # la scheda della pagina ha per titolo l'etichetta della pagina (eventualmente
    # con il nome del documento); se ce n'e' piu' d'una vale quella attiva
    hits = [w for w in subs if p.Label in w.windowTitle()]
    act = area.activeSubWindow() if area is not None else None
    if act in hits:
        hits = [act] + [w for w in hits if w is not act]
    for w in hits:
        for v in w.findChildren(QtWidgets.QGraphicsView):
            if v.scene() is not None and v.scene().items():
                return v.scene()
    raise RuntimeError(f"scena della pagina {p.Label} non trovata nella GUI")


def page_screenshot(page, width=1400):
    """Immagine PNG della pagina (richiede la GUI)."""
    if not _gui_up():
        raise RuntimeError("lo screenshot della tavola richiede la GUI di FreeCAD")
    import base64
    import tempfile
    import TechDrawGui
    from PySide import QtCore, QtGui
    p = _page(page)
    doc = o._doc()
    spec = _load(doc, p)
    _open_page(p)
    _wait_views([doc.getObject(n) for n in spec["cells"]])
    scene = _page_scene(p)
    w_mm, h_mm = p.Template.Width.Value, p.Template.Height.Value
    width = int(width)
    height = int(round(width * h_mm / w_mm))
    img = QtGui.QImage(width, height, QtGui.QImage.Format_RGB32)
    img.fill(QtGui.QColor("white"))
    painter = QtGui.QPainter(img)
    painter.setRenderHint(QtGui.QPainter.Antialiasing)
    k = 10.0  # unita' della scena per mm (Rez::guiX)
    scene.render(painter, QtCore.QRectF(0, 0, width, height),
                 QtCore.QRectF(0, -h_mm * k, w_mm * k, h_mm * k))
    painter.end()
    fd, tmp = tempfile.mkstemp(suffix=".png", prefix="claudecad_page_")
    os.close(fd)
    try:
        img.save(tmp)
        with open(tmp, "rb") as fh:
            data = base64.b64encode(fh.read()).decode("ascii")
    finally:
        os.remove(tmp)
    return {"ok": True, "png_base64": data}


# ---------------------------------------------------------------- tavola d'assieme (0.10.0)
#
# Verificato su FreeCAD 1.1.3: una vista TechDraw accetta come sorgente i pezzi
# (App::Link) di un assieme; i pallini (DrawViewBalloon) hanno origine e posizione in
# mm del modello rispetto al centro della vista, y verso l'alto; la tabella
# (DrawViewSpreadsheet) e' disegnata in unita' di 25,4/96 mm (larghezza colonne,
# altezza righe e TextSize del foglio) ed e' posizionata per il suo centro.

SHEET_UNIT = 25.4 / 96.0   # mm per unita' del foglio nella vista TechDraw
BOM_ROW = 6.5              # mm
BOM_ROW_MIN = 4.5
BOM_HEAD = ("Pos.", "Descrizione", "Q.tà", "Materiale")
BALLOON_OUT = 13.0         # mm di pagina tra il bordo della vista e il pallino
BALLOON_SEP = 13.0         # mm di pagina minimi tra due pallini


def _visible_point(v, part, others):
    """Punto del pezzo visibile nella vista (non coperto da altri pezzi ne' dal pezzo
    stesso): preferisce l'interno delle facce rivolte verso l'osservatore."""
    import Part
    d = App.Vector(v.Direction).normalize()
    shape = part.Shape
    size = max(shape.BoundBox.DiagonalLength, 1.0)
    reach = size + sum(x.Shape.BoundBox.DiagonalLength for x in others) + 10.0
    cands = []
    for f in shape.Faces:
        try:
            u0, u1, v0, v1 = f.ParameterRange
            pts = [f.valueAt(u0 + (u1 - u0) * a, v0 + (v1 - v0) * b)
                   for a in (0.5, 0.25, 0.75, 0.1, 0.9) for b in (0.5, 0.25, 0.75, 0.1, 0.9)]
            for p in pts:
                if not f.isInside(p, 1e-6, True):
                    continue
                uu, vv = f.Surface.parameter(p)
                n = f.normalAt(uu, vv)
                if n.dot(d) > 0.25:
                    cands.append((f.Area * n.dot(d), p))
                    break
        except Exception:
            continue
    cands.sort(key=lambda t: -t[0])
    points = [p for _, p in cands]
    for e in shape.Edges:
        try:
            points.append(e.valueAt((e.FirstParameter + e.LastParameter) / 2.0))
        except Exception:
            pass
    solids = [shape] + [x.Shape for x in others if not x.Shape.isNull()]
    for p in points:
        ray = Part.makeLine(p + d * 0.02, p + d * reach)
        try:
            if all(sh.distToShape(ray)[0] > 1e-4 for sh in solids):
                return p
        except Exception:
            continue
    return points[0] if points else shape.CenterOfMass


def _bom_place(page, n_rows):
    """Posizione e misure della distinta: nella fascia a sinistra del cartiglio se c'e'
    posto, altrimenti nell'angolo in basso a sinistra dell'area di disegno."""
    w, h, (fx, fy, fw, fh), title = _template_frames(_page_template_path(page))
    bottom = h - (fy + fh)
    warn = None
    if title and title[0] - fx >= 80.0:
        avail_w = min(title[0] - fx, 125.0)
        avail_h = (fy + fh) - title[1]
        row = min(BOM_ROW, max(BOM_ROW_MIN, avail_h / n_rows))
        if row * n_rows > avail_h + 1e-6:
            warn = (f"la distinta ha {n_rows - 1} voci e sale sopra la fascia del cartiglio: "
                    "controlla con lo screenshot o usa un formato piu' grande")
    else:
        avail_w, row = min(fw, 125.0), BOM_ROW
        warn = ("su questo formato non c'e' posto accanto al cartiglio: la distinta e' nell'angolo "
                "in basso a sinistra dell'area di disegno, controlla con lo screenshot")
    return fx, bottom, avail_w, row, warn


BALLOON_TEXTS = ("numero", "nome", "numero_nome", "etichette")


class _Placed:
    """Pezzo con la forma nella configurazione esplosa (per _visible_point)."""
    def __init__(self, link, shape):
        self.Name, self.Label, self.LinkedObject, self.Shape = \
            link.Name, link.Label, link.LinkedObject, shape


def _zone_markers(path):
    """Riferimenti della griglia del foglio ISO 5457: colonne (numeri, x) e righe
    (lettere, y SVG) dai testi upper_marker_N e left_marker_N del modello."""
    txt = open(path, encoding="utf-8").read()
    cols, rows = [], []
    for m in re.finditer(r'<text\b([^>]*)>\s*([A-Z0-9]{1,2})\s*</text>', txt):
        attrs, val = m.group(1), m.group(2)
        mid = re.search(r'\bid="(upper|left)_marker_\d+"', attrs)
        mx = re.search(r'\bx="([\d.]+)"', attrs)
        my = re.search(r'\by="([\d.]+)"', attrs)
        if not (mid and mx and my):
            continue
        (cols if mid.group(1) == "upper" else rows).append(
            (float(mx.group(1)) if mid.group(1) == "upper" else float(my.group(1)), val))
    return sorted(cols), sorted(rows)


def _zone(page, x, y):
    """Zona del foglio (per esempio 'B3') del punto di pagina x, y (mm, y verso l'alto).
    None se il modello non ha la griglia."""
    path = _page_template_path(page)
    cols, rows = _zone_markers(path)
    if not cols or not rows:
        return None
    w, h, _, _ = _template_frames(path)
    ys = h - y
    col = min(cols, key=lambda c: abs(c[0] - x))[1]
    row = min(rows, key=lambda r: abs(r[0] - ys))[1]
    return f"{row}{col}"


def create_assembly_drawing(assembly=None, template="A3_Landscape_ISO5457_minimal", views=None,
                            scale="auto", projection="First angle", isometric=True,
                            balloons=True, bom=True, materials=None, label=None,
                            exploded=None, balloon_text="numero", zones=False):
    """Tavola d'assieme: viste dell'assieme (default Front e Top piu' isometrica), pallini
    con i numeri di posizione e distinta base sulla pagina (posizione, descrizione,
    quantita', materiale). materials: {nome o etichetta del Body: materiale}.
    exploded: vista esplosa per l'isometrica (nome, o "" per l'unica dell'assieme).
    balloon_text: numero | nome | numero_nome | etichette (quelle della vista esplosa).
    zones: colonna Zona nella distinta con il riferimento del foglio (per esempio B3)."""
    import claudecad_assembly as ca
    asm = ca._assembly(assembly)
    parts = [p for p in ca._parts(asm) if not p.Shape.isNull()]
    if not parts:
        raise ValueError(f"l'assieme {asm.Label} non ha pezzi: usa add_part")
    if balloon_text not in BALLOON_TEXTS:
        raise ValueError("balloon_text: usa " + ", ".join(BALLOON_TEXTS))
    ex_view, ex_shapes, ex_labels = None, {}, {}
    if exploded is not None:
        import claudecad_exploded as ce
        ex_asm, ex_view, ex_shapes, ex_labels = ce.exploded_placements(exploded or None)
        if ex_asm.Name != asm.Name:
            if assembly is None:
                asm = ex_asm
                parts = [p for p in ca._parts(asm) if not p.Shape.isNull()]
            else:
                raise ValueError(f"la vista {ex_view.Label} e' di un altro assieme ({ex_asm.Label})")
        if not isometric:
            raise ValueError("la vista esplosa va nell'isometrica: usa isometric=true")
    if zones and not balloons:
        raise ValueError("zones richiede balloons: la zona e' quella del punto indicato dal pallino")
    if balloon_text == "etichette" and exploded is None:
        raise ValueError("balloon_text='etichette' richiede exploded (le etichette sono della vista esplosa)")
    views = list(views or ["Front", "Top"])
    res = create_drawing(asm.Name, template, views, scale, projection, False, isometric,
                         label or f"Tavola {asm.Label}", _sources=parts, _title=asm.Label,
                         _iso_sources=[ex_view] if ex_view is not None else None)
    doc = o._doc()
    page = doc.getObject(res["page"])
    items = ca.bill_of_materials(asm.Name)["items"]
    materials = dict(materials or {})
    zone_of = {}

    def text_of(it, part):
        if balloon_text == "nome":
            return it["label"]
        if balloon_text == "numero_nome":
            return f"{it['item']} - {it['label']}"
        if balloon_text == "etichette":
            return ex_labels.get(part.Name) or str(it["item"])
        return str(it["item"])

    def material_of(it):
        return str(materials.get(it["label"], materials.get(it["body"], "")))

    def op(doc_):
        spec = _load(doc_, page)
        spec["assembly"] = asm.Name
        out = {"balloons": [], "bom": None}
        _set_fields(page.Template, {"document_type": "Assembly Drawing"}
                    if _field_key(dict(page.Template.EditableTexts), "document_type") else {})
        if balloons:
            target = next((doc_.getObject(n) for n in spec["cells"]
                           if _kind(doc_.getObject(n)) == "Isometric"), doc_.getObject(spec["front"]))
            s = spec["scale"]
            w, h = _view_size(target)
            center = target.projectPoint(target.getGeometricCenter())
            placed = []
            first_of = {}
            for p in parts:
                if p.LinkedObject is not None:
                    first_of.setdefault(p.LinkedObject.Name, p)
            placed_parts = [_Placed(x, ex_shapes[x.Name]) if x.Name in ex_shapes else x
                            for x in parts] if ex_view is not None else parts
            by_name = {x.Name: x for x in placed_parts}
            for it in items:
                part = first_of.get(it["body"])
                if part is None:
                    continue
                pp = by_name[part.Name]
                pt = _visible_point(target, pp, [x for x in placed_parts if x.Name != part.Name])
                q = target.projectPoint(pt) - center
                ang = math.atan2(q.y, q.x) if (abs(q.x) + abs(q.y)) > 1e-6 else math.pi / 2
                for _ in range(24):  # pallino fuori dal riquadro della vista, lontano dagli altri
                    ca_, sa_ = math.cos(ang), math.sin(ang)
                    t = min((w / 2 + BALLOON_OUT / s) / abs(ca_) if abs(ca_) > 1e-6 else 1e9,
                            (h / 2 + BALLOON_OUT / s) / abs(sa_) if abs(sa_) > 1e-6 else 1e9)
                    bx, by = t * ca_, t * sa_
                    if all(math.hypot(bx - px, by - py) * s >= BALLOON_SEP for px, py in placed):
                        break
                    ang += math.radians(15)
                placed.append((bx, by))
                b = doc_.addObject("TechDraw::DrawViewBalloon", "Balloon")
                b.SourceView = target
                page.addView(b)
                txt = text_of(it, part)
                b.Text = txt
                if not txt.isdigit():
                    b.BubbleShape = "Rectangle"
                b.Label = f"Pos {it['item']}"
                b.OriginX, b.OriginY = q.x, q.y
                b.X, b.Y = bx, by
                zone = _zone(page, float(getattr(target.X, 'Value', target.X)) + q.x * s,
                             float(getattr(target.Y, 'Value', target.Y)) + q.y * s)
                zone_of[it["item"]] = zone
                out["balloons"].append({"balloon": b.Name, "item": it["item"], "part": part.Label,
                                        "view": target.Name, "text": txt, "zone": zone})
            spec["balloons"] = [x["balloon"] for x in out["balloons"]]
        if bom:
            n_rows = len(items) + 1
            x0, y0, width, row, warn = _bom_place(page, n_rows)
            sh = doc_.addObject("Spreadsheet::Sheet", "Distinta")
            sh.Label = f"Distinta {asm.Label}"
            head = BOM_HEAD + (("Zona",) if zones else ())
            rows = [head] + [(str(it["item"]), it["label"], str(it["quantity"]), material_of(it))
                             + ((zone_of.get(it["item"]) or "",) if zones else ())
                             for it in items]
            cols = "ABCDE"[:len(head)]
            for i, r in enumerate(rows, 1):
                for c, val in zip(cols, r):
                    sh.set(f"{c}{i}", "'" + val if val else "")
                sh.setRowHeight(str(i), int(round(row / SHEET_UNIT)))
            fixed = 11.0
            nfix = 3 if zones else 2
            rest = width - nfix * fixed
            widths = (fixed, rest * 0.6, fixed, rest * 0.4) + ((fixed,) if zones else ())
            for c, mm in zip(cols, widths):
                sh.setColumnWidth(c, int(round(mm / SHEET_UNIT)))
            sh.setStyle(f"A1:{cols[-1]}1", "bold")
            doc_.recompute()
            sv = doc_.addObject("TechDraw::DrawViewSpreadsheet", "Distinta_tabella")
            sv.Source = sh
            sv.CellStart, sv.CellEnd = "A1", f"{cols[-1]}{n_rows}"
            sv.TextSize = round(min(3.0, row * 0.5) / SHEET_UNIT, 1)
            page.addView(sv)
            sv.ScaleType = "Custom"
            sv.Scale = 1.0
            sv.X = x0 + width / 2.0
            sv.Y = y0 + row * n_rows / 2.0
            sv.Label = "Distinta"
            spec["bom"] = {"sheet": sh.Name, "view": sv.Name}
            out["bom"] = {"sheet": sh.Name, "view": sv.Name, "rows": len(items),
                          "box": [o._r(x) for x in (x0, y0, x0 + width, y0 + row * n_rows)]}
            if warn:
                out["warning"] = warn
        _save(doc_, page, spec)
        doc_.recompute()
        return out

    extra = o._transaction("Distinta e pallini", op)
    res["assembly"] = asm.Name
    res["items"] = [{"item": it["item"], "label": it["label"], "quantity": it["quantity"],
                     "material": material_of(it), **({"zone": zone_of.get(it["item"])}
                                                     if zones else {})} for it in items]
    if ex_view is not None:
        res["exploded_view"] = ex_view.Name
    res["balloons"] = extra["balloons"]
    res["bom"] = extra["bom"]
    if extra.get("warning"):
        res["warning"] = extra["warning"]
    res["note"] = ("tavola creata in due operazioni: per toglierla usa delete_drawing. Distinta e "
                   "pallini non si aggiornano da soli se l'assieme cambia: elimina e ricrea la tavola")
    return res


def delete_drawing(page):
    """Elimina una tavola: pagina, viste, sezioni, quote e squadratura. Il modello
    3D non viene toccato. Si annulla con undo."""
    p = _page(page)

    def collect():
        dims, views, groups = [], [], []
        for x in p.Views:
            if x.isDerivedFrom("TechDraw::DrawViewDimension") or \
                    x.TypeId == "TechDraw::DrawViewBalloon":
                dims.append(x)
            elif x.TypeId == "TechDraw::DrawProjGroup":
                groups.append(x)
                views.extend(x.Views)
            else:
                views.append(x)
        return dims, views, groups

    def op(doc):
        dims, views, groups = collect()
        sheets = [v.Source.Name for v in views
                  if v.TypeId == "TechDraw::DrawViewSpreadsheet" and v.Source is not None
                  and v.Source.Name.startswith("Distinta")]
        tpl = p.Template
        tpl_name = tpl.Name if tpl is not None else None
        page_name = p.Name
        names = [x.Name for x in dims + views + groups] + ([tpl_name] if tpl_name else []) + [page_name]
        label = p.Label
        # prima le quote e le sezioni (dipendono dalle viste), poi viste, gruppi, pagina
        order = dims + [v for v in views if v.TypeId == "TechDraw::DrawViewSection"] + \
            [v for v in views if v.TypeId != "TechDraw::DrawViewSection"] + groups
        for x in order:
            if doc.getObject(x.Name) is not None:
                doc.removeObject(x.Name)
        doc.removeObject(page_name)
        if tpl_name and doc.getObject(tpl_name) is not None:
            doc.removeObject(tpl_name)
        for n in sheets:
            if doc.getObject(n) is not None:
                doc.removeObject(n)
        # i dati di impaginazione in Meta restano: Meta non segue l'undo, e dopo un
        # undo la tavola ripristinata deve restare utilizzabile
        return {"ok": True, "page": page_name, "label": label, "removed": names}

    return o._transaction(f"elimina tavola {page}", op)
