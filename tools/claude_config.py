"""Aggiunge, aggiorna o rimuove il server 'claudecad' in claude_desktop_config.json.

Uso (chiamato da install.ps1 con il Python dell'ambiente virtuale):
    python claude_config.py add    <config.json> <python.exe> <claudecad_mcp.py> [--dry-run]
    python claude_config.py remove <config.json> [--dry-run]

Il file deve esistere: senza --create non viene mai creato.

Conserva tutto il resto del file (preferenze dell'app) e ne fa una copia
di backup prima di scrivere. Scrive UTF-8 senza BOM.
"""
import json
import os
import shutil
import sys
import time

NAME = "claudecad"


def load(path):
    if not os.path.exists(path):
        return {}
    with open(path, "r", encoding="utf-8-sig") as fh:
        text = fh.read()
    return json.loads(text) if text.strip() else {}


def save(path, data, dry):
    if dry:
        print(f"[prova] scriverei {path}")
        return
    if os.path.exists(path):
        backup = f"{path}.bak-{time.strftime('%Y%m%d-%H%M%S')}"
        shutil.copy2(path, backup)
        print(f"backup: {backup}")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=2)
        fh.write("\n")
    os.replace(tmp, path)


def main(argv):
    dry = "--dry-run" in argv
    args = [a for a in argv if a not in ("--dry-run", "--create")]
    if len(args) < 2 or args[0] not in ("add", "remove"):
        print(__doc__)
        return 2
    action, path = args[0], os.path.abspath(args[1])
    if not os.path.exists(path) and "--create" not in argv:
        print(f"ERRORE: il file non esiste: {path}. Non lo creo (l'app potrebbe usarne un altro): "
              "usa Settings > Developer > Edit Config nell'app, oppure --create")
        return 1
    data = load(path)
    if not isinstance(data, dict):
        print(f"ERRORE: {path} non contiene un oggetto JSON")
        return 1
    servers = data.get("mcpServers")
    if servers is not None and not isinstance(servers, dict):
        print("ERRORE: 'mcpServers' non e' un oggetto JSON")
        return 1
    if action == "add":
        if len(args) != 4:
            print(__doc__)
            return 2
        entry = {"command": args[2], "args": [args[3]]}
        servers = dict(servers or {})
        if servers.get(NAME) == entry:
            print("configurazione dell'app Claude gia' aggiornata")
            return 0
        servers[NAME] = entry
        # mcpServers in testa, il resto invariato e nello stesso ordine
        new = {"mcpServers": servers}
        new.update({k: v for k, v in data.items() if k != "mcpServers"})
        save(path, new, dry)
        if not dry:
            print(f"server '{NAME}' registrato in {path}")
        return 0
    if not servers or NAME not in servers:
        print("nessuna voce 'claudecad' da rimuovere")
        return 0
    servers = {k: v for k, v in servers.items() if k != NAME}
    new = dict(data)
    if servers:
        new["mcpServers"] = servers
    else:
        new.pop("mcpServers")
    save(path, new, dry)
    if not dry:
        print(f"server '{NAME}' rimosso da {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
