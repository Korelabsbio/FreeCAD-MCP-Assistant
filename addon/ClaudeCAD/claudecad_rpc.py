"""Local XML-RPC server with execution on the Qt main thread.

Requests arrive on network threads (one thread per request); each call is
queued and executed by the main thread through a QTimer, because FreeCAD's
document and GUI are not thread-safe.

Two separate time limits:
- queue wait: if FreeCAD does not start the operation within QUEUE_TIMEOUT_S the
  call is really cancelled (it will not be executed later);
- execution: safety limit RUN_TIMEOUT_S; beyond it, the response says "still
  running" with a call number and the result is read with
  status(call_id, wait_s).
The Claude app's limit of about 60 s is handled by the MCP server (a separate
process), because during a long recompute FreeCAD runs C++ without releasing
the Python lock and this module cannot respond until it has finished.

status and addon_version respond from the network thread, even with FreeCAD busy.
This module is not reloaded by reload_addon: changes to it require
restarting FreeCAD.
"""
import collections
import hashlib
import importlib
import itertools
import os
import queue
import sys
import threading
import time
import traceback
from socketserver import ThreadingMixIn
from xmlrpc.server import SimpleXMLRPCServer

import FreeCAD as App

HOST = "127.0.0.1"
PORT = 9877
QUEUE_TIMEOUT_S = 10.0
RUN_TIMEOUT_S = 900.0     # safety limit (the limit towards the app is in the MCP server)
MAX_WAIT_S = 25.0         # maximum wait of status(call_id, wait_s)
RUN_TIMEOUTS = {}         # exceptions by name (used by the tests)
SLOW_LOG_S = 5.0          # longer operations: written to the Report view
HEARTBEAT_STALE_S = 2.0
HISTORY = 10
DIR = os.path.dirname(os.path.abspath(__file__))
RELOADABLE = ("claudecad_drawing", "claudecad_ops", "claudecad_panel")

_queue = queue.Queue()
_lock = threading.Lock()
_ids = itertools.count(1)
_state = {"current": None, "heartbeat": time.time(), "busy_since": None}
_history = collections.deque(maxlen=HISTORY)   # completed calls (summary)
_late = collections.OrderedDict()              # calls beyond the limit, by call_id
_server = None
_thread = None
_timer = None
_rpc_hash = None


class _ThreadingServer(ThreadingMixIn, SimpleXMLRPCServer):
    daemon_threads = True
    allow_reuse_address = True


class _Call:
    __slots__ = ("id", "name", "fn", "args", "state", "queued", "started", "finished",
                 "result", "started_ev", "done_ev", "late")

    def __init__(self, name, fn, args):
        self.id = next(_ids)
        self.name, self.fn, self.args = name, fn, args
        self.state = "queued"
        self.queued = time.time()
        self.started = self.finished = None
        self.result = None
        self.started_ev = threading.Event()
        self.done_ev = threading.Event()
        self.late = False


def run_timeout(name):
    return RUN_TIMEOUTS.get(name, RUN_TIMEOUT_S)


def _error_result(e):
    res = {"ok": False, "error": f"{type(e).__name__}: {e}"}
    details = getattr(e, "details", None)
    if isinstance(details, dict):
        res.update(details)
    else:
        res["trace"] = traceback.format_exc(limit=5)
    return res


def _summary(c):
    s = {"call_id": c.id, "name": c.name, "state": c.state,
         "queued_s": round((c.started or c.finished or time.time()) - c.queued, 2)}
    if c.started:
        s["run_s"] = round((c.finished or time.time()) - c.started, 2)
    if c.state == "done" and isinstance(c.result, dict):
        s["ok"] = c.result.get("ok", True)
        if c.result.get("error"):
            s["error"] = c.result["error"][:200]
    return s


