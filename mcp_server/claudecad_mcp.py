"""Server MCP (stdio) che inoltra le chiamate all'addon ClaudeCAD in FreeCAD."""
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


# L'app Claude smette di aspettare uno strumento dopo circa 60 s (non
# configurabile, e oltre i 30 s non e' affidabile). Non basta un limite dentro
# FreeCAD: durante un ricalcolo lungo (per esempio una vista con molte quote)
# FreeCAD esegue codice C++ senza rilasciare il lock di Python, e l'addon non
# puo' rispondere a nulla finche' non ha finito. Per questo il limite sta qui, nel
# server MCP, che e' un processo separato: ogni chiamata parte in un thread; se
# entro RESPOND_S non e' finita, lo strumento risponde subito "running" con un
# ticket e la chiamata prosegue; status(ticket) ne legge il risultato.
import concurrent.futures  # noqa: E402
import itertools  # noqa: E402
import threading  # noqa: E402
import time  # noqa: E402

RESPOND_S = 30.0        # risposta allo strumento entro questo tempo
TICKET_WAIT_S = 25.0    # attesa massima di status(ticket)
DIRECT = ("status", "addon_version", "ping")  # rispondono senza passare dalla coda
_tickets = {}           # ticket -> (nome, future, inizio)
_ticket_ids = itertools.count(1)
_tickets_lock = threading.Lock()


def _submit(fn, *args):
    """Come un ThreadPoolExecutor, ma con thread daemon: una chiamata rimasta appesa
    a FreeCAD non impedisce la chiusura del server MCP."""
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
    """Versione dell'addon caricato. Dalla 0.6.2 risponde senza passare dalla coda;
    con addon precedenti si usa version() (in coda)."""
    try:
        return _rpc("addon_version").addon_version()
    except xmlrpc.client.Fault:
        try:
            return _rpc("version", 30.0).version().get("addon")
        except xmlrpc.client.Fault:
            return "precedente alla 0.2.0"


def _check_version():
    """Prima di ogni chiamata (costa un'andata e ritorno locale): l'addon puo' essere
    stato ricaricato dal pannello con una versione diversa. None se va bene o se
    FreeCAD e' troppo occupato per rispondere (la chiamata andra' comunque in coda)."""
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
    """Esegue fn traducendo gli errori di comunicazione in risultati."""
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


# ------------------------------------------------------------ stato

@mcp.tool()
def version() -> str:
    """Versioni di server MCP, addon e FreeCAD; cartella di lavoro dove si puo'
    salvare/esportare. Le versioni di server e addon devono coincidere."""
    res = _call("version")
    if isinstance(res, dict):
        res["server"] = VERSION
        if res.get("addon") and res["addon"] != VERSION:
            res["warning"] = ("server e addon hanno versioni diverse: vedi il messaggio di errore "
                              "degli altri strumenti" + (". " + res["warning"] if res.get("warning") else ""))
    return _out(res)


@mcp.tool()
def get_state() -> str:
    """Albero del documento attivo: body, feature con parametri (tipo, lunghezza,
    SideType, Reversed), sketch con DoF e quote nominate, piani datum, volumi,
    file associato e modifiche non salvate."""
    return _out(_call("get_state"))


@mcp.tool()
def new_document(name: str = "Claude") -> str:
    """Crea un nuovo documento FreeCAD e lo rende attivo."""
    return _out(_call("new_document", name))


@mcp.tool()
def create_body(label: str = "Body") -> str:
    """Crea un PartDesign Body nel documento attivo."""
    return _out(_call("create_body", label))


@mcp.tool()
def create_datum_plane(body: str, base: str = "XY_Plane", offset_mm: float = 0.0,
                       rot_x_deg: float = 0.0, rot_y_deg: float = 0.0,
                       label: str | None = None) -> str:
    """Crea un piano datum nel body. base: XY_Plane, XZ_Plane, YZ_Plane o un altro
    piano datum. offset_mm lungo la normale della base; rotazioni attorno agli assi
    locali X e Y della base. Usalo come appoggio per gli sketch."""
    return _out(_call("create_datum_plane", body, base, offset_mm, rot_x_deg, rot_y_deg, label))


# ------------------------------------------------------------ sketch

@mcp.tool()
def create_sketch(body: str, plane: str = "XY_Plane", offset_mm: float = 0.0,
                  label: str | None = None) -> str:
    """Crea uno sketch nel body. plane: XY_Plane, XZ_Plane, YZ_Plane o il nome
    di un piano datum. offset_mm sposta lo sketch lungo la normale del piano."""
    return _out(_call("create_sketch", body, plane, offset_mm, label))


@mcp.tool()
def add_geometry(sketch: str, items: list[dict]) -> str:
    """Aggiunge geometria (coordinate in mm nel piano dello sketch).
    Elementi:
      {"type":"line","p1":[x,y],"p2":[x,y]}
      {"type":"circle","center":[x,y],"r":R}
      {"type":"arc","center":[x,y],"r":R,"start_deg":a,"end_deg":b}
      {"type":"point","p":[x,y]}
    Chiave opzionale "construction": true. Restituisce id e stato del solver."""
    return _out(_call("add_geometry", sketch, items))


@mcp.tool()
def add_constraints(sketch: str, items: list[dict]) -> str:
    """Aggiunge vincoli. Ogni elemento: {"type": str, "args": [int...],
    "value": float|null, "name": str|null}. Gli args seguono Sketcher.Constraint:
    geoId e posId (1=inizio, 2=fine, 3=centro). geoId -1 = asse orizzontale
    (con posId 1 = origine), -2 = asse verticale. Distanze in mm, Angle in gradi.
    Esempi: {"type":"Coincident","args":[0,2,1,1]},
            {"type":"Horizontal","args":[0]},
            {"type":"DistanceX","args":[0,1,0,2],"value":40,"name":"larghezza"},
            {"type":"Radius","args":[4],"value":3,"name":"r_foro"}."""
    return _out(_call("add_constraints", sketch, items))


@mcp.tool()
def set_datum(sketch: str, constraint: str, value: float, allow_errors: bool = False) -> str:
    """Cambia il valore di un vincolo dimensionale, per nome (es. "larghezza")
    o per indice ("3"). mm per le distanze, gradi per Angle.
    Se la modifica rende non valido il modello viene annullata (rolled_back);
    allow_errors=true la mantiene (stato intermedio voluto)."""
    return _out(_call("set_datum", sketch, constraint, value, allow_errors))


@mcp.tool()
def delete_constraints(sketch: str, constraints: list[str]) -> str:
    """Elimina vincoli per nome o indice. Dopo l'eliminazione gli indici cambiano:
    rileggi quelli nello stato restituito."""
    return _out(_call("delete_constraints", sketch, constraints))


