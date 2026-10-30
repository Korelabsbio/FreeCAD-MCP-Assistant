"""Test del server MCP senza FreeCAD: un finto addon XML-RPC con un'operazione lenta.

Esecuzione (Windows, PowerShell):
    C:\\dev\\claude-cad\\mcp_server\\.venv\\Scripts\\python.exe C:\\dev\\claude-cad\\tests\\test_mcp_server.py

Verifica che uno strumento risponda entro il limite anche se FreeCAD non ha finito
(ticket) e che status(ticket) restituisca poi il risultato.
"""
import json
import os
import sys
import threading
import time
from socketserver import ThreadingMixIn
from xmlrpc.server import SimpleXMLRPCServer

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "mcp_server"))
os.environ["CLAUDECAD_PORT"] = "9896"

import claudecad_mcp as m  # noqa: E402

results = []


def check(label, cond, detail=""):
    results.append(bool(cond))
    print(f"{'PASS' if cond else 'FAIL'}  {label}" + (f"  [{detail}]" if detail and not cond else ""))


class Server(ThreadingMixIn, SimpleXMLRPCServer):
    daemon_threads = True
    allow_reuse_address = True


def slow_layout(page, scale):
    time.sleep(1.5)
    return {"ok": True, "page": page, "scale": scale}


srv = Server(("127.0.0.1", 9896), allow_none=True, logRequests=False)
srv.register_function(lambda: m.VERSION, "addon_version")
srv.register_function(lambda call_id=None, wait_s=0: {"ok": True, "gui_responsive": True}, "status")
srv.register_function(slow_layout, "drawing_layout")
srv.register_function(lambda: {"ok": True, "parameters": []}, "get_parameters")
threading.Thread(target=srv.serve_forever, daemon=True).start()

m.RESPOND_S = 0.5
m.TICKET_WAIT_S = 3.0

r = json.loads(m.get_parameters())
check("operazione rapida: risultato diretto", r.get("ok") is True and "ticket" not in r, r)

t0 = time.time()
r = json.loads(m.drawing_layout("Page", "1:5"))
dt = time.time() - t0
check("operazione lenta: risposta entro il limite con un ticket",
      r.get("running") and r.get("ticket") and dt < 1.0, (dt, r))

s = json.loads(m.status(r.get("ticket"), 3))
tk = s.get("ticket") or {}
check("status(ticket) aspetta e restituisce il risultato",
      tk.get("state") == "finita" and (tk.get("result") or {}).get("scale") == "1:5", s)
check("status riporta anche lo stato dell'addon",
      (s.get("freecad") or {}).get("gui_responsive") is True, s)
s2 = json.loads(m.status(r.get("ticket"), 0))
check("ticket gia' letto: indicato come sconosciuto", s2["ticket"]["state"] == "sconosciuto", s2)

srv.shutdown()
srv.server_close()
r = json.loads(m.get_parameters())
check("addon non raggiungibile: errore chiaro", r.get("ok") is False and "error" in r, r)

print(f"\n{sum(results)}/{len(results)} test superati")
sys.exit(0 if all(results) else 1)
