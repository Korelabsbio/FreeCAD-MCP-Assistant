"""MCP server (stdio) that forwards calls to the ClaudeCAD addon in FreeCAD."""
import base64
import json
import os
import xmlrpc.client

try:  # SDK MCP 2.x
    from mcp.server.mcpserver import MCPServer as _Server, Image
except ImportError:  # SDK MCP 1.x
    from mcp.server.fastmcp import FastMCP as _Server, Image

VERSION = "0.12.0"
HOST = os.environ.get("CLAUDECAD_HOST", "127.0.0.1")
PORT = int(os.environ.get("CLAUDECAD_PORT", "9877"))

mcp = _Server(
    "claudecad",
    instructions=(
        "Assistente di modellazione FreeCAD 1.1 basato su PartDesign. "
        "Documento di lavoro: se la richiesta contiene 'sul documento attivo', lavora "
        "nel documento attivo (verifica con list_documents) e aggiungi un nuovo Body; "
        "altrimenti crea un documento nuovo. Un Body aggiunto a un documento esistente va "
        "posizionato (set_body_placement o align_bodies) e verificato con "
        "check_interference. "
        "Flusso: 0) su un documento gia' esistente (aperto o ripreso) chiama prima "
        "get_plan: mostra il piano, le fasi precedenti e le ultime operazioni; "
        "1) proponi all'utente un piano (body, sketch, piani di appoggio, "
        "operazioni) e attendi conferma; dopo la conferma scrivilo con update_plan "
        "(lo vede nel pannello di FreeCAD); se il documento ha gia' un piano e il "
        "lavoro e' nuovo usa update_plan con new_phase=true (il piano precedente resta "
        "consultabile come fase precedente), se continua lo stesso lavoro aggiungi i "
        "passi in coda; per ogni passo chiama set_step_status "
        "'in_progress' PRIMA di eseguirlo e 'done' (con gli oggetti creati) o 'error' "
        "(con nota) dopo. Ogni operazione e' registrata nel pannello: quelle senza un "
        "passo in corso compaiono tra le 'Altre operazioni'; "
        "2) sketch sui piani di origine del Body o "
        "su piani datum (create_datum_plane), mai su facce di solidi; 3) dopo ogni "
        "modifica di uno sketch leggi lo stato: non creare solidi finche' "
        "fully_constrained non e' true; 4) dai un nome a ogni vincolo dimensionale; "
        "5) le quote principali vanno nel foglio Parametri: dopo aver vincolato uno "
        "sketch usa promote_to_parameters, e collega le lunghezze delle feature con "
        "link_to_parameter; per cambiare una misura collegata usa set_parameter, per "
        "una non collegata set_datum o edit_feature, non ricreare; "
        "Cancellazioni (delete_objects, delete_joints, remove_part): prima l'anteprima "
        "(preview=true o l'elenco dei vincoli), poi conferma esplicita dell'utente, anche "
        "dentro un piano gia' approvato. "
        "6) dopo ogni feature controlla l'esito e fai uno screenshot; per thickness e "
        "draft scegli le facce con find_faces subito prima; per add_text indica nel "
        "piano testo, altezza, posizione, rilievo o incisione e faccia, e controlla che "
        "le dimensioni restituite entrino nella faccia; "
        "7) requisiti di posizione (fori a una distanza dai bordi, elementi centrati, "
        "interassi legati agli ingombri) vanno scritti come espressioni sui parametri "
        "con link_to_parameter, con le unita' ('lunghezza/2 - 10 mm'), non come numeri; "
        "verificali con try_parameters cambiando le quote principali (il modello torna "
        "com'era) e proponi di eliminare i parametri rimasti inutilizzati "
        "(get_parameters: unused; link_to_parameter: now_unused). "
        "Pocket asporta nel verso opposto alla normale dello sketch: se il materiale "
        "e' dall'altra parte usa reversed=true, oppure symmetric=true. "
        "save_document, export ed export_drawing scrivono solo nella cartella di lavoro "
        "e non sovrascrivono senza overwrite=true: chiedi all'utente prima di usarlo. "
        "Messe in tavola: create_drawing (proiezione europea 'First angle' salvo richiesta "
        "diversa) compila titolo, autore, data e scala; il resto del cartiglio con "
        "set_title_block. Per quotare: auto_dimension per ingombri e fori, poi "
        "find_view_edges e add_dimension per le quote mirate. Dopo le quote e dopo ogni "
        "set_parameter che cambia gli ingombri controlla drawing_layout (problems) e fai "
        "screenshot(view='page', target=pagina): se le quote si sovrappongono usa "
        "move_dimension, se le viste sono strette drawing_layout con scale='auto'. "
        "Se un'operazione rende non valido il modello l'addon la annulla da solo "
        "(rolled_back) e indica probable_cause: riporta l'errore e proponi la "
        "correzione; usa allow_errors=true solo per uno stato intermedio voluto e "
        "correggilo subito dopo. Le risposte riportano in 'recompute' errori nuovi, "
        "risolti e gia' presenti. Se una risposta e' 'cancelled' (FreeCAD occupato) o "
        "'running' (operazione lunga, prosegue in FreeCAD), usa status(ticket) finche' "
        "arriva il risultato: non ripetere l'operazione. A fine lavoro nascondi i piani di riferimento "
        "(set_visibility) e, se una feature ora descrive altro, rinominala "
        "(rename_object). Assiemi: create_assembly, add_part per ogni Body, ground_part "
        "sul pezzo di riferimento, poi add_joint con riferimenti presi da find_faces/"
        "find_edges sul Body; controlla con get_assembly vincoli violati, pezzi liberi e "
        "interferenze. Preferisci Revolute/Cylindrical sui fori e Distance tra facce "
        "piane. Per verificare corse e ingombri usa drive_joint su un intervallo (torna "
        "da solo alla partenza) e riporta primo contatto e tratto libero; i vincoli "
        "meccanici di FreeCAD (ingranaggi, cinghie, viti) non accoppiano: usa "
        "couple_joints. Tavola d'assieme con create_assembly_drawing, solo su richiesta. "
        "Viste esplose (solo su richiesta): create_exploded_view con auto (asse e gioco) o "
        "moves espliciti; controlla interferences e displacement_mm, poi "
        "screenshot(exploded=vista); per la tavola esplosa create_assembly_drawing con "
        "exploded, balloon_text ed eventualmente zones. "
        "Ruote dentate: add_gear in un Body vuoto per ruota, poi gear_pair per "
        "posizionarle e verificarle; riporta gioco e distanza tra i fianchi. Per pezzi da "
        "stampare in un pezzo solo chiedi o proponi un gioco tra i fianchi di almeno "
        "0,2 mm (profile_shift) e verifica il movimento."
    ),
)


# The Claude app stops waiting for a tool after about 60 s (not
# configurable, and beyond 30 s it is not reliable). A limit inside
# FreeCAD is not enough: during a long recompute (for example a view with many dimensions)
# FreeCAD runs C++ code without releasing the Python lock, and the addon
# cannot respond to anything until it has finished. This is why the limit is here, in the
# MCP server, which is a separate process: each call starts in a thread; if
# it has not finished within RESPOND_S, the tool immediately responds "running" with a
# ticket and the call goes on; status(ticket) reads its result.
import concurrent.futures  # noqa: E402
import itertools  # noqa: E402
import threading  # noqa: E402
import time  # noqa: E402

RESPOND_S = 30.0        # response to the tool within this time
TICKET_WAIT_S = 25.0    # maximum wait of status(ticket)
DIRECT = ("status", "addon_version", "ping")  # they respond without going through the queue
_tickets = {}           # ticket -> (name, future, start)
_ticket_ids = itertools.count(1)
_tickets_lock = threading.Lock()