@mcp.tool()
def delete_geometry(sketch: str, ids: list[int]) -> str:
    """Elimina geometrie per indice. FreeCAD elimina anche i vincoli che le usano;
    gli indici rimasti cambiano: rileggi lo stato restituito."""
    return _out(_call("delete_geometry", sketch, ids))


@mcp.tool()
def sketch_status(sketch: str) -> str:
    """Stato del solver: DoF, vincoli in conflitto/ridondanti/malformati, vertici
    aperti, geometria con coordinate, vincoli con nomi e valori, quote nominate."""
    return _out(_call("sketch_status", sketch))


# ------------------------------------------------------------ feature

@mcp.tool()
def pad(sketch: str, length_mm: float, symmetric: bool = False,
        reversed: bool = False, label: str | None = None) -> str:
    """Estrude lo sketch (PartDesign Pad). symmetric: meta' lunghezza per lato."""
    return _out(_call("pad", sketch, length_mm, symmetric, reversed, label))


@mcp.tool()
def pocket(sketch: str, length_mm: float | None = None, mode: str = "length",
           symmetric: bool = False, reversed: bool = False,
           label: str | None = None) -> str:
    """Asporta materiale (PartDesign Pocket). mode: "length" (serve length_mm)
    o "through_all" (passante). Asporta nel verso opposto alla normale dello
    sketch: usa reversed=true se il materiale e' dall'altra parte, oppure
    symmetric=true per entrambi i versi."""
    return _out(_call("pocket", sketch, length_mm, mode, symmetric, reversed, label))


@mcp.tool()
def edit_feature(feature: str, length_mm: float | None = None, mode: str | None = None,
                 symmetric: bool | None = None, reversed: bool | None = None,
                 allow_errors: bool = False) -> str:
    """Modifica un Pad o Pocket esistente; i parametri omessi restano invariati.
    Restituisce i parametri prima e dopo. Se la modifica rende non valido il
    modello viene annullata; allow_errors=true la mantiene."""
    return _out(_call("edit_feature", feature, length_mm, mode, symmetric, reversed,
                      allow_errors))


@mcp.tool()
def recompute() -> str:
    """Ricalcola il documento e restituisce le feature in errore con il messaggio."""
    return _out(_call("recompute"))


@mcp.tool()
def undo(steps: int = 1) -> str:
    """Annulla gli ultimi passi. Ogni operazione di Claude e' una sola transazione."""
    return _out(_call("undo", steps))


# ------------------------------------------------------------ file

@mcp.tool()
def save_document(path: str | None = None, overwrite: bool = False) -> str:
    """Salva il documento (.FCStd). path relativo alla cartella di lavoro
    (es. "staffe/staffa_L.FCStd"); senza path salva sul file gia' associato.
    Non sovrascrive file esistenti senza overwrite=true."""
    return _out(_call("save_document", path, overwrite))


@mcp.tool()
def export(path: str, objects: list[str] | None = None, overwrite: bool = False,
           stl_tolerance_mm: float = 0.05) -> str:
    """Esporta in STEP (.step/.stp) o STL (.stl) secondo l'estensione. path relativo
    alla cartella di lavoro. Di default esporta tutti i Body. Non sovrascrive file
    esistenti senza overwrite=true."""
    return _out(_call("export", path, objects, overwrite, stl_tolerance_mm))


@mcp.tool()
def screenshot(view: str = "isometric", target: str | None = None,
               width: int = 800, height: int = 600, exploded: str | None = None,
               labels: bool = True):
    """Immagine della vista 3D. view: isometric, front, top, right, sketch
    (per 'sketch' indicare target = nome dello sketch), page (immagine di una tavola
    TechDraw: target = nome della pagina; conta solo width).
    exploded: nome di una vista esplosa ("" = l'unica dell'assieme): l'assieme viene
    esploso solo per la foto, con linee di esplosione ed etichette (labels=false per
    toglierle), e rimontato; nessuna modifica al documento."""
    res = _call("screenshot", view, target, width, height, exploded, labels)
    if not res.get("ok"):
        return _out(res)
    return Image(data=base64.b64decode(res["png_base64"]), format="png")


# ------------------------------------------------------------ parametri

@mcp.tool()
def set_parameter(name: str, value: float, unit: str = "mm",
                  description: str | None = None, allow_errors: bool = False) -> str:
    """Crea o aggiorna un parametro nel foglio Parametri e ricalcola il modello.
    unit: "mm", "deg" o "" (numero puro). Restituisce valore precedente e nuovo,
    quote che lo usano, errori e volumi aggiornati. E' il modo per cambiare una
    quota collegata. Se il nuovo valore rende non valido il modello la modifica
    viene annullata (rolled_back, con errori e causa probabile); allow_errors=true
    la mantiene, per esempio quando due parametri vanno cambiati in sequenza."""
    return _out(_call("set_parameter", name, value, unit, description, allow_errors))


@mcp.tool()
def get_parameters() -> str:
    """Elenco dei parametri: nome, valore, unita', descrizione e quote che li usano;
    unused = parametri che non comandano piu' nulla."""
    return _out(_call("get_parameters"))


@mcp.tool()
def try_parameters(values: dict, body: str | None = None) -> str:
    """Prova senza modificare il modello: imposta i parametri ({"lunghezza": 140,
    "larghezza": 100}; unita' quelle del foglio), ricalcola, misura e annulla sempre.
    Per ogni Body: volume, ingombro e fori (centro, diametro, distanza del centro dai
    lati dell'ingombro: edge_distance x-/x+/y-/y+, min_edge_distance), prima (before) e
    durante la prova (trial); errori e causa probabile se la modifica rompe il modello.
    Usalo per verificare i requisiti dopo averli collegati ai parametri."""
    return _out(_call("try_parameters", values, body))


@mcp.tool()
def link_to_parameter(object: str, target: str, expression: str) -> str:
    """Collega una quota a un parametro. object: sketch o feature. target: nome
    (o indice) del vincolo dimensionale dello sketch, oppure proprieta' della
    feature (es. "Length"). expression: nome di parametro ("spessore") o
    espressione ("larghezza / 2", "spessore * 2 + 1 mm"); i nomi dei parametri
    vengono prefissati con "Parametri." automaticamente. Somme e differenze con
    lunghezze richiedono l'unita' ("lunghezza/2 - 10 mm"). Se la quota era gia'
    collegata, now_unused elenca i parametri che non comandano piu' nulla."""
    return _out(_call("link_to_parameter", object, target, expression))


@mcp.tool()
def unlink_parameter(object: str, target: str) -> str:
    """Rimuove il collegamento di una quota a un parametro; la quota resta al valore attuale."""
    return _out(_call("unlink_parameter", object, target))


@mcp.tool()
def delete_parameter(name: str, force: bool = False) -> str:
    """Elimina un parametro. Se e' usato viene rifiutato, salvo force=true che prima
    scollega le quote (che mantengono il valore). Chiedi conferma all'utente prima di force."""
    return _out(_call("delete_parameter", name, force))