def _drain():
    """Run on the main thread (QTimer): updates the heartbeat and drains the queue."""
    _state["heartbeat"] = time.time()
    while True:
        try:
            c = _queue.get_nowait()
        except queue.Empty:
            return
        with _lock:
            if c.state != "queued":  # cancelled because the wait was too long
                continue
            c.state = "running"
            c.started = time.time()
            _state["current"] = c
        c.started_ev.set()
        try:
            c.result = c.fn(*c.args)
        except Exception as e:  # the error goes back to the client as data, not as a crash
            c.result = _error_result(e)
        finally:
            with _lock:
                c.state = "done"
                c.finished = time.time()
                dt = c.finished - c.started
                if isinstance(c.result, dict):
                    c.result.setdefault("elapsed_s", round(dt, 2))
                _state["current"] = None
                _history.append(_summary(c))
            if dt >= SLOW_LOG_S:
                App.Console.PrintMessage(f"ClaudeCAD: '{c.name}' (chiamata {c.id}) ha "
                                         f"impiegato {dt:.1f} s\n")
            _state["heartbeat"] = time.time()
            c.done_ev.set()


def submit(name, fn, args, queue_timeout=None, run_limit=None):
    """Queues a call and waits for the result with the two limits."""
    c = _Call(name, fn, args)
    _queue.put(c)
    qt = QUEUE_TIMEOUT_S if queue_timeout is None else queue_timeout
    if not c.started_ev.wait(qt):
        with _lock:
            if c.state == "queued":
                c.state = "cancelled"
                c.finished = time.time()
                _history.append(_summary(c))
                cancelled = True
            else:
                cancelled = False
        if cancelled:
            return {"ok": False, "cancelled": True, "call_id": c.id,
                    "error": (f"FreeCAD non ha iniziato '{name}' entro {qt:g} s: operazione "
                              "annullata, il modello non e' cambiato. " + _busy_text()),
                    "status": status()}
        c.started_ev.wait()
    rl = run_timeout(name) if run_limit is None else run_limit
    remaining = rl - (time.time() - c.queued)  # time spent in the queue counts towards the limit
    if not c.done_ev.wait(max(remaining, 0.0)):
        with _lock:
            if c.state != "done":
                c.late = True
                _late[c.id] = c
                while len(_late) > HISTORY:
                    _late.popitem(last=False)
                return {"ok": False, "running": True, "call_id": c.id,
                        "error": (f"'{name}' e' ancora in esecuzione dopo {rl:g} s e prosegue "
                                  f"in FreeCAD: leggi il risultato con status(call_id={c.id}), "
                                  "che aspetta fino a 25 s; NON ripetere l'operazione")}
    return c.result


def _busy_text():
    cur = _state["current"]
    if cur is not None:
        return f"In esecuzione da {time.time() - cur.started:.0f} s: '{cur.name}'."
    age = time.time() - _state["heartbeat"]
    if age > HEARTBEAT_STALE_S:
        return (f"Il thread principale di FreeCAD non risponde da {age:.0f} s "
                "(ricalcolo lungo avviato a mano, macro o finestra bloccata?).")
    return "FreeCAD risponde: riprova."


def status(call_id=None, wait_s=0):
    """From the network thread: does not go through the queue. With call_id and wait_s waits up
    to wait_s seconds (at most MAX_WAIT_S) for the call to finish."""
    if call_id is not None and wait_s:
        c = _late.get(int(call_id))
        if c is not None:
            c.done_ev.wait(min(float(wait_s), MAX_WAIT_S))
    with _lock:
        cur = _state["current"]
        age = time.time() - _state["heartbeat"]
        res = {
            "ok": True,
            "addon": addon_version(),
            "gui_responsive": cur is None and age <= HEARTBEAT_STALE_S,
            "heartbeat_age_s": round(age, 2),
            "current": _summary(cur) if cur is not None else None,
            "queued": _queue.qsize(),
            "history": list(_history),
            "limits": {"queue_s": QUEUE_TIMEOUT_S, "response_s": RUN_TIMEOUT_S,
                       "status_wait_max_s": MAX_WAIT_S},
        }
        if call_id is not None:
            cid = int(call_id)
            c = _late.get(cid)
            if c is not None and c.state == "done":
                res["result"] = c.result
            elif c is not None:
                res["result"] = {"running": True,
                                 "run_s": round(time.time() - (c.started or c.queued), 1),
                                 "note": "ancora in esecuzione: richiama status con wait_s"}
            else:
                res["result"] = None
                res["note"] = "chiamata sconosciuta (numero sbagliato o troppo vecchia)"
    if not res["gui_responsive"]:
        res["busy"] = _busy_text()
    return res