def _submit(fn, *args):
    """Like a ThreadPoolExecutor, but with daemon threads: a call left hanging
    on FreeCAD does not prevent the MCP server from closing."""
    fut = concurrent.futures.Future()

    def run():
        try:
            fut.set_result(fn(*args))
        except BaseException as e:  # noqa: BLE001
            fut.set_exception(e)
    threading.Thread(target=run, daemon=True).start()
    return fut


class _Transport(xmlrpc.client.Transport):
    def __init__(self, timeout):
        super().__init__()
        self._timeout = timeout

    def make_connection(self, host):
        conn = super().make_connection(host)
        conn.timeout = self._timeout
        return conn


def _rpc(name="ping", timeout=None):
    if timeout is None:
        timeout = 5.0 if name in DIRECT else 3600.0
    return xmlrpc.client.ServerProxy(f"http://{HOST}:{PORT}", allow_none=True,
                                     transport=_Transport(timeout))


def _vkey(v):
    try:
        return tuple(int(x) for x in str(v).split("."))
    except ValueError:
        return (0,)


def _addon_version():
    """Version of the loaded addon. Since 0.6.2 it responds without going through the queue;
    with older addons version() is used (queued)."""
    try:
        return _rpc("addon_version").addon_version()
    except xmlrpc.client.Fault:
        try:
            return _rpc("version", 30.0).version().get("addon")
        except xmlrpc.client.Fault:
            return "precedente alla 0.2.0"


def _check_version():
    """Before each call (it costs a local round trip): the addon may have been
    reloaded from the panel with a different version. None if all is well or if
    FreeCAD is too busy to respond (the call will go into the queue anyway)."""
    try:
        addon = _addon_version()
    except TimeoutError:
        return None
    if addon == VERSION:
        return None
    if _vkey(addon) > _vkey(VERSION):
        fix = ("Il componente vecchio e' il SERVER MCP: chiudi l'app Claude con Quit "
               "(icona nell'area di notifica), chiudi eventuali processi python "
               "claudecad_mcp.py rimasti attivi, riapri l'app e usa una chat nuova.")
    else:
        fix = ("Il componente vecchio e' l'ADDON in FreeCAD: usa reload_addon (o il menu "
               "del pannello 'Ricarica ClaudeCAD'), oppure chiudi e riapri FreeCAD.")
    return {"ok": False, "error": (
        f"Versioni diverse: addon ClaudeCAD in FreeCAD {addon}, server MCP {VERSION}. "
        f"{fix} Nessuna modifica e' stata fatta al modello.")}


def _errors(name, fn):
    """Runs fn translating communication errors into results."""
    try:
        return fn()
    except ConnectionRefusedError:
        return {"ok": False, "error": (
            f"FreeCAD non raggiungibile su {HOST}:{PORT}. "
            "Verifica che FreeCAD sia aperto e che la Report view mostri "
            "'ClaudeCAD: RPC avviato'.")}
    except TimeoutError:
        return {"ok": False, "busy": True, "error": (
            f"FreeCAD non risponde a '{name}': sta eseguendo un calcolo lungo. "
            "Riprova tra poco o usa status")}
    except xmlrpc.client.Fault as f:
        return {"ok": False, "error": (
            f"errore RPC su '{name}': {f.faultString}. "
            f"Possibile addon non aggiornato alla versione {VERSION}: usa reload_addon "
            "o riavvia FreeCAD.")}
    except OSError as e:
        return {"ok": False, "error": f"errore di comunicazione con FreeCAD: {e}"}


def _call(name, *args, timeout=None):
    if name in DIRECT:
        return _errors(name, lambda: getattr(_rpc(name, timeout), name)(*args))
    if name not in ("version", "reload_addon"):
        mismatch = _errors(name, _check_version)
        if mismatch:
            return mismatch
    fut = _submit(_errors, name, lambda: getattr(_rpc(name), name)(*args))
    try:
        return fut.result(timeout=RESPOND_S)
    except concurrent.futures.TimeoutError:
        with _tickets_lock:
            tid = next(_ticket_ids)
            _tickets[tid] = (name, fut, time.time())
        return {"ok": False, "running": True, "ticket": tid, "error": (
            f"'{name}' non e' finita entro {RESPOND_S:g} s e prosegue in FreeCAD: leggi il "
            f"risultato con status(ticket={tid}), che aspetta fino a {TICKET_WAIT_S:g} s. "
            "NON ripetere l'operazione.")}


def _out(res):
    return json.dumps(res, ensure_ascii=False, indent=1)


# ------------------------------------------------------------ state

@mcp.tool()
def version() -> str:
    """Versions of MCP server, addon and FreeCAD; working folder where files can be
    saved/exported. The server and addon versions must match."""
    res = _call("version")
    if isinstance(res, dict):
        res["server"] = VERSION
        if res.get("addon") and res["addon"] != VERSION:
            res["warning"] = ("server e addon hanno versioni diverse: vedi il messaggio di errore "
                              "degli altri strumenti" + (". " + res["warning"] if res.get("warning") else ""))
    return _out(res)


@mcp.tool()
def get_state() -> str:
    """Tree of the active document: bodies, features with parameters (type, length,
    SideType, Reversed), sketches with DoF and named dimensions, datum planes, volumes,
    associated file and unsaved changes."""
    return _out(_call("get_state"))


@mcp.tool()
def new_document(name: str = "Claude") -> str:
    """Creates a new FreeCAD document and makes it active."""
    return _out(_call("new_document", name))


@mcp.tool()
def create_body(label: str = "Body") -> str:
    """Creates a PartDesign Body in the active document."""
    return _out(_call("create_body", label))


@mcp.tool()
def create_datum_plane(body: str, base: str = "XY_Plane", offset_mm: float = 0.0,
                       rot_x_deg: float = 0.0, rot_y_deg: float = 0.0,
                       label: str | None = None) -> str:
    """Creates a datum plane in the body. base: XY_Plane, XZ_Plane, YZ_Plane or another
    datum plane. offset_mm along the base's normal; rotations around the base's local
    X and Y axes. Use it as a support for sketches."""
    return _out(_call("create_datum_plane", body, base, offset_mm, rot_x_deg, rot_y_deg, label))


# ------------------------------------------------------------ sketch

@mcp.tool()
def create_sketch(body: str, plane: str = "XY_Plane", offset_mm: float = 0.0,
                  label: str | None = None) -> str:
    """Creates a sketch in the body. plane: XY_Plane, XZ_Plane, YZ_Plane or the name
    of a datum plane. offset_mm moves the sketch along the plane's normal."""
    return _out(_call("create_sketch", body, plane, offset_mm, label))


@mcp.tool()
def add_geometry(sketch: str, items: list[dict]) -> str:
    """Adds geometry (coordinates in mm in the sketch plane).
    Elements:
      {"type":"line","p1":[x,y],"p2":[x,y]}
      {"type":"circle","center":[x,y],"r":R}
      {"type":"arc","center":[x,y],"r":R,"start_deg":a,"end_deg":b}
      {"type":"point","p":[x,y]}
    Optional key "construction": true. Returns ids and solver state."""
    return _out(_call("add_geometry", sketch, items))


@mcp.tool()
def add_constraints(sketch: str, items: list[dict]) -> str:
    """Adds constraints. Each element: {"type": str, "args": [int...],
    "value": float|null, "name": str|null}. The args follow Sketcher.Constraint:
    geoId and posId (1=start, 2=end, 3=centre). geoId -1 = horizontal axis
    (with posId 1 = origin), -2 = vertical axis. Distances in mm, Angle in degrees.
    Examples: {"type":"Coincident","args":[0,2,1,1]},
            {"type":"Horizontal","args":[0]},
            {"type":"DistanceX","args":[0,1,0,2],"value":40,"name":"width"},
            {"type":"Radius","args":[4],"value":3,"name":"r_hole"}."""
    return _out(_call("add_constraints", sketch, items))