@mcp.tool()
def promote_to_parameters(sketch: str, names: list[str] | None = None) -> str:
    """Per ogni quota nominata dello sketch (o solo quelle in names) crea un parametro
    con lo stesso nome e il valore attuale, e la collega. Se un parametro con quel
    nome esiste gia' con valore diverso, la quota viene saltata e segnalata."""
    return _out(_call("promote_to_parameters", sketch, names))


# ------------------------------------------------------------ rivoluzioni

@mcp.tool()
def revolve(sketch: str, axis: str = "sketch_v", angle_deg: float = 360.0,
            symmetric: bool = False, reversed: bool = False, label: str | None = None) -> str:
    """Solido di rivoluzione dello sketch (pezzi torniti). axis: "sketch_v" o
    "sketch_h" (assi dello sketch) oppure "X", "Y", "Z" (assi del Body).
    Il profilo non deve attraversare l'asse."""
    return _out(_call("revolve", sketch, axis, angle_deg, symmetric, reversed, label))


@mcp.tool()
def groove(sketch: str, axis: str = "sketch_v", angle_deg: float = 360.0,
           symmetric: bool = False, reversed: bool = False, label: str | None = None) -> str:
    """Asportazione di rivoluzione (gole, scanalature). Assi come revolve."""
    return _out(_call("groove", sketch, axis, angle_deg, symmetric, reversed, label))


# ------------------------------------------------------------ spigoli

@mcp.tool()
def find_edges(where: dict | None = None, body: str | None = None) -> str:
    """Spigoli del solido corrente con nome (EdgeN), tipo, lunghezza, estremi o
    centro/raggio, direzione, bounding box. Filtri in where (tutti opzionali):
      "type": "line" | "circle" | "ellipse" | "bspline" | "other"
      "parallel_to": "x" | "y" | "z"  (solo linee, per direzione)
      "axis": "x" | "y" | "z"  (solo cerchi, per asse del cerchio)
      "x" / "y" / "z": valore  -> spigolo interamente a quella coordinata
      "x_min", "x_max", ... -> spigolo dentro i limiti
      "radius", "length", "tolerance" (default 0.001)
    Esempi: {"parallel_to": "z"} spigoli verticali; {"type": "line", "z": 6} spigoli
    dritti della faccia a z=6. body serve solo se il documento ha piu' Body.
    Usalo sempre prima di fillet e chamfer: i nomi EdgeN cambiano dopo ogni feature."""
    return _out(_call("find_edges", where, body))


@mcp.tool()
def fillet(edges: list[str], radius_mm: float, label: str | None = None,
           body: str | None = None) -> str:
    """Raccordo sugli spigoli indicati (nomi da find_edges)."""
    return _out(_call("fillet", edges, radius_mm, label, body))


@mcp.tool()
def chamfer(edges: list[str], size_mm: float, size2_mm: float | None = None,
            angle_deg: float | None = None, label: str | None = None,
            body: str | None = None) -> str:
    """Smusso sugli spigoli indicati (nomi da find_edges): a distanza uguale (solo
    size_mm), a due distanze (size2_mm) o a distanza e angolo (angle_deg)."""
    return _out(_call("chamfer", edges, size_mm, size2_mm, angle_deg, label, body))


# ------------------------------------------------------------ feature avanzate (0.9.0)

@mcp.tool()
def thickness(faces: list[str], thickness_mm: float, inward: bool = True, join: str = "arc",
              label: str | None = None, body: str | None = None) -> str:
    """Svuotamento (guscio): rimuove le facce indicate (aperture, nomi da find_faces,
    es. la faccia superiore con normal "+z") e lascia pareti di spessore thickness_mm.
    inward=true (default): verso l'interno, l'ingombro non cambia; false: verso
    l'esterno. join: "arc" (spigoli esterni raccordati) o "intersection" (vivi).
    Se lo spessore e' incompatibile la feature fallisce e viene annullata."""
    return _out(_call("thickness", faces, thickness_mm, inward, join, label, body))


@mcp.tool()
def draft(faces: list[str], angle_deg: float, neutral: str = "XY_Plane", reversed: bool = False,
          label: str | None = None, body: str | None = None) -> str:
    """Sformo: inclina le facce indicate (nomi da find_faces) di angle_deg rispetto al
    piano neutro, che resta invariato. neutral: XY_Plane, XZ_Plane, YZ_Plane, un piano
    datum o una faccia FaceN del solido (es. il fondo). Angolo positivo: le facce si
    stringono allontanandosi dal piano neutro; reversed=true: si allargano."""
    return _out(_call("draft", faces, angle_deg, neutral, reversed, label, body))


@mcp.tool()
def loft(sections: list[str], ruled: bool = False, closed: bool = False,
         subtractive: bool = False, label: str | None = None) -> str:
    """Loft tra profili chiusi (almeno 2 sketch dello stesso Body, nell'ordine), di
    solito su piani paralleli a quote diverse (create_sketch con offset_mm o piani
    datum). ruled=true: superfici rigate tra profili consecutivi. subtractive=true:
    asporta materiale. Gli sketch vengono nascosti."""
    return _out(_call("loft", sections, ruled, closed, subtractive, label))


@mcp.tool()
def sweep(profile: str, path: str, path_edges: list[str] | None = None, mode: str = "standard",
          transition: str = "transformed", subtractive: bool = False,
          label: str | None = None) -> str:
    """Sweep (Pipe): fa scorrere il profilo chiuso lungo un percorso continuo.
    profile: sketch del profilo, all'inizio del percorso e perpendicolare a esso.
    path: sketch del percorso (tutti i suoi spigoli, o solo path_edges ["Edge1", ...]).
    mode: "standard", "frenet" (percorsi elicoidali) o "fixed". transition (tratti non
    tangenti): "transformed", "right" o "round". subtractive=true: asporta."""
    return _out(_call("sweep", profile, path, path_edges, mode, transition, subtractive, label))


@mcp.tool()
def helix(profile: str, axis: str = "sketch_v", pitch_mm: float | None = None,
          height_mm: float | None = None, turns: float | None = None,
          left_handed: bool = False, subtractive: bool = False,
          label: str | None = None) -> str:
    """Elica (molle, spirali, scanalature elicoidali): il profilo chiuso ruota e sale
    attorno all'asse. axis: sketch_v, sketch_h (assi dello sketch del profilo), X, Y, Z.
    Indica esattamente due tra pitch_mm, height_mm e turns. Il passo deve superare
    l'ingombro del profilo lungo l'asse (altrimenti rifiutata: spire compenetrate).
    Per filettature normalizzate usa hole con thread."""
    return _out(_call("helix", profile, axis, pitch_mm, height_mm, turns, left_handed,
                      subtractive, label))


# ------------------------------------------------------------ testo sul 3D (0.9.1)