def addon_version():
    ops = sys.modules.get("claudecad_ops")
    return getattr(ops, "VERSION", None)


def _in_main(name):
    """Function registered in the server: calls the current version of ops.name
    (after a reload it automatically uses the new code)."""
    def wrapper(*args):
        ops = sys.modules["claudecad_ops"]
        fn = getattr(ops, name, None)
        if fn is None:
            return {"ok": False, "error": f"strumento '{name}' non presente nell'addon caricato"}
        return submit(name, fn, args)
    wrapper.__name__ = name
    return wrapper


def _register(ops):
    for name in ops.EXPORTED:
        _server.register_function(_in_main(name), name)
    _server.register_function(lambda: "pong", "ping")
    _server.register_function(status, "status")
    _server.register_function(addon_version, "addon_version")
    _server.register_function(_reload_wrapper, "reload_addon")


def _reload_wrapper():
    return submit("reload_addon", reload_addon, ())


def _file_hash(name):
    try:
        with open(os.path.join(DIR, name), "rb") as fh:
            return hashlib.sha1(fh.read()).hexdigest()
    except OSError:
        return None


def reload_addon():
    """Reloads operations, drawings and panel without restarting FreeCAD.
    Must run on the main thread (from the queue or from the panel menu)."""
    with _lock:
        others = _queue.qsize()
        cur = _state["current"]
    if others:
        raise RuntimeError(f"{others} chiamate in coda: riprova quando FreeCAD e' libero")
    if cur is not None and cur.name != "reload_addon":
        raise RuntimeError(f"operazione in corso ('{cur.name}'): riprova dopo")
    old = addon_version()
    importlib.invalidate_caches()
    reloaded = []
    for mod in RELOADABLE:
        if mod in sys.modules:
            importlib.reload(sys.modules[mod])
            reloaded.append(mod)
        elif mod != "claudecad_panel":
            importlib.import_module(mod)
            reloaded.append(mod)
    ops = sys.modules["claudecad_ops"]
    ops.reload_addon = reload_addon
    if _server is not None:
        _register(ops)
    panel = None
    if "claudecad_panel" in sys.modules and getattr(App, "GuiUp", False):
        try:
            sys.modules["claudecad_panel"].reinstall()
            panel = "ricaricato"
        except Exception as e:
            panel = f"non ricaricato: {e}"
    res = {"ok": True, "old_version": old, "new_version": ops.VERSION, "reloaded": reloaded,
           "session": sys.modules["claudecad_state"].SESSION}
    if panel:
        res["panel"] = panel
    if _rpc_hash is not None and _file_hash("claudecad_rpc.py") != _rpc_hash:
        res["warning"] = ("claudecad_rpc.py e' cambiato: questa parte si aggiorna solo "
                          "riavviando FreeCAD")
    App.Console.PrintMessage(f"ClaudeCAD: addon ricaricato ({old} -> {ops.VERSION})\n")
    return res


def start(host=HOST, port=PORT, use_timer=True):
    global _server, _thread, _timer, _rpc_hash
    if _server is not None:
        App.Console.PrintMessage(f"ClaudeCAD: RPC gia' attivo su {host}:{port}\n")
        return
    import claudecad_ops as ops
    ops.reload_addon = reload_addon  # also exposed as an addon operation
    _rpc_hash = _file_hash("claudecad_rpc.py")
    _server = _ThreadingServer((host, port), allow_none=True, logRequests=False)
    _register(ops)
    if use_timer:
        from PySide import QtCore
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
    if _timer is not None:
        _timer.stop()
    _server = _thread = _timer = None
    App.Console.PrintMessage("ClaudeCAD: RPC fermato\n")