@mcp.tool()
def set_datum(sketch: str, constraint: str, value: float, allow_errors: bool = False) -> str:
    """Changes the value of a dimensional constraint, by name (e.g. "width")
    or by index ("3"). mm for distances, degrees for Angle.
    If the change makes the model invalid it is rolled back (rolled_back);
    allow_errors=true keeps it (intended intermediate state)."""
    return _out(_call("set_datum", sketch, constraint, value, allow_errors))


@mcp.tool()
def delete_constraints(sketch: str, constraints: list[str]) -> str:
    """Deletes constraints by name or index. After deletion the indices change:
    reread them in the returned state."""
    return _out(_call("delete_constraints", sketch, constraints))


@mcp.tool()
def delete_geometry(sketch: str, ids: list[int]) -> str:
    """Deletes geometry by index. FreeCAD also deletes the constraints that use it;
    the remaining indices change: reread the returned state."""
    return _out(_call("delete_geometry", sketch, ids))


@mcp.tool()
def sketch_status(sketch: str) -> str:
    """Solver state: DoF, conflicting/redundant/malformed constraints, open
    vertices, geometry with coordinates, constraints with names and values, named dimensions."""
    return _out(_call("sketch_status", sketch))


# ------------------------------------------------------------ features

@mcp.tool()
def pad(sketch: str, length_mm: float, symmetric: bool = False,
        reversed: bool = False, label: str | None = None) -> str:
    """Extrudes the sketch (PartDesign Pad). symmetric: half the length on each side."""
    return _out(_call("pad", sketch, length_mm, symmetric, reversed, label))


@mcp.tool()
def pocket(sketch: str, length_mm: float | None = None, mode: str = "length",
           symmetric: bool = False, reversed: bool = False,
           label: str | None = None) -> str:
    """Removes material (PartDesign Pocket). mode: "length" (needs length_mm)
    or "through_all" (through). Cuts in the direction opposite to the sketch
    normal: use reversed=true if the material is on the other side, or
    symmetric=true for both directions."""
    return _out(_call("pocket", sketch, length_mm, mode, symmetric, reversed, label))


@mcp.tool()
def edit_feature(feature: str, length_mm: float | None = None, mode: str | None = None,
                 symmetric: bool | None = None, reversed: bool | None = None,
                 allow_errors: bool = False) -> str:
    """Modifies an existing Pad or Pocket; omitted parameters stay unchanged.
    Returns the parameters before and after. If the change makes the
    model invalid it is rolled back; allow_errors=true keeps it."""
    return _out(_call("edit_feature", feature, length_mm, mode, symmetric, reversed,
                      allow_errors))


@mcp.tool()
def recompute() -> str:
    """Recomputes the document and returns the features in error with their message."""
    return _out(_call("recompute"))


@mcp.tool()
def undo(steps: int = 1) -> str:
    """Undoes the last steps. Each Claude operation is a single transaction."""
    return _out(_call("undo", steps))


# ------------------------------------------------------------ files

@mcp.tool()
def save_document(path: str | None = None, overwrite: bool = False) -> str:
    """Saves the document (.FCStd). path relative to the working folder
    (e.g. "brackets/bracket_L.FCStd"); without path it saves to the file already associated.
    Does not overwrite existing files without overwrite=true."""
    return _out(_call("save_document", path, overwrite))


@mcp.tool()
def export(path: str, objects: list[str] | None = None, overwrite: bool = False,
           stl_tolerance_mm: float = 0.05) -> str:
    """Exports to STEP (.step/.stp) or STL (.stl) according to the extension. path relative
    to the working folder. By default exports all Bodies. Does not overwrite existing
    files without overwrite=true."""
    return _out(_call("export", path, objects, overwrite, stl_tolerance_mm))


@mcp.tool()
def screenshot(view: str = "isometric", target: str | None = None,
               width: int = 800, height: int = 600, exploded: str | None = None,
               labels: bool = True):
    """Image of the 3D view. view: isometric, front, top, right, sketch
    (for 'sketch' give target = sketch name), page (image of a TechDraw
    drawing: target = page name; only width counts).
    exploded: name of an exploded view ("" = the assembly's only one): the assembly is
    exploded only for the capture, with explosion lines and labels (labels=false to
    remove them), and reassembled; no change to the document."""
    res = _call("screenshot", view, target, width, height, exploded, labels)
    if not res.get("ok"):
        return _out(res)
    return Image(data=base64.b64decode(res["png_base64"]), format="png")


# ------------------------------------------------------------ parameters

@mcp.tool()
def set_parameter(name: str, value: float, unit: str = "mm",
                  description: str | None = None, allow_errors: bool = False) -> str:
    """Creates or updates a parameter in the Parametri sheet and recomputes the model.
    unit: "mm", "deg" or "" (pure number). Returns the previous and new value,
    dimensions using it, errors and updated volumes. It is the way to change a
    linked dimension. If the new value makes the model invalid the change
    is rolled back (rolled_back, with errors and probable cause); allow_errors=true
    keeps it, for example when two parameters must be changed in sequence."""
    return _out(_call("set_parameter", name, value, unit, description, allow_errors))


@mcp.tool()
def get_parameters() -> str:
    """List of parameters: name, value, unit, description and the dimensions using them;
    unused = parameters that no longer drive anything."""
    return _out(_call("get_parameters"))


@mcp.tool()
def try_parameters(values: dict, body: str | None = None) -> str:
    """Trial without modifying the model: sets the parameters ({"length": 140,
    "width": 100}; units those of the sheet), recomputes, measures and always rolls back.
    For each Body: volume, bounding box and holes (centre, diameter, distance of the centre from the
    sides of the bounding box: edge_distance x-/x+/y-/y+, min_edge_distance), before (before) and
    during the trial (trial); errors and probable cause if the change breaks the model.
    Use it to verify requirements after linking them to parameters."""
    return _out(_call("try_parameters", values, body))


@mcp.tool()
def link_to_parameter(object: str, target: str, expression: str) -> str:
    """Links a dimension to a parameter. object: sketch or feature. target: name
    (or index) of the sketch's dimensional constraint, or a feature property
    (e.g. "Length"). expression: parameter name ("thickness") or
    expression ("width / 2", "thickness * 2 + 1 mm"); parameter names
    are prefixed with "Parametri." automatically. Sums and differences with
    lengths require the unit ("length/2 - 10 mm"). If the dimension was already
    linked, now_unused lists the parameters that no longer drive anything."""
    return _out(_call("link_to_parameter", object, target, expression))


@mcp.tool()
def unlink_parameter(object: str, target: str) -> str:
    """Removes a dimension's link to a parameter; the dimension keeps its current value."""
    return _out(_call("unlink_parameter", object, target))


@mcp.tool()
def delete_parameter(name: str, force: bool = False) -> str:
    """Deletes a parameter. If it is in use it is refused, unless force=true, which first
    unlinks the dimensions (which keep their value). Ask the user for confirmation before force."""
    return _out(_call("delete_parameter", name, force))


@mcp.tool()
def promote_to_parameters(sketch: str, names: list[str] | None = None) -> str:
    """For each named dimension of the sketch (or only those in names) creates a parameter
    with the same name and the current value, and links it. If a parameter with that
    name already exists with a different value, the dimension is skipped and reported."""
    return _out(_call("promote_to_parameters", sketch, names))


# ------------------------------------------------------------ revolutions