@mcp.tool()
def add_text(text: str, plane: str = "XY_Plane", x: float = 0.0, y: float = 0.0,
             offset_mm: float = 0.0, size_mm: float = 5.0, depth_mm: float = 1.0,
             mode: str = "emboss", align: str = "center", valign: str = "middle",
             angle_deg: float = 0.0, mirror: bool = False, tracking_mm: float = 0.0,
             font: str | None = None, label: str | None = None, body: str | None = None) -> str:
    """Testo in rilievo (mode "emboss", Pad) o inciso ("engrave", Pocket) su una faccia
    piana, tramite ShapeString. plane: XY_Plane, XZ_Plane, YZ_Plane o un piano datum
    (non una faccia). x, y: punto del testo nel piano, allineato con align (left,
    center, right) e valign (bottom, middle, top); offset_mm: quota della faccia lungo
    la normale del piano (es. 5 per la faccia superiore di una piastra spessa 5).
    size_mm: altezza dei caratteri; depth_mm: altezza del rilievo o profondita'.
    Il testo si legge guardando il piano dal lato della sua normale; per una faccia
    rivolta dall'altra parte (es. il fondo del pezzo) usa mirror=true. font: None =
    osifont incluso in FreeCAD, oppure percorso o nome di un font installato (arial).
    Rifiutato se non aggiunge o non toglie materiale; warning se esce dal pezzo.
    Restituisce larghezza e altezza reali del testo. Solo superfici piane."""
    return _out(_call("add_text", text, plane, x, y, offset_mm, size_mm, depth_mm, mode,
                      align, valign, angle_deg, mirror, tracking_mm, font, label, body))


@mcp.tool()
def edit_text(feature: str, text: str | None = None, size_mm: float | None = None,
              depth_mm: float | None = None, x: float | None = None, y: float | None = None,
              offset_mm: float | None = None, angle_deg: float | None = None,
              font: str | None = None) -> str:
    """Modifica un testo creato con add_text (feature = il suo Pad/Pocket o il suo
    ShapeString): testo, altezza, profondita', posizione, rotazione, font. Altezza
    (ShapeString.Size) e profondita' (Length) collegate ai parametri si cambiano con
    set_parameter."""
    return _out(_call("edit_text", feature, text, size_mm, depth_mm, x, y, offset_mm,
                      angle_deg, font))

@mcp.tool()
def import_dxf(path: str, plane: str = "XY_Plane", x: float = 0.0, y: float = 0.0,
               offset_mm: float = 0.0, depth_mm: float = 1.0, mode: str = "emboss",
               align: str = "center", valign: str = "middle", scale: float = 1.0,
               width_mm: float | None = None, angle_deg: float = 0.0, mirror: bool = False,
               label: str | None = None, body: str | None = None) -> str:
    """Importa i contorni chiusi di un DXF (es. testo convertito in tracciati o un logo
    esportati da Inkscape, R12 o R14) in uno sketch e li mette in rilievo (mode
    "emboss", Pad) o incisi ("engrave", Pocket) su un piano d'origine o datum, come
    add_text. path: assoluto o relativo alla cartella di lavoro (solo lettura).
    Il disegno e' allineato con align/valign al punto x, y del piano; scale lo scala,
    oppure width_mm ne fissa la larghezza. offset_mm: quota della faccia; mirror=true
    per una faccia rivolta dall'altra parte. I tracciati aperti vengono scartati (solo
    i contorni chiusi diventano solidi; i fori interni, es. nelle lettere, restano fori).
    Restituisce contorni, tracciati scartati, scala e ingombro reale."""
    return _out(_call("import_dxf", path, plane, x, y, offset_mm, depth_mm, mode, align,
                      valign, scale, width_mm, angle_deg, mirror, label, body))


# ------------------------------------------------------------ fori

@mcp.tool()
def hole(sketch: str, diameter_mm: float | None = None, thread: str | None = None,
         depth_mm: float | None = None, through_all: bool = False, cut: str | None = None,
         cut_diameter_mm: float | None = None, cut_depth_mm: float | None = None,
         countersink_angle_deg: float | None = None, reversed: bool = False,
         label: str | None = None) -> str:
    """Foro PartDesign su ogni cerchio dello sketch (il centro conta, il raggio no).
    Indica diameter_mm oppure thread ISO con passo (es. "M6x1.0", "M8x1.25"): il filetto
    non e' modellato, il foro e' al diametro di preforatura. Profondita': depth_mm oppure
    through_all. cut: "counterbore" (lamatura: cut_diameter_mm e cut_depth_mm) o
    "countersink" (svasatura: cut_diameter_mm, countersink_angle_deg opzionale).
    Fora nel verso opposto alla normale dello sketch; reversed lo inverte."""
    return _out(_call("hole", sketch, diameter_mm, thread, depth_mm, through_all, cut,
                      cut_diameter_mm, cut_depth_mm, countersink_angle_deg, reversed, label))


# ------------------------------------------------------------ pattern

@mcp.tool()
def linear_pattern(features: list[str], direction: str, count: int,
                   length_mm: float | None = None, spacing_mm: float | None = None,
                   direction2: str | None = None, count2: int = 1,
                   length2_mm: float | None = None, spacing2_mm: float | None = None,
                   label: str | None = None) -> str:
    """Ripete le feature in linea. direction: "X", "Y", "Z" o "sketch_h"/"sketch_v"
    (assi dello sketch della prima feature). count: numero totale di copie, originale
    compreso. Indica length_mm (distanza tra prima e ultima copia) oppure spacing_mm
    (passo). Seconda direzione opzionale con direction2, count2, length2_mm/spacing2_mm."""
    return _out(_call("linear_pattern", features, direction, count, length_mm, spacing_mm,
                      direction2, count2, length2_mm, spacing2_mm, label))


@mcp.tool()
def polar_pattern(features: list[str], axis: str, count: int, angle_deg: float = 360.0,
                  label: str | None = None) -> str:
    """Ripete le feature attorno a un asse ("X", "Y", "Z", "sketch_h", "sketch_v").
    count copie, originale compreso, distribuite su angle_deg (360 = giro completo)."""
    return _out(_call("polar_pattern", features, axis, count, angle_deg, label))


@mcp.tool()
def mirror(features: list[str], plane: str, label: str | None = None) -> str:
    """Specchia le feature rispetto a "XY", "XZ", "YZ" o a un piano datum (per nome)."""
    return _out(_call("mirror", features, plane, label))


# ------------------------------------------------------------ piano

