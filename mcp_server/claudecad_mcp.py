"""Server MCP (stdio) che inoltra le chiamate all'addon ClaudeCAD in FreeCAD."""
import base64
import json
import os
import xmlrpc.client

try:  # SDK MCP 2.x
    from mcp.server.mcpserver import MCPServer as _Server, Image
except ImportError:  # SDK MCP 1.x
    from mcp.server.fastmcp import FastMCP as _Server, Image

VERSION = "0.2.0"
HOST = os.environ.get("CLAUDECAD_HOST", "127.0.0.1")
PORT = int(os.environ.get("CLAUDECAD_PORT", "9877"))

mcp = _Server(
    "claudecad",
    instructions=(
        "Assistente di modellazione FreeCAD 1.1 basato su PartDesign. "
        "Flusso: 1) proponi all'utente un piano (body, sketch, piani di appoggio, "
        "operazioni) e attendi conferma; 2) sketch sui piani di origine del Body o "
        "su piani datum (create_datum_plane), mai su facce di solidi; 3) dopo ogni "
        "modifica di uno sketch leggi lo stato: non creare solidi finche' "
        "fully_constrained non e' true; 4) dai un nome a ogni vincolo dimensionale; "
        "5) per cambiare una misura usa set_datum o edit_feature, non ricreare; "
        "6) dopo ogni feature controlla l'esito e fai uno screenshot. "
        "Pocket asporta nel verso opposto alla normale dello sketch: se il materiale "
        "e' dall'altra parte usa reversed=true, oppure symmetric=true. "
        "save_document ed export scrivono solo nella cartella di lavoro e non "
        "sovrascrivono senza overwrite=true: chiedi all'utente prima di usarlo."
    ),
)


def _rpc():
    return xmlrpc.client.ServerProxy(f"http://{HOST}:{PORT}", allow_none=True)


def _call(name, *args):
    try:
        return getattr(_rpc(), name)(*args)
    except ConnectionRefusedError:
        return {"ok": False, "error": (
            f"FreeCAD non raggiungibile su {HOST}:{PORT}. "
            "Verifica che FreeCAD sia aperto e che la Report view mostri "
            "'ClaudeCAD: RPC avviato'.")}
    except xmlrpc.client.Fault as f:
        return {"ok": False, "error": (
            f"errore RPC su '{name}': {f.faultString}. "
            f"Possibile addon non aggiornato alla versione {VERSION}: riavvia FreeCAD.")}
    except OSError as e:
        return {"ok": False, "error": f"errore di comunicazione con FreeCAD: {e}"}


def _out(res):
    return json.dumps(res, ensure_ascii=False, indent=1)


# ------------------------------------------------------------ stato

@mcp.tool()
def version() -> str:
    """Versione di addon e FreeCAD, cartella di lavoro dove si puo' salvare/esportare."""
    return _out(_call("version"))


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
def set_datum(sketch: str, constraint: str, value: float) -> str:
    """Cambia il valore di un vincolo dimensionale, per nome (es. "larghezza")
    o per indice ("3"). mm per le distanze, gradi per Angle."""
    return _out(_call("set_datum", sketch, constraint, value))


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
                 symmetric: bool | None = None, reversed: bool | None = None) -> str:
    """Modifica un Pad o Pocket esistente; i parametri omessi restano invariati.
    Restituisce i parametri prima e dopo."""
    return _out(_call("edit_feature", feature, length_mm, mode, symmetric, reversed))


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
               width: int = 800, height: int = 600):
    """Immagine della vista 3D. view: isometric, front, top, right, sketch
    (per 'sketch' indicare target = nome dello sketch)."""
    res = _call("screenshot", view, target, width, height)
    if not res.get("ok"):
        return _out(res)
    return Image(data=base64.b64decode(res["png_base64"]), format="png")


def main():
    mcp.run()


if __name__ == "__main__":
    main()