@mcp.tool()
def revolve(sketch: str, axis: str = "sketch_v", angle_deg: float = 360.0,
            symmetric: bool = False, reversed: bool = False, label: str | None = None) -> str:
    """Revolved solid from the sketch (turned parts). axis: "sketch_v" or
    "sketch_h" (sketch axes) or "X", "Y", "Z" (Body axes).
    The profile must not cross the axis."""
    return _out(_call("revolve", sketch, axis, angle_deg, symmetric, reversed, label))


@mcp.tool()
def groove(sketch: str, axis: str = "sketch_v", angle_deg: float = 360.0,
           symmetric: bool = False, reversed: bool = False, label: str | None = None) -> str:
    """Revolved cut (grooves, recesses). Axes as for revolve."""
    return _out(_call("groove", sketch, axis, angle_deg, symmetric, reversed, label))


# ------------------------------------------------------------ edges

@mcp.tool()
def find_edges(where: dict | None = None, body: str | None = None) -> str:
    """Edges of the current solid with name (EdgeN), type, length, end points or
    centre/radius, direction, bounding box. Filters in where (all optional):
      "type": "line" | "circle" | "ellipse" | "bspline" | "other"
      "parallel_to": "x" | "y" | "z"  (lines only, by direction)
      "axis": "x" | "y" | "z"  (circles only, by the circle's axis)
      "x" / "y" / "z": value  -> edge entirely at that coordinate
      "x_min", "x_max", ... -> edge within the limits
      "radius", "length", "tolerance" (default 0.001)
    Examples: {"parallel_to": "z"} vertical edges; {"type": "line", "z": 6} straight
    edges of the face at z=6. body is needed only if the document has more than one Body.
    Always use it before fillet and chamfer: EdgeN names change after every feature."""
    return _out(_call("find_edges", where, body))


@mcp.tool()
def fillet(edges: list[str], radius_mm: float, label: str | None = None,
           body: str | None = None) -> str:
    """Fillet on the given edges (names from find_edges)."""
    return _out(_call("fillet", edges, radius_mm, label, body))


@mcp.tool()
def chamfer(edges: list[str], size_mm: float, size2_mm: float | None = None,
            angle_deg: float | None = None, label: str | None = None,
            body: str | None = None) -> str:
    """Chamfer on the given edges (names from find_edges): equal distance (only
    size_mm), two distances (size2_mm) or distance and angle (angle_deg)."""
    return _out(_call("chamfer", edges, size_mm, size2_mm, angle_deg, label, body))


# ------------------------------------------------------------ advanced features (0.9.0)

@mcp.tool()
def thickness(faces: list[str], thickness_mm: float, inward: bool = True, join: str = "arc",
              label: str | None = None, body: str | None = None) -> str:
    """Shell: removes the given faces (openings, names from find_faces,
    e.g. the top face with normal "+z") and leaves walls of thickness thickness_mm.
    inward=true (default): inwards, the bounding box does not change; false:
    outwards. join: "arc" (rounded outer edges) or "intersection" (sharp).
    If the thickness is incompatible the feature fails and is rolled back."""
    return _out(_call("thickness", faces, thickness_mm, inward, join, label, body))


@mcp.tool()
def draft(faces: list[str], angle_deg: float, neutral: str = "XY_Plane", reversed: bool = False,
          label: str | None = None, body: str | None = None) -> str:
    """Draft: tilts the given faces (names from find_faces) by angle_deg relative to the
    neutral plane, which stays unchanged. neutral: XY_Plane, XZ_Plane, YZ_Plane, a datum
    plane or a face FaceN of the solid (e.g. the bottom). Positive angle: the faces
    narrow moving away from the neutral plane; reversed=true: they widen."""
    return _out(_call("draft", faces, angle_deg, neutral, reversed, label, body))


@mcp.tool()
def loft(sections: list[str], ruled: bool = False, closed: bool = False,
         subtractive: bool = False, label: str | None = None) -> str:
    """Loft between closed profiles (at least 2 sketches of the same Body, in order),
    usually on parallel planes at different heights (create_sketch with offset_mm or datum
    planes). ruled=true: ruled surfaces between consecutive profiles. subtractive=true:
    removes material. The sketches are hidden."""
    return _out(_call("loft", sections, ruled, closed, subtractive, label))


@mcp.tool()
def sweep(profile: str, path: str, path_edges: list[str] | None = None, mode: str = "standard",
          transition: str = "transformed", subtractive: bool = False,
          label: str | None = None) -> str:
    """Sweep (Pipe): sweeps the closed profile along a continuous path.
    profile: profile sketch, at the start of the path and perpendicular to it.
    path: path sketch (all its edges, or only path_edges ["Edge1", ...]).
    mode: "standard", "frenet" (helical paths) or "fixed". transition (non-tangent
    segments): "transformed", "right" or "round". subtractive=true: removes material."""
    return _out(_call("sweep", profile, path, path_edges, mode, transition, subtractive, label))


@mcp.tool()
def helix(profile: str, axis: str = "sketch_v", pitch_mm: float | None = None,
          height_mm: float | None = None, turns: float | None = None,
          left_handed: bool = False, subtractive: bool = False,
          label: str | None = None) -> str:
    """Helix (springs, spirals, helical grooves): the closed profile rotates and rises
    around the axis. axis: sketch_v, sketch_h (axes of the profile sketch), X, Y, Z.
    Give exactly two of pitch_mm, height_mm and turns. The pitch must exceed
    the profile's size along the axis (otherwise refused: interpenetrating turns).
    For standard threads use hole with thread."""
    return _out(_call("helix", profile, axis, pitch_mm, height_mm, turns, left_handed,
                      subtractive, label))


# ------------------------------------------------------------ text on 3D (0.9.1)

@mcp.tool()
def add_text(text: str, plane: str = "XY_Plane", x: float = 0.0, y: float = 0.0,
             offset_mm: float = 0.0, size_mm: float = 5.0, depth_mm: float = 1.0,
             mode: str = "emboss", align: str = "center", valign: str = "middle",
             angle_deg: float = 0.0, mirror: bool = False, tracking_mm: float = 0.0,
             font: str | None = None, label: str | None = None, body: str | None = None) -> str:
    """Embossed (mode "emboss", Pad) or engraved ("engrave", Pocket) text on a planar
    face, through ShapeString. plane: XY_Plane, XZ_Plane, YZ_Plane or a datum plane
    (not a face). x, y: text point in the plane, aligned with align (left,
    center, right) and valign (bottom, middle, top); offset_mm: height of the face along
    the plane's normal (e.g. 5 for the top face of a 5 mm thick plate).
    size_mm: character height; depth_mm: embossing height or engraving depth.
    The text reads correctly looking at the plane from its normal side; for a face
    pointing the other way (e.g. the bottom of the part) use mirror=true. font: None =
    osifont included in FreeCAD, or path or name of an installed font (arial).
    Refused if it does not add or remove material; warning if it goes outside the part.
    Returns the real width and height of the text. Planar surfaces only."""
    return _out(_call("add_text", text, plane, x, y, offset_mm, size_mm, depth_mm, mode,
                      align, valign, angle_deg, mirror, tracking_mm, font, label, body))


@mcp.tool()
def edit_text(feature: str, text: str | None = None, size_mm: float | None = None,
              depth_mm: float | None = None, x: float | None = None, y: float | None = None,
              offset_mm: float | None = None, angle_deg: float | None = None,
              font: str | None = None) -> str:
    """Edits a text created with add_text (feature = its Pad/Pocket or its
    ShapeString): text, height, depth, position, rotation, font. Height
    (ShapeString.Size) and depth (Length) linked to parameters are changed with
    set_parameter."""
    return _out(_call("edit_text", feature, text, size_mm, depth_mm, x, y, offset_mm,
                      angle_deg, font))