@mcp.tool()
def update_plan(title: str, steps: list[dict], new_phase: bool = False) -> str:
    """Scrive o aggiorna il piano mostrato nel pannello di FreeCAD (salvato nel file).
    steps, nell'ordine: [{"id": "1", "title": "Sketch disco Ø80 su XY"},
    {"id": "1.1", "title": "Pad 10 mm", "parent": "1"}, ...]. I passi gia' avviati,
    eseguiti o in errore devono restare con lo stesso titolo; quelli pianificati si
    possono modificare, riordinare o togliere; se ne possono aggiungere.
    new_phase=true: lavoro nuovo su un documento che ha gia' un piano; il piano attuale
    viene archiviato come fase precedente e i passi ripartono da capo. Se il piano
    attuale e' concluso e i passi nuovi non lo conservano, la fase nuova si apre da
    sola (risposta: new_phase). I passi delle fasi precedenti non si annullano con
    rollback_to_step: usa undo o modifiche mirate."""
    return _out(_call("update_plan", title, steps, bool(new_phase)))


@mcp.tool()
def set_step_status(id: str, status: str, objects: list[str] | None = None,
                    note: str | None = None) -> str:
    """Stato di un passo: planned, in_progress, done, error, skipped. Metti
    in_progress PRIMA di eseguire il passo (e' il punto da cui si potra' annullare);
    a fine passo done con objects = nomi degli oggetti creati, oppure error con note."""
    return _out(_call("set_step_status", id, status, objects, note))


@mcp.tool()
def get_plan(log_limit: int = 20) -> str:
    """Piano corrente (con fase) con stati, oggetti collegati e oggetti non piu'
    presenti; fasi precedenti; ultime log_limit operazioni registrate nella fase
    corrente (esito: ok, annullata, errore) e quante sono fuori dai passi del piano.
    Chiamalo per primo quando riprendi un documento esistente."""
    return _out(_call("get_plan", int(log_limit)))


@mcp.tool()
def rollback_to_step(id: str, force: bool = False) -> str:
    """Annulla il passo indicato e tutti i successivi, riportando il modello allo stato
    precedente all'avvio del passo; i passi tornano pianificati. Rifiuta se nel
    frattempo ci sono modifiche manuali (force=true per annullarle comunque) o se la
    cronologia di undo non basta. Usalo solo su richiesta dell'utente."""
    return _out(_call("rollback_to_step", id, force))


@mcp.tool()
def restore_rolled_back_steps() -> str:
    """Ripristina (con Ripeti) le operazioni annullate dall'ultimo rollback_to_step e
    rimette passi, stati e oggetti com'erano. Funziona solo subito dopo l'annullamento:
    se nel frattempo il modello o il piano sono cambiati viene rifiutato."""
    return _out(_call("restore_rolled_back_steps"))


# ------------------------------------------------------------ documenti e corpi

@mcp.tool()
def list_documents() -> str:
    """Documenti aperti in FreeCAD: nome, etichetta, file, quale e' attivo, Body, piano."""
    return _out(_call("list_documents"))


@mcp.tool()
def set_active_document(name: str) -> str:
    """Rende attivo un documento aperto (per nome o etichetta). Tutti gli strumenti
    lavorano sul documento attivo."""
    return _out(_call("set_active_document", name))


@mcp.tool()
def set_body_placement(body: str, x_mm: float = 0.0, y_mm: float = 0.0, z_mm: float = 0.0,
                       axis: str = "Z", angle_deg: float = 0.0) -> str:
    """Posizione assoluta di un Body: traslazione e rotazione attorno a X, Y o Z.
    Rifiutata se la posizione e' collegata a parametri (usa set_parameter).
    Per collegarla: link_to_parameter(body, "Placement.Base.x", "interasse");
    target ammessi: Placement.Base.x/y/z, Placement.Rotation.Angle."""
    return _out(_call("set_body_placement", body, x_mm, y_mm, z_mm, axis, angle_deg))


@mcp.tool()
def find_faces(where: dict | None = None, body: str | None = None) -> str:
    """Facce del solido di un Body (coordinate globali) con nome FaceN, tipo, area,
    centro e normale esterna (piane) o asse e raggio (cilindriche). Filtri in where:
      "type": "plane" | "cylinder" | "cone" | "sphere" | "torus" | "bspline" | "other"
      "normal": "z", "-z", "+x", ... (piane, verso esterno)
      "axis": "x" | "y" | "z" (cilindri)
      "x"/"y"/"z": faccia interamente a quella coordinata; "x_min".."z_max"; "radius".
    Esempio: {"type": "plane", "normal": "z", "z": 10} = faccia superiore a z=10."""
    return _out(_call("find_faces", where, body))


@mcp.tool()
def align_bodies(moving_body: str, moving_ref: str, fixed_body: str, fixed_ref: str,
                 offset_mm: float = 0.0, flip: bool = False) -> str:
    """Sposta moving_body allineando un suo riferimento a uno di fixed_body (statico:
    non segue modifiche successive). Riferimenti EdgeN/FaceN da find_edges/find_faces.
    Coppie ammesse:
      cerchio->cerchio: coassiali, centri sovrapposti; offset lungo la normale
      piano->piano: facce a contatto (normali opposte); offset = gioco tra le facce
      cerchio->piano: cerchio appoggiato sulla faccia; offset = distanza
      cilindro->cilindro: coassiali, posizione assiale invariata; offset lungo l'asse
      linea->linea: stessa retta; offset lungo lo spigolo
    flip=true: normali concordi invece che opposte (o verso opposto per assi).
    Restituisce la nuova posizione e l'interferenza con fixed_body."""
    return _out(_call("align_bodies", moving_body, moving_ref, fixed_body, fixed_ref,
                      offset_mm, flip))


@mcp.tool()
def check_interference(body_a: str, body_b: str) -> str:
    """Volume in comune tra due Body (0 se non si compenetrano) e distanza minima."""
    return _out(_call("check_interference", body_a, body_b))


# ------------------------------------------------------------ messe in tavola

@mcp.tool()
def create_drawing(body: str | None = None, template: str = "A4_Landscape_ISO5457_minimal",
                   views: list[str] | None = None, scale: str = "auto",
                   projection: str = "First angle", hidden_lines: bool = True,
                   isometric: bool = False, label: str | None = None) -> str:
    """Crea una tavola TechDraw del Body con un gruppo di viste.
    views: sottoinsieme di Front, Top, Right, Left, Bottom, Rear (Front obbligatoria;
    default Front, Top, Right). projection: "First angle" (europea) o "Third angle".
    scale: "auto" (la piu' grande della serie ISO 5455 che entra) oppure "1:2", "2:1"...
    template: nome di un modello in Templates/ISO (es. A3_Landscape_ISO5457_minimal,
    A4_Portrait_ISO5457_minimal, ..._advanced). Compila titolo (etichetta del Body),
    autore, data, scala. Restituisce pagina, viste (nome, etichetta, riquadro sulla
    pagina in mm), scala, campi del cartiglio e problemi di impaginazione."""
    return _out(_call("create_drawing", body, template, views, scale, projection,
                      hidden_lines, isometric, label))


