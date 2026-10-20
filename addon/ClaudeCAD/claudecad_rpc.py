"""Server XML-RPC locale con esecuzione sul thread principale di Qt.

Le richieste arrivano su un thread separato; ogni chiamata viene messa in coda
e eseguita dal thread principale tramite un QTimer, perche' documento e GUI di
FreeCAD non sono thread-safe.
"""
import queue
import threading
import traceback
from xmlrpc.server import SimpleXMLRPCServer

import FreeCAD as App
from PySide import QtCore

HOST = "127.0.0.1"
PORT = 9877
CALL_TIMEOUT_S = 60

_queue = queue.Queue()
_server = None
_thread = None
_timer = None


def _drain():
    """Eseguito sul thread principale: svuota la coda delle chiamate."""
    while True:
        try:
            fn, args, done, box = _queue.get_nowait()
        except queue.Empty:
            return
        try:
            box["result"] = fn(*args)
        except Exception as e:  # l'errore torna al client come dato, non come crash
            box["result"] = {
                "ok": False,
                "error": f"{type(e).__name__}: {e}",
                "trace": traceback.format_exc(limit=5),
            }
        finally:
            done.set()


def _in_main(fn):
    """Avvolge fn: chiamata dal thread RPC, eseguita sul thread principale."""
    def wrapper(*args):
        done = threading.Event()
        box = {}
        _queue.put((fn, args, done, box))
        if not done.wait(CALL_TIMEOUT_S):
            return {"ok": False, "error": f"timeout dopo {CALL_TIMEOUT_S}s"}
        return box["result"]
    wrapper.__name__ = fn.__name__
    return wrapper


def start(host=HOST, port=PORT):
    global _server, _thread, _timer
    if _server is not None:
        App.Console.PrintMessage(f"ClaudeCAD: RPC gia' attivo su {host}:{port}\n")
        return
    import claudecad_ops as ops

    _server = SimpleXMLRPCServer((host, port), allow_none=True, logRequests=False)
    for name in ops.EXPORTED:
        _server.register_function(_in_main(getattr(ops, name)), name)
    _server.register_function(lambda: "pong", "ping")

    _timer = QtCore.QTimer()
    _timer.timeout.connect(_drain)
    _timer.start(30)

    _thread = threading.Thread(target=_server.serve_forever, daemon=True)
    _thread.start()
    App.Console.PrintMessage(f"ClaudeCAD: RPC avviato su {host}:{port}\n")


def stop():
    global _server, _thread, _timer
    if _server is None:
        return
    _server.shutdown()
    _server.server_close()
    _timer.stop()
    _server = _thread = _timer = None
    App.Console.PrintMessage("ClaudeCAD: RPC fermato\n")