@mcp.tool()
def import_dxf(path: str, plane: str = "XY_Plane", x: float = 0.0, y: float = 0.0,
               offset_mm: float = 0.0, depth_mm: float = 1.0, mode: str = "emboss",
               align: str = "center", valign: str = "middle", scale: float = 1.0,
               width_mm: float | None = None, angle_deg: float = 0.0, mirror: bool = False,
               label: str | None = None, body: str | None = None) -> str:
    """Imports the closed outlines of a DXF (e.g. text converted to paths or a logo
    exported from Inkscape, R12 or R14) into a sketch and embosses them (mode
    "emboss", Pad) or engraves them ("engrave", Pocket) on an origin or datum plane, like
    add_text. path: absolute or relative to the working folder (read only).
    The drawing is aligned with align/valign to point x, y of the plane; scale scales it,
    or width_mm sets its width. offset_mm: height of the face; mirror=true
    for a face pointing the other way. Open paths are discarded (only
    closed outlines become solids; inner holes, e.g. in letters, stay holes).
    Returns outlines, discarded paths, scale and real bounding box."""
    return _out(_call("import_dxf", path, plane, x, y, offset_mm, depth_mm, mode, align,
                      valign, scale, width_mm, angle_deg, mirror, label, body))


# ------------------------------------------------------------ holes

@mcp.tool()
def hole(sketch: str, diameter_mm: float | None = None, thread: str | None = None,
         depth_mm: float | None = None, through_all: bool = False, cut: str | None = None,
         cut_diameter_mm: float | None = None, cut_depth_mm: float | None = None,
         countersink_angle_deg: float | None = None, reversed: bool = False,
         label: str | None = None) -> str:
    """PartDesign hole on each circle of the sketch (the centre counts, the radius does not).
    Give diameter_mm or an ISO thread with pitch (e.g. "M6x1.0", "M8x1.25"): the thread
    is not modelled, the hole is at the tap-drill diameter. Depth: depth_mm or
    through_all. cut: "counterbore" (cut_diameter_mm and cut_depth_mm) or
    "countersink" (cut_diameter_mm, optional countersink_angle_deg).
    Drills in the direction opposite to the sketch normal; reversed inverts it."""
    return _out(_call("hole", sketch, diameter_mm, thread, depth_mm, through_all, cut,
                      cut_diameter_mm, cut_depth_mm, countersink_angle_deg, reversed, label))


# ------------------------------------------------------------ patterns

@mcp.tool()
def linear_pattern(features: list[str], direction: str, count: int,
                   length_mm: float | None = None, spacing_mm: float | None = None,
                   direction2: str | None = None, count2: int = 1,
                   length2_mm: float | None = None, spacing2_mm: float | None = None,
                   label: str | None = None) -> str:
    """Repeats features in a line. direction: "X", "Y", "Z" or "sketch_h"/"sketch_v"
    (axes of the first feature's sketch). count: total number of copies, original
    included. Give length_mm (distance between first and last copy) or spacing_mm
    (pitch). Optional second direction with direction2, count2, length2_mm/spacing2_mm."""
    return _out(_call("linear_pattern", features, direction, count, length_mm, spacing_mm,
                      direction2, count2, length2_mm, spacing2_mm, label))


@mcp.tool()
def polar_pattern(features: list[str], axis: str, count: int, angle_deg: float = 360.0,
                  label: str | None = None) -> str:
    """Repeats features around an axis ("X", "Y", "Z", "sketch_h", "sketch_v").
    count copies, original included, spread over angle_deg (360 = full turn)."""
    return _out(_call("polar_pattern", features, axis, count, angle_deg, label))


@mcp.tool()
def mirror(features: list[str], plane: str, label: str | None = None) -> str:
    """Mirrors features about "XY", "XZ", "YZ" or a datum plane (by name)."""
    return _out(_call("mirror", features, plane, label))


# ------------------------------------------------------------ plan

@mcp.tool()
def update_plan(title: str, steps: list[dict], new_phase: bool = False) -> str:
    """Writes or updates the plan shown in FreeCAD's panel (saved in the file).
    steps, in order: [{"id": "1", "title": "Sketch disc Ø80 on XY"},
    {"id": "1.1", "title": "Pad 10 mm", "parent": "1"}, ...]. Steps already started,
    done or in error must stay with the same title; planned ones can be
    modified, reordered or removed; new ones can be added.
    new_phase=true: new work on a document that already has a plan; the current plan
    is archived as a previous phase and the steps start over. If the current
    plan is completed and the new steps do not keep it, the new phase opens by
    itself (response: new_phase). Steps of previous phases are not rolled back with
    rollback_to_step: use undo or targeted changes."""
    return _out(_call("update_plan", title, steps, bool(new_phase)))


@mcp.tool()
def set_step_status(id: str, status: str, objects: list[str] | None = None,
                    note: str | None = None) -> str:
    """Status of a step: planned, in_progress, done, error, skipped. Set
    in_progress BEFORE running the step (it is the point from which it can be rolled back);
    at the end of the step done with objects = names of the objects created, or error with note."""
    return _out(_call("set_step_status", id, status, objects, note))


@mcp.tool()
def get_plan(log_limit: int = 20) -> str:
    """Current plan (with phase) with statuses, linked objects and objects no longer
    present; previous phases; the last log_limit operations recorded in the current
    phase (outcome: ok, rolled back, error) and how many are outside the plan's steps.
    Call it first when you resume an existing document."""
    return _out(_call("get_plan", int(log_limit)))


@mcp.tool()
def rollback_to_step(id: str, force: bool = False) -> str:
    """Rolls back the given step and all the following ones, bringing the model back to its state
    before the step started; the steps return to planned. Refuses if there are
    manual changes in the meantime (force=true to roll them back anyway) or if the
    undo history is not long enough. Use it only when the user asks."""
    return _out(_call("rollback_to_step", id, force))


@mcp.tool()
def restore_rolled_back_steps() -> str:
    """Restores (with Redo) the operations undone by the last rollback_to_step and
    puts steps, statuses and objects back as they were. Works only right after the rollback:
    if the model or the plan has changed in the meantime it is refused."""
    return _out(_call("restore_rolled_back_steps"))


# ------------------------------------------------------------ documents and bodies

@mcp.tool()
def list_documents() -> str:
    """Documents open in FreeCAD: name, label, file, which one is active, Bodies, plan."""
    return _out(_call("list_documents"))


@mcp.tool()
def set_active_document(name: str) -> str:
    """Makes an open document active (by name or label). All tools
    work on the active document."""
    return _out(_call("set_active_document", name))


@mcp.tool()
def set_body_placement(body: str, x_mm: float = 0.0, y_mm: float = 0.0, z_mm: float = 0.0,
                       axis: str = "Z", angle_deg: float = 0.0) -> str:
    """Absolute position of a Body: translation and rotation around X, Y or Z.
    Refused if the position is linked to parameters (use set_parameter).
    To link it: link_to_parameter(body, "Placement.Base.x", "centre_distance");
    allowed targets: Placement.Base.x/y/z, Placement.Rotation.Angle."""
    return _out(_call("set_body_placement", body, x_mm, y_mm, z_mm, axis, angle_deg))


@mcp.tool()
def find_faces(where: dict | None = None, body: str | None = None) -> str:
    """Faces of a Body's solid (global coordinates) with name FaceN, type, area,
    centre and outward normal (planar) or axis and radius (cylindrical). Filters in where:
      "type": "plane" | "cylinder" | "cone" | "sphere" | "torus" | "bspline" | "other"
      "normal": "z", "-z", "+x", ... (planar, outward direction)
      "axis": "x" | "y" | "z" (cylinders)
      "x"/"y"/"z": face entirely at that coordinate; "x_min".."z_max"; "radius".
    Example: {"type": "plane", "normal": "z", "z": 10} = top face at z=10."""
    return _out(_call("find_faces", where, body))