@mcp.tool()
def set_title_block(page: str, title: str | None = None, author: str | None = None,
                    date: str | None = None, material: str | None = None,
                    drawing_number: str | None = None, revision: str | None = None,
                    approved_by: str | None = None, document_type: str | None = None,
                    tolerances: str | None = None, fields: dict | None = None) -> str:
    """Compila il cartiglio. I nomi di comodo sono tradotti nei campi del modello;
    fields accetta i nomi originali dei campi (es. {"legal_owner_1": "..."}).
    Restituisce tutti i campi disponibili con il loro valore."""
    return _out(_call("set_title_block", page, title, author, date, material,
                      drawing_number, revision, approved_by, document_type, tolerances,
                      fields))


@mcp.tool()
def find_view_edges(view: str, kind: str | None = None, orientation: str | None = None,
                    min_length: float | None = None, radius: float | None = None,
                    include_hidden: bool = False, include_vertices: bool = False) -> str:
    """Spigoli di una vista (EdgeN) con tipo (line, circle, arc), lunghezza, estremi,
    orientamento (horizontal, vertical, oblique), centro e diametro dei cerchi;
    "thread" (es. "M8") per i cerchi che sono fori filettati.
    Coordinate 2D della vista, non in scala, origine al centro della vista, y in
    alto: NON sono coordinate del modello. include_vertices aggiunge i VertexN."""
    return _out(_call("find_view_edges", view, kind, orientation, min_length, radius,
                      include_hidden, include_vertices))


@mcp.tool()
def add_dimension(view: str, type: str, refs: list[str], label: str | None = None) -> str:
    """Aggiunge una quota alla vista. type: Distance, DistanceX, DistanceY, Radius,
    Diameter, Angle. refs: uno o due riferimenti da find_view_edges, es. ["Edge3"]
    (lunghezza dello spigolo), ["Vertex0", "Vertex5"] (distanza tra punti),
    ["Edge1", "Edge4"] (tra spigoli paralleli o angolo). Una distanza tra due cerchi
    e' misurata tra i centri (interasse). Diameter su un foro filettato scrive la
    designazione (es. M8) e disegna l'arco di 3/4 al diametro nominale.
    Le viste si spostano se le quote chiedono piu' spazio, a scala invariata; se
    non entrano viene restituito layout_warning.
    Restituisce il valore misurato (mm o gradi): verificalo con la misura attesa."""
    return _out(_call("add_dimension", view, type, refs, label))


@mcp.tool()
def auto_dimension(view: str, arcs: bool = False, include_concentric: bool = False) -> str:
    """Quote automatiche: ingombri orizzontale e verticale, un diametro per ogni
    misura di foro (con il numero di fori uguali); i fori filettati (feature Hole)
    sono quotati con la designazione (4× M8, M10×1 per il passo fine) e l'arco di
    3/4 al diametro nominale; per i fori ciechi la profondita' non e' quotata
    (warnings). Dei cerchi concentrici quota solo il piu' piccolo (il foro): gli
    anelli di smussi, svasature e lamature sono elencati in
    concentric_not_dimensioned (include_concentric=true per quotarli).
    Con arcs=true anche un raggio per ogni misura di raccordo. La scala non cambia:
    se le quote non entrano viene restituito layout_warning."""
    return _out(_call("auto_dimension", view, arcs, include_concentric))


@mcp.tool()
def add_section(view: str, direction: str = "right", origin: list[float] | None = None,
                label: str = "A") -> str:
    """Sezione di una vista. Il piano di taglio passa per origin (coordinate del
    modello in mm; default il centro del solido) ed e' perpendicolare all'asse
    orizzontale della vista (direction right/left) o verticale (up/down); direction
    e' il verso di osservazione. La sezione viene messa accanto alla vista e la
    tavola reimpaginata (la scala puo' cambiare)."""
    return _out(_call("add_section", view, direction, origin, label))


@mcp.tool()
def drawing_layout(page: str, scale: str | None = None) -> str:
    """Senza scale: riquadro di ogni vista e problemi (viste fuori dall'area utile,
    sovrapposte o troppo vicine; etichette di quote fuori area, sopra un'altra vista
    o sovrapposte tra loro). Con scale ("auto" o "1:2"):
    reimpagina la tavola con quella scala e aggiorna il cartiglio."""
    return _out(_call("drawing_layout", page, scale))


@mcp.tool()
def move_dimension(dimension: str, dx: float = 0.0, dy: float = 0.0) -> str:
    """Sposta l'etichetta di una quota di dx, dy mm sulla pagina (y verso l'alto)."""
    return _out(_call("move_dimension", dimension, dx, dy))


@mcp.tool()
def export_drawing(page: str, path: str, overwrite: bool = False) -> str:
    """Esporta la tavola in PDF (.pdf), SVG (.svg) o DXF (.dxf) secondo l'estensione.
    path relativo alla cartella di lavoro; non sovrascrive senza overwrite=true."""
    return _out(_call("export_drawing", page, path, overwrite))


# ------------------------------------------------------------ robustezza (0.6.2)

@mcp.tool()
def status(ticket: int | None = None, wait_s: float = 25.0) -> str:
    """Stato di FreeCAD e dell'addon, senza passare dalla coda: versione, se la GUI
    risponde, operazione in corso e da quanto, chiamate in coda, ultime 10 chiamate
    con la durata. Se FreeCAD sta eseguendo un calcolo lungo puo' non rispondere:
    lo dice il campo 'freecad'.
    ticket: risultato di un'operazione che aveva risposto 'running'; aspetta fino a
    wait_s secondi (massimo 25) che finisca. Se e' ancora in corso richiamalo: non
    ripetere l'operazione."""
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
    """Ricarica l'addon in FreeCAD (operazioni, tavole, pannello) dopo un
    aggiornamento, senza chiudere FreeCAD ne' i documenti. Rifiutata se FreeCAD
    sta eseguendo altro. Il piano e l'annullamento dei passi restano validi.
    Se dopo la ricarica la versione dell'addon e' diversa da quella del server,
    va riavviata l'app Claude (Quit) per caricare il server nuovo."""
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
    """Elimina una tavola TechDraw: pagina, viste, sezioni, quote e squadratura.
    Il modello 3D non viene toccato. Si annulla con undo. Chiedi conferma prima."""
    return _out(_call("delete_drawing", page))


@mcp.tool()
def rename_object(object: str, label: str) -> str:
    """Cambia il nome mostrato nell'albero (Label) di una feature, sketch, Body o
    piano. Il nome interno non cambia: riferimenti ed espressioni restano validi.
    Usalo quando una feature, dopo le modifiche, descrive altro."""
    return _out(_call("rename_object", object, label))


@mcp.tool()
def set_visibility(objects: list[str], visible: bool) -> str:
    """Mostra o nasconde oggetti: piani di riferimento (da nascondere a fine lavoro),
    sketch, corpi. Non modifica il modello."""
    return _out(_call("set_visibility", objects, visible))


# ------------------------------------------------------------ assiemi (0.7.0)

