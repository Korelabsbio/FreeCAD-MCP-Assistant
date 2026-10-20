# ClaudeCAD – FreeCAD 1.1 + Claude (Windows)

Addon FreeCAD + server MCP per modellare con Claude partendo dallo Sketcher.

```
App Claude / Claude Code ──stdio MCP──► claudecad_mcp.py ──XML-RPC 127.0.0.1:9877──► addon ClaudeCAD (in FreeCAD)
```

Versione **0.2.0** (fase 1). Verificata su FreeCAD 1.1.3.

## Contenuto

| Percorso | Ruolo |
|---|---|
| `addon/ClaudeCAD/InitGui.py` | avvia il server RPC 2 s dopo l'apertura della GUI |
| `addon/ClaudeCAD/claudecad_rpc.py` | server XML-RPC; ogni chiamata eseguita sul thread principale Qt |
| `addon/ClaudeCAD/claudecad_ops.py` | operazioni su documento, Sketcher, PartDesign, file, vista |
| `mcp_server/claudecad_mcp.py` | server MCP (SDK `mcp` 1.x o 2.x) |
| `tests/run_tests.py` | test senza GUI da eseguire con `FreeCADCmd.exe` |

## Strumenti (20)

| Gruppo | Strumenti |
|---|---|
| Stato | `version`, `get_state`, `sketch_status`, `recompute` |
| Documento | `new_document`, `create_body`, `create_datum_plane` |
| Sketch | `create_sketch`, `add_geometry`, `add_constraints`, `set_datum`, `delete_constraints`, `delete_geometry` |
| Feature | `pad`, `pocket` (anche `through_all`), `edit_feature` |
| File | `save_document`, `export` (STEP, STL) |
| Altro | `undo`, `screenshot` |

Ogni operazione che modifica il documento è una transazione: un solo
*Undo* la annulla per intero.

## Regole di scrittura su disco

- `save_document` ed `export` scrivono **solo dentro la cartella di lavoro**,
  di default `C:\dev\cad-progetti`. I percorsi relativi partono da lì; `..`,
  percorsi assoluti esterni e collegamenti verso l'esterno vengono rifiutati.
- I file esistenti **non vengono sovrascritti** senza `overwrite=true`.
  Eccezione: `save_document` senza percorso salva sul file già associato
  al documento, se questo è dentro la cartella di lavoro.
- Per cambiare la cartella di lavoro, dalla Python console di FreeCAD:
  ```python
  App.ParamGet("User parameter:BaseApp/Preferences/Mod/ClaudeCAD").SetString("WorkspaceRoot", r"D:\altro\percorso")
  ```

## Aggiornamento da 0.1.0

1. Chiudi FreeCAD e l'app Claude (*Quit* dall'icona nell'area di notifica).
2. Estrai lo zip sopra `C:\dev\claude-cad`, sovrascrivendo. La junction in
   `...\FreeCAD\v1-1\Mod\ClaudeCAD` punta già lì: non va rifatta.
3. Nessuna nuova dipendenza: il venv del server MCP resta valido.
4. Riapri FreeCAD, poi l'app Claude. In chat: *"usa lo strumento version di claudecad"*
   deve riportare `addon: 0.2.0`.

## Test automatici (senza GUI)

```powershell
& "C:\Program Files\FreeCAD 1.1\bin\FreeCADCmd.exe" C:\dev\claude-cad\tests\run_tests.py
```

Se FreeCAD è installato altrove, cerca `FreeCADCmd.exe` nella cartella `bin`
dell'installazione. Il test usa una cartella temporanea e alla fine stampa
`N/N test superati`.

## Installazione da zero

Vedi la cronologia: addon con junction nella cartella `Mod`
(`App.getUserAppDataDir()` + `Mod`), venv in `mcp_server` con
`pip install -e .`, registrazione in `claude_desktop_config.json`
(app desktop) o con `claude mcp add -s user claudecad -- <python> <script>`
(Claude Code).

## Note FreeCAD 1.1

- L'estrusione simmetrica usa `SideType = "Symmetric"`; `Midplane` è deprecato.
  L'addon usa `SideType` se esiste, altrimenti `Midplane`.
- Pocket asporta nel verso opposto alla normale dello sketch: se il materiale
  è dall'altra parte servono `reversed=true` o `symmetric=true`.

## Prossimi passi

- Fase 2: Spreadsheet dei parametri e `link_to_parameter`.
- Fase 3: pannello ad albero del piano.
- Fase 4: revolve, fillet, chamfer, pattern, `PartDesign::Hole`.