@mcp.tool()
def align_bodies(moving_body: str, moving_ref: str, fixed_body: str, fixed_ref: str,
                 offset_mm: float = 0.0, flip: bool = False) -> str:
    """Moves moving_body aligning one of its references to one of fixed_body (static:
    does not follow later changes). EdgeN/FaceN references from find_edges/find_faces.
    Allowed pairs:
      circle->circle: coaxial, centres coincident; offset along the normal
      plane->plane: faces in contact (opposite normals); offset = gap between the faces
      circle->plane: circle resting on the face; offset = distance
      cylinder->cylinder: coaxial, axial position unchanged; offset along the axis
      line->line: same line; offset along the edge
    flip=true: normals pointing the same way instead of opposite (or opposite direction for axes).
    Returns the new position and the interference with fixed_body."""
    return _out(_call("align_bodies", moving_body, moving_ref, fixed_body, fixed_ref,
                      offset_mm, flip))


@mcp.tool()
def check_interference(body_a: str, body_b: str) -> str:
    """Common volume between two Bodies (0 if they do not interpenetrate) and minimum distance."""
    return _out(_call("check_interference", body_a, body_b))


# ------------------------------------------------------------ drawings

@mcp.tool()
def create_drawing(body: str | None = None, template: str = "A4_Landscape_ISO5457_minimal",
                   views: list[str] | None = None, scale: str = "auto",
                   projection: str = "First angle", hidden_lines: bool = True,
                   isometric: bool = False, label: str | None = None) -> str:
    """Creates a TechDraw drawing of the Body with a group of views.
    views: subset of Front, Top, Right, Left, Bottom, Rear (Front mandatory;
    default Front, Top, Right). projection: "First angle" (European) or "Third angle".
    scale: "auto" (the largest of the ISO 5455 series that fits) or "1:2", "2:1"...
    template: name of a template in Templates/ISO (e.g. A3_Landscape_ISO5457_minimal,
    A4_Portrait_ISO5457_minimal, ..._advanced). Fills in title (the Body's label),
    author, date, scale. Returns page, views (name, label, frame on the
    page in mm), scale, title block fields and layout problems."""
    return _out(_call("create_drawing", body, template, views, scale, projection,
                      hidden_lines, isometric, label))


@mcp.tool()
def set_title_block(page: str, title: str | None = None, author: str | None = None,
                    date: str | None = None, material: str | None = None,
                    drawing_number: str | None = None, revision: str | None = None,
                    approved_by: str | None = None, document_type: str | None = None,
                    tolerances: str | None = None, fields: dict | None = None) -> str:
    """Fills in the title block. Convenience names are mapped to the template fields;
    fields accepts the original field names (e.g. {"legal_owner_1": "..."}).
    Returns all the available fields with their value."""
    return _out(_call("set_title_block", page, title, author, date, material,
                      drawing_number, revision, approved_by, document_type, tolerances,
                      fields))


@mcp.tool()
def find_view_edges(view: str, kind: str | None = None, orientation: str | None = None,
                    min_length: float | None = None, radius: float | None = None,
                    include_hidden: bool = False, include_vertices: bool = False) -> str:
    """Edges of a view (EdgeN) with type (line, circle, arc), length, end points,
    orientation (horizontal, vertical, oblique), centre and diameter of circles;
    "thread" (e.g. "M8") for circles that are threaded holes.
    2D view coordinates, unscaled, origin at the centre of the view, y
    up: they are NOT model coordinates. include_vertices adds the VertexN."""
    return _out(_call("find_view_edges", view, kind, orientation, min_length, radius,
                      include_hidden, include_vertices))


@mcp.tool()
def add_dimension(view: str, type: str, refs: list[str], label: str | None = None) -> str:
    """Adds a dimension to the view. type: Distance, DistanceX, DistanceY, Radius,
    Diameter, Angle. refs: one or two references from find_view_edges, e.g. ["Edge3"]
    (edge length), ["Vertex0", "Vertex5"] (distance between points),
    ["Edge1", "Edge4"] (between parallel edges, or angle). A distance between two circles
    is measured between the centres (centre distance). Diameter on a threaded hole writes the
    designation (e.g. M8) and draws the 3/4 arc at the nominal diameter.
    Views move if the dimensions need more room, at unchanged scale; if
    they do not fit, layout_warning is returned.
    Returns the measured value (mm or degrees): check it against the expected value."""
    return _out(_call("add_dimension", view, type, refs, label))


@mcp.tool()
def auto_dimension(view: str, arcs: bool = False, include_concentric: bool = False) -> str:
    """Automatic dimensions: horizontal and vertical overall sizes, one diameter for each
    hole size (with the number of equal holes); threaded holes (Hole feature)
    are dimensioned with the designation (4× M8, M10×1 for fine pitch) and the
    3/4 arc at the nominal diameter; for blind holes the depth is not dimensioned
    (warnings). Of concentric circles only the smallest (the hole) is dimensioned: the
    rings of chamfers, countersinks and counterbores are listed in
    concentric_not_dimensioned (include_concentric=true to dimension them).
    With arcs=true also one radius for each fillet size. The scale does not change:
    if the dimensions do not fit, layout_warning is returned."""
    return _out(_call("auto_dimension", view, arcs, include_concentric))


@mcp.tool()
def add_section(view: str, direction: str = "right", origin: list[float] | None = None,
                label: str = "A") -> str:
    """Section of a view. The cutting plane passes through origin (model
    coordinates in mm; default the centre of the solid) and is perpendicular to the view's
    horizontal axis (direction right/left) or vertical axis (up/down); direction
    is the viewing direction. The section is placed next to the view and the
    drawing re-laid out (the scale may change)."""
    return _out(_call("add_section", view, direction, origin, label))


@mcp.tool()
def drawing_layout(page: str, scale: str | None = None) -> str:
    """Without scale: frame of each view and problems (views outside the usable area,
    overlapping or too close; dimension labels outside the area, on top of another view
    or overlapping each other). With scale ("auto" or "1:2"):
    re-lays out the drawing at that scale and updates the title block."""
    return _out(_call("drawing_layout", page, scale))


@mcp.tool()
def move_dimension(dimension: str, dx: float = 0.0, dy: float = 0.0) -> str:
    """Moves a dimension's label by dx, dy mm on the page (y pointing up)."""
    return _out(_call("move_dimension", dimension, dx, dy))


@mcp.tool()
def export_drawing(page: str, path: str, overwrite: bool = False) -> str:
    """Exports the drawing to PDF (.pdf), SVG (.svg) or DXF (.dxf) according to the extension.
    path relative to the working folder; does not overwrite without overwrite=true."""
    return _out(_call("export_drawing", page, path, overwrite))


# ------------------------------------------------------------ robustness (0.6.2)