@mcp.tool()
def create_assembly(label: str = "Assieme") -> str:
    """Crea un assieme (modulo Assembly di FreeCAD 1.1) nel documento attivo."""
    return _out(_call("create_assembly", label))


@mcp.tool()
def add_part(body: str, label: str | None = None, assembly: str | None = None) -> str:
    """Inserisce un Body nell'assieme come collegamento (il Body resta modificabile e
    le modifiche si vedono nell'assieme). Lo stesso Body si puo' inserire piu' volte
    (etichette Nome_1, Nome_2...). Il Body originale viene nascosto. assembly serve
    solo se il documento ha piu' assiemi."""
    return _out(_call("add_part", body, label, assembly))


@mcp.tool()
def ground_part(part: str, assembly: str | None = None) -> str:
    """Fissa un pezzo dell'assieme (riferimento per tutti gli altri). Serve almeno un
    pezzo fisso. part: etichetta del pezzo (es. Flangia_1) o nome del Body."""
    return _out(_call("ground_part", part, assembly))


@mcp.tool()
def add_joint(type: str, part1: str, ref1: str, part2: str, ref2: str,
              value: float | str | None = None, label: str | None = None,
              assembly: str | None = None) -> str:
    """Vincolo tra due pezzi dell'assieme. type: Fixed, Revolute (cerniera: coassiali
    e a contatto, rotazione libera), Cylindrical, Slider, Ball, Distance, Parallel,
    Perpendicular, Angle. ref1/ref2: FaceN, EdgeN o VertexN del Body del pezzo,
    trovati con find_faces/find_edges sul Body (per un foro: lo spigolo circolare sul
    lato di contatto). value: mm per Distance, gradi per Angle; puo' essere il nome di
    un parametro o un'espressione ("gioco", "gioco + 2"): l'assieme segue il parametro.
    Il vincolo viene prima provato in un FreeCAD separato: se fa crashare il solutore o
    va in conflitto con gli altri viene rifiutato senza toccare il documento. Dopo la
    soluzione ogni vincolo e' verificato geometricamente (il solutore di FreeCAD a
    volte dichiara risolto un assieme impossibile). Distance tra due spigoli circolari
    e' rifiutato: puo' far crashare FreeCAD 1.1.3."""
    return _out(_call("add_joint", type, part1, ref1, part2, ref2, value, label, assembly))


@mcp.tool()
def solve_assembly(assembly: str | None = None) -> str:
    """Risolve l'assieme e verifica ogni vincolo: vincoli violati, vincoli non
    verificabili, pezzi non collegati al pezzo fisso, interferenze tra i pezzi."""
    return _out(_call("solve_assembly", assembly))


@mcp.tool()
def get_assembly(assembly: str | None = None) -> str:
    """Pezzi (con posizione), vincoli con la loro verifica, pezzi liberi,
    interferenze. Non modifica nulla."""
    return _out(_call("get_assembly", assembly))


@mcp.tool()
def bill_of_materials(assembly: str | None = None) -> str:
    """Distinta base: per ogni Body numero di posizione, quantita', volume e pezzi."""
    return _out(_call("bill_of_materials", assembly))


@mcp.tool()
def drive_joint(joint: str, value: float | None = None, start: float | None = None,
                end: float | None = None, steps: int = 12, motion: str | None = None,
                keep: bool | None = None, clearance: bool = False,
                assembly: str | None = None) -> str:
    """Muove un vincolo Revolute (gradi), Slider (mm) o Cylindrical (motion "distance" o
    "angle") e controlla le collisioni tra i pezzi che si muovono e gli altri.
    Posizioni assolute: quella attuale e' in get_assembly (joints[].position).
    - value: porta il vincolo a quella posizione e la mantiene (annullabile con undo);
      keep=false per provare soltanto.
    - start, end, steps: percorre l'intervallo a passi e alla fine torna alla partenza
      (keep=true per restare su end). Riporta per ogni passo le interferenze nuove,
      first_collision (passo e contact_at affinato per bisezione) e free_range.
    clearance=true aggiunge la distanza minima a ogni passo libero (piu' lento).
    Si muovono insieme tutti i pezzi collegati a valle del vincolo. I limiti di
    set_joint_limits sono rispettati: una posizione fuori limite e' rifiutata.
    Con catene chiuse la posizione dipende dal solutore: controlla reached."""
    return _out(_call("drive_joint", joint, value, start, end, steps, motion, keep, clearance,
                      assembly))


@mcp.tool()
def set_joint_limits(joint: str, min: float | str | None = None, max: float | str | None = None,
                     motion: str | None = None, assembly: str | None = None) -> str:
    """Limiti di corsa di un vincolo Revolute (gradi), Slider (mm) o Cylindrical (motion).
    min/max: numero, nome di un parametro o espressione; None toglie quel limite.
    Sono scritti nelle proprieta' del vincolo di FreeCAD e rispettati da drive_joint;
    il solutore di FreeCAD 1.1.3 non li applica quando risolve l'assieme."""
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
    """Tavola d'assieme: viste dell'assieme (default Front e Top, piu' isometrica),
    pallini con i numeri di posizione sull'isometrica e distinta base sulla pagina
    (Pos., Descrizione, Q.ta', Materiale) accanto al cartiglio. materials: {nome o
    etichetta del Body: materiale}. Poi usa set_title_block, screenshot con
    view="page" ed export_drawing come per le tavole dei pezzi. La tavola mostra
    l'assieme nella posizione attuale (drive_joint). Distinta e pallini non si
    aggiornano da soli: se l'assieme cambia, delete_drawing e ricrea.
    exploded: vista esplosa per l'isometrica ("" = l'unica dell'assieme); le viste
    ortogonali restano montate. balloon_text: numero, nome, numero_nome o etichette
    (quelle della vista esplosa; i testi non numerici hanno il riquadro rettangolare).
    zones: colonna Zona nella distinta con il riquadro del foglio indicato dal pallino
    (lettera di riga e numero di colonna della griglia ISO 5457, per esempio C5)."""
    return _out(_call("create_assembly_drawing", assembly, template, views, scale, projection,
                      isometric, balloons, bom, materials, label, exploded, balloon_text, zones))