@mcp.tool()
def status(ticket: int | None = None, wait_s: float = 25.0) -> str:
    """State of FreeCAD and the addon, without going through the queue: version, whether the GUI
    responds, operation in progress and for how long, queued calls, last 10 calls
    with their duration. If FreeCAD is running a long computation it may not respond:
    the 'freecad' field says so.
    ticket: result of an operation that had responded 'running'; waits up to
    wait_s seconds (at most 25) for it to finish. If it is still running call it again: do not
    repeat the operation."""
    res = {"ok": True, "server": VERSION}
    if ticket is not None:
        with _tickets_lock:
            entry = _tickets.get(int(ticket))
        if entry is None:
            res["ticket"] = {"ticket": ticket, "state": "sconosciuto",
                             "note": "numero sbagliato, oppure risultato gia' letto"}
        else:
            name, fut, t0 = entry
            wait = max(0.0, min(float(wait_s), TICKET_WAIT_S))
            try:
                result = fut.result(timeout=wait)
                with _tickets_lock:
                    _tickets.pop(int(ticket), None)
                res["ticket"] = {"ticket": ticket, "name": name, "state": "finita",
                                 "elapsed_s": round(time.time() - t0 + RESPOND_S, 1),
                                 "result": result}
            except concurrent.futures.TimeoutError:
                res["ticket"] = {"ticket": ticket, "name": name, "state": "in corso",
                                 "elapsed_s": round(time.time() - t0 + RESPOND_S, 1),
                                 "note": "ancora in esecuzione: richiama status con lo stesso ticket"}
    addon = _call("status", None, 0, timeout=5.0)
    if isinstance(addon, dict) and addon.get("busy"):
        res["freecad"] = ("non risponde: sta eseguendo un calcolo lungo (per esempio il "
                          "ricalcolo di viste con molte quote)")
    else:
        res["freecad"] = addon
    return _out(res)


@mcp.tool()
def reload_addon() -> str:
    """Reloads the addon in FreeCAD (operations, drawings, panel) after an
    update, without closing FreeCAD or the documents. Refused if FreeCAD
    is doing something else. The plan and step rollback stay valid.
    If after the reload the addon version differs from the server's,
    the Claude app must be restarted (Quit) to load the new server."""
    res = _call("reload_addon")
    if isinstance(res, dict) and res.get("ok"):
        res["server"] = VERSION
        if res.get("new_version") != VERSION:
            res["warning_server"] = (
                f"addon {res.get('new_version')} e server {VERSION} diversi: chiudi l'app "
                "Claude con Quit, riaprila e usa una chat nuova")
    return _out(res)


@mcp.tool()
def delete_drawing(page: str) -> str:
    """Deletes a TechDraw drawing: page, views, sections, dimensions and frame.
    The 3D model is not touched. Can be undone. Ask for confirmation first."""
    return _out(_call("delete_drawing", page))


@mcp.tool()
def rename_object(object: str, label: str) -> str:
    """Changes the name shown in the tree (Label) of a feature, sketch, Body or
    plane. The internal name does not change: references and expressions stay valid.
    Use it when a feature, after changes, describes something else."""
    return _out(_call("rename_object", object, label))


@mcp.tool()
def set_visibility(objects: list[str], visible: bool) -> str:
    """Shows or hides objects: reference planes (to be hidden at the end of the work),
    sketches, bodies. Does not modify the model."""
    return _out(_call("set_visibility", objects, visible))


# ------------------------------------------------------------ assemblies (0.7.0)

@mcp.tool()
def create_assembly(label: str = "Assieme") -> str:
    """Creates an assembly (FreeCAD 1.1 Assembly module) in the active document."""
    return _out(_call("create_assembly", label))


@mcp.tool()
def add_part(body: str, label: str | None = None, assembly: str | None = None) -> str:
    """Inserts a Body into the assembly as a link (the Body stays editable and
    changes are visible in the assembly). The same Body can be inserted more than once
    (labels Name_1, Name_2...). The original Body is hidden. assembly is needed
    only if the document has more than one assembly."""
    return _out(_call("add_part", body, label, assembly))


@mcp.tool()
def ground_part(part: str, assembly: str | None = None) -> str:
    """Grounds a part of the assembly (reference for all the others). At least one
    grounded part is needed. part: the part's label (e.g. Flange_1) or Body name."""
    return _out(_call("ground_part", part, assembly))


@mcp.tool()
def add_joint(type: str, part1: str, ref1: str, part2: str, ref2: str,
              value: float | str | None = None, label: str | None = None,
              assembly: str | None = None) -> str:
    """Joint between two parts of the assembly. type: Fixed, Revolute (hinge: coaxial
    and in contact, free rotation), Cylindrical, Slider, Ball, Distance, Parallel,
    Perpendicular, Angle. ref1/ref2: FaceN, EdgeN or VertexN of the part's Body,
    found with find_faces/find_edges on the Body (for a hole: the circular edge on the
    contact side). value: mm for Distance, degrees for Angle; can be the name of
    a parameter or an expression ("gap", "gap + 2"): the assembly follows the parameter.
    The joint is first tried in a separate FreeCAD: if it crashes the solver or
    conflicts with the others it is refused without touching the document. After
    solving, every joint is verified geometrically (FreeCAD's solver
    sometimes reports an impossible assembly as solved). Distance between two circular edges
    is refused: it can crash FreeCAD 1.1.3."""
    return _out(_call("add_joint", type, part1, ref1, part2, ref2, value, label, assembly))


@mcp.tool()
def solve_assembly(assembly: str | None = None) -> str:
    """Solves the assembly and verifies every joint: violated joints, joints that cannot be
    verified, parts not connected to the grounded part, interferences between parts."""
    return _out(_call("solve_assembly", assembly))


@mcp.tool()
def get_assembly(assembly: str | None = None) -> str:
    """Parts (with position), joints with their verification, free parts,
    interferences. Modifies nothing."""
    return _out(_call("get_assembly", assembly))


@mcp.tool()
def bill_of_materials(assembly: str | None = None) -> str:
    """Bill of materials: for each Body item number, quantity, volume and parts."""
    return _out(_call("bill_of_materials", assembly))


@mcp.tool()
def drive_joint(joint: str, value: float | None = None, start: float | None = None,
                end: float | None = None, steps: int = 12, motion: str | None = None,
                keep: bool | None = None, clearance: bool = False,
                assembly: str | None = None) -> str:
    """Moves a Revolute (degrees), Slider (mm) or Cylindrical (motion "distance" or
    "angle") joint and checks collisions between the moving parts and the others.
    Absolute positions: the current one is in get_assembly (joints[].position).
    - value: brings the joint to that position and keeps it (can be undone);
      keep=false to just try.
    - start, end, steps: travels the range in steps and at the end returns to the start
      (keep=true to stay at end). Reports for each step the new interferences,
      first_collision (step and contact_at refined by bisection) and free_range.
    clearance=true adds the minimum distance at each free step (slower).
    All the parts connected downstream of the joint move together. The limits of
    set_joint_limits are enforced: a position outside the limits is refused.
    With closed chains the position depends on the solver: check reached."""
    return _out(_call("drive_joint", joint, value, start, end, steps, motion, keep, clearance,
                      assembly))


@mcp.tool()
def set_joint_limits(joint: str, min: float | str | None = None, max: float | str | None = None,
                     motion: str | None = None, assembly: str | None = None) -> str:
    """Travel limits of a Revolute (degrees), Slider (mm) or Cylindrical (motion) joint.
    min/max: number, parameter name or expression; None removes that limit.
    They are written into FreeCAD's joint properties and enforced by drive_joint;
    FreeCAD 1.1.3's solver does not apply them when solving the assembly."""
    return _out(_call("set_joint_limits", joint, min, max, motion, assembly))