@mcp.tool()
def add_gear(teeth: int, module: float, thickness_mm: float, pressure_angle_deg: float = 20.0,
             internal: bool = False, rim_mm: float = 5.0, bore_mm: float | None = None,
             hex_mm: float | None = None, profile_shift: float = 0.0,
             helix_angle_deg: float = 0.0, herringbone: bool = False, left_handed: bool = False,
             label: str | None = None, body: str | None = None) -> str:
    """Ruota dentata a evolvente con la ruota di Part Design (nessun addon esterno), in
    un Body VUOTO (create_body prima), centrata sull'origine del Body, asse Z, da z=0 a
    thickness_mm. Riporta diametri primitivo (m*z), di testa e di piede misurati.
    internal=true: corona a dentatura interna con anello di rim_mm. bore_mm: foro tondo;
    hex_mm: foro esagonale (misura sui piatti). profile_shift: per il gioco, negativo
    sulle ruote esterne e positivo sulle corone (stesso valore assoluto: gioco
    = 2|x| m tan(alfa) per ruota). helix_angle_deg: denti elicoidali; herringbone=true:
    spina di pesce (si autocentra, adatta alla stampa in un pezzo). Ruote esterne che
    ingranano: versi opposti (left_handed); ruota e corona interna: stesso verso.
    Avviso di sottotaglio se i denti sono pochi (a 25 gradi il limite e' circa 14).
    Corone e spine di pesce richiedono decine di secondi: se la risposta e' running usa
    status."""
    return _out(_call("add_gear", teeth, module, thickness_mm, pressure_angle_deg, internal,
                      rim_mm, bore_mm, hex_mm, profile_shift, helix_angle_deg, herringbone,
                      left_handed, label, body))


@mcp.tool()
def gear_pair(gear1: str, gear2: str, angle_deg: float = 0.0, place: bool = True) -> str:
    """Ingranamento di due ruote di add_gear (Body, o Link in un assieme).
    place=true: porta gear2 all'interasse (m(z1+z2)/2, con corona m(z2-z1)/2) nella
    direzione angle_deg dal centro di gear1 al centro di gear2 e la ruota al centro del
    gioco (la fase e' cercata per misura sulle sezioni). place=false: verifica le
    posizioni attuali; per i Link degli assiemi riporta rotate_hint (vincolo e
    posizione per drive_joint). Riporta ratio (z2/z1), speed_ratio, backlash_mm (gioco
    sul primitivo), flank_clearance_mm (distanza minima tra i fianchi) e interferenze
    del solido. Con corone e spine di pesce richiede decine di secondi (status)."""
    return _out(_call("gear_pair", gear1, gear2, angle_deg, place))


@mcp.tool()
def couple_joints(driven: str, driver: str, ratio: float | None = None, remove: bool = False,
                  assembly: str | None = None) -> str:
    """Accoppia due vincoli dell'assieme (ingranaggi, cinghie, catene): drive_joint su
    driver muove anche driven con driven = ratio x driver (posizioni dei vincoli),
    anche a catena. ratio=None: calcolato dalle ruote di add_gear dei due vincoli
    Revolute, con il segno giusto per assi e versi. Il rapporto e' applicato da
    ClaudeCAD: il solutore di FreeCAD 1.1.3 non accoppia i vincoli meccanici.
    Prima metti le ruote in fase (gear_pair place=false -> rotate_hint)."""
    return _out(_call("couple_joints", driven, driver, ratio, remove, assembly))


@mcp.tool()
def delete_objects(names: list[str], with_dependents: bool = False, preview: bool = False) -> str:
    """Elimina feature, sketch, piani datum, testi, Body interi (con tutto il contenuto)
    o un assieme intero (vincoli e pezzi; i Body restano e tornano visibili).
    SEMPRE prima preview=true (esegue in prova, riporta cosa sparisce, volumi prima e
    dopo, errori, sketch e piani che restano senza uso, poi annulla) e chiedi conferma
    all'utente. Se altri oggetti dipendono da quelli indicati rifiuta e li elenca;
    with_dependents=true li elimina insieme. Una feature in mezzo alla cronologia viene
    tolta ricollegando la successiva alla precedente. Rifiuta: foglio Parametri
    (delete_parameter), tavole (delete_drawing), vincoli e pezzi d'assieme
    (delete_joints, remove_part), origine del Body. Annullabile con undo."""
    return _out(_call("delete_objects", names, with_dependents, preview))


@mcp.tool()
def delete_joints(joints: list[str], assembly: str | None = None) -> str:
    """Elimina vincoli dell'assieme, compresi i fissaggi (GroundedJoint), per nome o
    etichetta. Toglie gli accoppiamenti di couple_joints che li usavano, risolve e
    riporta i pezzi rimasti liberi. Chiedi conferma prima. Annullabile con undo."""
    return _out(_call("delete_joints", joints, assembly))


@mcp.tool()
def remove_part(part: str, with_joints: bool = False, assembly: str | None = None) -> str:
    """Toglie un pezzo (Link) dall'assieme. Con vincoli rifiuta e li elenca, salvo
    with_joints=true (eliminati anche quelli). Il Body resta nel documento e torna
    visibile se nessun altro pezzo lo usa. Chiedi conferma prima. Annullabile con undo."""
    return _out(_call("remove_part", part, with_joints, assembly))


@mcp.tool()
def create_exploded_view(assembly: str | None = None, moves: list[dict] | None = None,
                         auto: dict | None = None, labels: str | dict = "numero",
                         label: str | None = None) -> str:
    """Vista esplosa nativa di FreeCAD (workbench Assembly, modificabile anche a mano con
    doppio clic); l'assieme resta montato. Richiede FreeCAD con interfaccia grafica.
    auto: {"axis": "Z" (o X, Y, -Z..., o [x,y,z]), "gap_mm": 10, "fixed": pezzo}:
    il pezzo fisso (default quello con ground_part) resta fermo, gli altri si impilano
    lungo l'asse con il gioco; le copie dello stesso Body alla stessa quota si muovono
    insieme. moves (dopo auto, in ordine): {"parts": [...], "translate": [x,y,z],
    "rotate": {"axis": "Z", "angle_deg": 30, "center": [x,y,z] (default centro dei
    pezzi)}} oppure {"parts": [...], "radial": fattore} (1 = ogni pezzo si allontana
    dal centro dell'assieme quanto ne dista). labels: numero, nome, numero_nome (dalla
    distinta), nessuna, o {pezzo o Body: testo}. Riporta interferenze nella
    configurazione esplosa, spostamento di ogni pezzo e ingombro esploso."""
    return _out(_call("create_exploded_view", assembly, moves, auto, labels, label))


@mcp.tool()
def get_exploded_view(view: str | None = None, assembly: str | None = None) -> str:
    """Spostamenti, etichette, interferenze e ingombro di una vista esplosa."""
    return _out(_call("get_exploded_view", view, assembly))


@mcp.tool()
def edit_exploded_view(view: str | None = None, add_moves: list[dict] | None = None,
                       remove_steps: list | None = None, auto: dict | None = None,
                       labels: str | dict | None = None, assembly: str | None = None) -> str:
    """Modifica una vista esplosa. remove_steps: nomi o numeri (da 1) degli spostamenti;
    auto: sostituisce tutti gli spostamenti con quelli automatici; add_moves: aggiunti in
    coda (formato di create_exploded_view); labels: un modo le rifa' tutte, un
    dizionario cambia solo i pezzi indicati. Per eliminarla: delete_objects."""
    return _out(_call("edit_exploded_view", view, add_moves, remove_steps, auto, labels,
                      assembly))


def main():
    mcp.run()


if __name__ == "__main__":
    main()