@mcp.tool()
def create_assembly_drawing(assembly: str | None = None,
                            template: str = "A3_Landscape_ISO5457_minimal",
                            views: list[str] | None = None, scale: str = "auto",
                            projection: str = "First angle", isometric: bool = True,
                            balloons: bool = True, bom: bool = True,
                            materials: dict | None = None, label: str | None = None,
                            exploded: str | None = None, balloon_text: str = "numero",
                            zones: bool = False) -> str:
    """Assembly drawing: views of the assembly (default Front and Top, plus isometric),
    balloons with the item numbers on the isometric and a bill of materials on the page
    (columns Pos., Descrizione, Q.ta', Materiale = item, description, quantity, material)
    next to the title block. materials: {Body name or label: material}. Then use
    set_title_block, screenshot with view="page" and export_drawing as for part drawings.
    The drawing shows the assembly in its current position (drive_joint). Bill of materials
    and balloons do not update by themselves: if the assembly changes, delete_drawing and recreate.
    exploded: exploded view for the isometric ("" = the assembly's only one); the
    orthogonal views stay assembled. balloon_text: numero, nome, numero_nome or etichette
    (number, name, number and name, or the exploded view's labels; non-numeric texts have
    the rectangular frame).
    zones: Zone column in the bill of materials with the sheet zone pointed to by the balloon
    (row letter and column number of the ISO 5457 grid, for example C5)."""
    return _out(_call("create_assembly_drawing", assembly, template, views, scale, projection,
                      isometric, balloons, bom, materials, label, exploded, balloon_text, zones))


@mcp.tool()
def add_gear(teeth: int, module: float, thickness_mm: float, pressure_angle_deg: float = 20.0,
             internal: bool = False, rim_mm: float = 5.0, bore_mm: float | None = None,
             hex_mm: float | None = None, profile_shift: float = 0.0,
             helix_angle_deg: float = 0.0, herringbone: bool = False, left_handed: bool = False,
             label: str | None = None, body: str | None = None) -> str:
    """Involute gear with the Part Design gear (no external addon), in
    an EMPTY Body (create_body first), centred on the Body's origin, Z axis, from z=0 to
    thickness_mm. Reports measured pitch (m*z), tip and root diameters.
    internal=true: internal ring gear with a rim_mm ring. bore_mm: round bore;
    hex_mm: hexagonal bore (across flats). profile_shift: for backlash, negative
    on external gears and positive on ring gears (same absolute value: backlash
    = 2|x| m tan(alpha) per gear). helix_angle_deg: helical teeth; herringbone=true:
    herringbone (self-centring, suitable for print-in-place). Meshing external gears:
    opposite hands (left_handed); gear and internal ring gear: same hand.
    Undercut warning if there are few teeth (at 25 degrees the limit is about 14).
    Ring gears and herringbones take tens of seconds: if the response is running use
    status."""
    return _out(_call("add_gear", teeth, module, thickness_mm, pressure_angle_deg, internal,
                      rim_mm, bore_mm, hex_mm, profile_shift, helix_angle_deg, herringbone,
                      left_handed, label, body))


@mcp.tool()
def gear_pair(gear1: str, gear2: str, angle_deg: float = 0.0, place: bool = True) -> str:
    """Meshing of two add_gear gears (Body, or Link in an assembly).
    place=true: brings gear2 to the centre distance (m(z1+z2)/2, with a ring gear m(z2-z1)/2) in
    direction angle_deg from the centre of gear1 to the centre of gear2 and rotates it to the centre of the
    backlash (the phase is found by measurement on the sections). place=false: checks the
    current positions; for assembly Links it reports rotate_hint (joint and
    position for drive_joint). Reports ratio (z2/z1), speed_ratio, backlash_mm (backlash
    on the pitch circle), flank_clearance_mm (minimum distance between the flanks) and
    solid interferences. With ring gears and herringbones it takes tens of seconds (status)."""
    return _out(_call("gear_pair", gear1, gear2, angle_deg, place))


@mcp.tool()
def couple_joints(driven: str, driver: str, ratio: float | None = None, remove: bool = False,
                  assembly: str | None = None) -> str:
    """Couples two assembly joints (gears, belts, chains): drive_joint on
    driver also moves driven with driven = ratio x driver (joint positions),
    also in chains. ratio=None: computed from the add_gear gears of the two Revolute
    joints, with the right sign for axes and directions. The ratio is applied by
    ClaudeCAD: FreeCAD 1.1.3's solver does not couple mechanical joints.
    First put the gears in phase (gear_pair place=false -> rotate_hint)."""
    return _out(_call("couple_joints", driven, driver, ratio, remove, assembly))


@mcp.tool()
def delete_objects(names: list[str], with_dependents: bool = False, preview: bool = False) -> str:
    """Deletes features, sketches, datum planes, texts, whole Bodies (with all their content)
    or a whole assembly (joints and parts; the Bodies stay and become visible again).
    ALWAYS preview=true first (runs as a trial, reports what disappears, volumes before and
    after, errors, sketches and planes left unused, then rolls back) and ask the user
    for confirmation. If other objects depend on the given ones it refuses and lists them;
    with_dependents=true deletes them together. A feature in the middle of the history is
    removed by reconnecting the next one to the previous one. Refuses: the Parametri sheet
    (delete_parameter), drawings (delete_drawing), assembly joints and parts
    (delete_joints, remove_part), the Body's origin. Can be undone."""
    return _out(_call("delete_objects", names, with_dependents, preview))


@mcp.tool()
def delete_joints(joints: list[str], assembly: str | None = None) -> str:
    """Deletes assembly joints, including groundings (GroundedJoint), by name or
    label. Removes the couple_joints couplings that used them, solves and
    reports the parts left free. Ask for confirmation first. Can be undone."""
    return _out(_call("delete_joints", joints, assembly))


@mcp.tool()
def remove_part(part: str, with_joints: bool = False, assembly: str | None = None) -> str:
    """Removes a part (Link) from the assembly. With joints it refuses and lists them, unless
    with_joints=true (those are deleted too). The Body stays in the document and becomes
    visible again if no other part uses it. Ask for confirmation first. Can be undone."""
    return _out(_call("remove_part", part, with_joints, assembly))


@mcp.tool()
def create_exploded_view(assembly: str | None = None, moves: list[dict] | None = None,
                         auto: dict | None = None, labels: str | dict = "numero",
                         label: str | None = None) -> str:
    """Native FreeCAD exploded view (Assembly workbench, also editable by hand with a
    double-click); the assembly stays assembled. Requires FreeCAD with the graphical interface.
    auto: {"axis": "Z" (or X, Y, -Z..., or [x,y,z]), "gap_mm": 10, "fixed": part}:
    the grounded part (default the one set with ground_part) stays still, the others stack
    along the axis with the gap; copies of the same Body at the same height move
    together. moves (after auto, in order): {"parts": [...], "translate": [x,y,z],
    "rotate": {"axis": "Z", "angle_deg": 30, "center": [x,y,z] (default the centre of the
    parts)}} or {"parts": [...], "radial": factor} (1 = each part moves away
    from the assembly centre by as much as its distance from it). labels: numero, nome,
    numero_nome (number, name, number and name, from the bill of materials), nessuna (none),
    or {part or Body: text}. Reports interferences in the exploded
    configuration, the offset of each part and the exploded bounding box."""
    return _out(_call("create_exploded_view", assembly, moves, auto, labels, label))


@mcp.tool()
def get_exploded_view(view: str | None = None, assembly: str | None = None) -> str:
    """Offsets, labels, interferences and bounding box of an exploded view."""
    return _out(_call("get_exploded_view", view, assembly))


@mcp.tool()
def edit_exploded_view(view: str | None = None, add_moves: list[dict] | None = None,
                       remove_steps: list | None = None, auto: dict | None = None,
                       labels: str | dict | None = None, assembly: str | None = None) -> str:
    """Edits an exploded view. remove_steps: names or numbers (from 1) of the offsets;
    auto: replaces all offsets with the automatic ones; add_moves: appended at
    the end (create_exploded_view format); labels: a mode redoes them all, a
    dictionary changes only the given parts. To delete it: delete_objects."""
    return _out(_call("edit_exploded_view", view, add_moves, remove_steps, auto, labels,
                      assembly))


def main():
    mcp.run()


if __name__ == "__main__":
    main()
