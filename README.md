# ClaudeCAD – FreeCAD 1.1 + Claude (Windows)

Addon FreeCAD + server MCP per modellare con Claude partendo dallo Sketcher.

```
App Claude / Claude Code ──stdio MCP──► claudecad_mcp.py ──XML-RPC 127.0.0.1:9877──► addon ClaudeCAD (in FreeCAD)
```

Versione **0.5.4**. Fasi 1–4 verificate su FreeCAD 1.1.3 (test automatici e prova in chat).

## Contenuto

| Percorso | Ruolo |
|---|---|
| `addon/ClaudeCAD/InitGui.py` | avvia il server RPC 2 s dopo l'apertura della GUI |
| `addon/ClaudeCAD/claudecad_rpc.py` | server XML-RPC; ogni chiamata eseguita sul thread principale Qt |
| `addon/ClaudeCAD/claudecad_ops.py` | operazioni su documento, Sketcher, PartDesign, file, vista, piano |
| `addon/ClaudeCAD/claudecad_panel.py` | pannello "Piano ClaudeCAD" (PySide) |
| `mcp_server/claudecad_mcp.py` | server MCP (SDK `mcp` 1.x o 2.x) |
| `tests/run_tests.py` | test senza GUI da eseguire con `FreeCADCmd.exe` |

## Strumenti (46)

| Gruppo | Strumenti |
|---|---|
| Stato | `version`, `get_state`, `sketch_status`, `recompute` |
| Documento | `new_document`, `list_documents`, `set_active_document`, `create_body`, `create_datum_plane` |
| Corpi | `set_body_placement`, `find_faces`, `align_bodies`, `check_interference` |
| Sketch | `create_sketch`, `add_geometry`, `add_constraints`, `set_datum`, `delete_constraints`, `delete_geometry` |
| Feature | `pad`, `pocket` (anche `through_all`), `edit_feature`, `revolve`, `groove`, `hole` |
| Spigoli | `find_edges`, `fillet`, `chamfer` |
| Pattern | `linear_pattern`, `polar_pattern`, `mirror` |
| File | `save_document`, `export` (STEP, STL) |
| Parametri | `set_parameter`, `get_parameters`, `link_to_parameter`, `unlink_parameter`, `delete_parameter`, `promote_to_parameters` |
| Piano | `update_plan`, `set_step_status`, `get_plan`, `rollback_to_step`, `restore_rolled_back_steps` |
| Altro | `undo`, `screenshot` |

Ogni operazione che modifica il documento è una transazione: un solo
*Undo* la annulla per intero.

## Parametri (foglio `Parametri`)

Ogni documento può avere un foglio di calcolo `Parametri` (colonna A nome,
B valore con alias, C descrizione). Le quote degli sketch e le proprietà delle
feature (es. `Pad.Length`) si collegano ai parametri con espressioni come
`Parametri.spessore` o `Parametri.larghezza / 2`.

- `promote_to_parameters(sketch)`: crea un parametro per ogni quota nominata e la collega.
- `set_parameter`: crea o modifica un parametro e ricalcola il modello.
- `set_datum` ed `edit_feature` rifiutano di modificare una quota collegata:
  si cambia il parametro, oppure si scollega con `unlink_parameter`.
- `delete_parameter` rifiuta di eliminare un parametro usato, salvo `force=true`.
- Il foglio è uno Spreadsheet normale: si può modificare anche a mano in FreeCAD.

## Feature della fase 4

- `revolve` / `groove`: asse `sketch_v`, `sketch_h` (assi dello sketch) o `X`, `Y`, `Z` (assi del Body).
- `find_edges(where)`: spigoli del solido corrente filtrati per geometria
  (`type`, `parallel_to` per le linee, `axis` per i cerchi, `x`/`y`/`z`, limiti
  `x_min`…`z_max`, `radius`, `length`). I nomi `EdgeN` cambiano dopo ogni
  feature: `fillet` e `chamfer` vanno sempre preceduti da `find_edges`.
- `hole`: un foro per ogni cerchio dello sketch; diametro libero o filettatura
  ISO con passo (`M6x1.0`). Il filetto non è modellato: il foro è al diametro
  di preforatura e la filettatura resta nelle proprietà. Lamatura e svasatura.
  Fondo piatto.
- `linear_pattern` (una o due direzioni, estensione o passo), `polar_pattern`, `mirror`.
- Raggi, smussi, diametri, numero di copie si collegano ai parametri con `link_to_parameter`.

## Piano e pannello (fase 3)

- Il piano sta nei metadati del documento (`Meta["ClaudeCAD.plan"]`, JSON) e si
  salva nel `.FCStd`. L'undo di FreeCAD non lo modifica.
- Pannello **Piano ClaudeCAD** (*View → Panels*): albero dei passi con simbolo e
  colore di stato (○ pianificato, ⟳ in corso, ✔ eseguito, ✖ errore, – saltato);
  stato, oggetti collegati e note nel suggerimento al passaggio del mouse.
  Compare da solo quando il documento ha un piano.
- Clic su un passo: seleziona gli oggetti nella vista 3D.
- Menu contestuale **Annulla dal passo N in poi…** (con conferma): annulla le
  operazioni dall'avvio di quel passo. Le operazioni di Claude sono numerate
  nella cronologia con un codice di sessione (`Claude#<sessione>-N: ...`) e ogni
  passo registra la sua prima operazione: l'annullamento arriva esattamente fin
  lì, rileva le modifiche manuali (chiede una seconda conferma) e rifiuta se
  quella operazione non è più nella cronologia (documento riaperto, sessione
  precedente di FreeCAD, limite di undo).
- Un passo si può annullare solo se è stato messo `in_progress` prima di eseguirlo.
- Menu contestuale **Ripristina i passi annullati**: subito dopo un annullamento
  rifà le operazioni con *Ripeti* e rimette passi, stati e oggetti com'erano.
  È disattivato (con il motivo nel suggerimento) se dopo l'annullamento il
  modello o il piano sono cambiati e la cronologia di *Ripeti* non corrisponde più.
  Da chat: `restore_rolled_back_steps`.

## Più corpi nello stesso documento (0.5.4)

- Regola: con «sul documento attivo» nella richiesta Claude aggiunge un Body al
  documento attivo; senza, crea un documento nuovo.
- `set_body_placement`: posizione assoluta (x, y, z, rotazione attorno a X/Y/Z).
  Collegabile ai parametri: `link_to_parameter(body, "Placement.Base.x", "interasse")`
  (anche `.y`, `.z`, `Placement.Rotation.Angle`).
- `find_faces`: facce con normale esterna (piane) o asse e raggio (cilindriche).
- `align_bodies` (statico: non segue modifiche successive del corpo fisso):

  | riferimento mobile → fisso | risultato | `offset_mm` |
  |---|---|---|
  | cerchio → cerchio | coassiali, centri sovrapposti | lungo la normale |
  | piano → piano | facce a contatto | gioco tra le facce |
  | cerchio → piano | cerchio appoggiato sulla faccia | distanza |
  | cilindro → cilindro | coassiali, quota assiale invariata | lungo l'asse |
  | linea → linea | stessa retta | lungo lo spigolo |

  Per cerchi e facce piane la direzione è la normale esterna del corpo
  (per un cerchio, quella della faccia piana adiacente): «contatto» significa
  facce una contro l'altra; `flip=true` le rende concordi.
- `check_interference`: volume comune e distanza minima tra due Body.

## Controllo di versione

Alla prima chiamata il server MCP verifica che FreeCAD abbia caricato l'addon
della sua stessa versione. Se no, ogni strumento si ferma senza toccare il
modello e indica quale componente è vecchio:
- **addon vecchio** → chiudere e riaprire FreeCAD;
- **server vecchio** → chiudere l'app Claude con *Quit*, chiudere i server
  `claudecad` rimasti attivi (vedi *Aggiornamento*), aprire una chat nuova.

`version` riporta entrambe le versioni (`addon` e `server`).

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

## Aggiornamento

Il progetto è sotto git: **non estrarre zip sopra questa cartella**, perché
sovrascriverebbero la cartella `.git` e la cronologia locale.
Gli aggiornamenti arrivano come file `claude-cad.bundle`:

1. Chiudi FreeCAD e l'app Claude (*Quit* dall'icona nell'area di notifica).
2. Applica il bundle (il working tree deve essere pulito):
   ```powershell
   cd C:\dev\claude-cad
   git status
   git pull "$env:USERPROFILE\Downloads\claude-cad.bundle" main
   git log --oneline -3
   ```
3. Esegui i test automatici (sezione seguente).
4. Chiudi i server `claudecad` eventualmente rimasti attivi. L'app avvia un
   server per sessione e una sessione già aperta continua a usare il suo,
   anche se il file è stato aggiornato:
   ```powershell
   Get-CimInstance Win32_Process -Filter "Name like 'python%'" | Where-Object CommandLine -like '*claudecad*' | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }
   ```
5. Riapri FreeCAD, poi l'app Claude, e apri una **chat nuova**. In chat:
   *"usa lo strumento version di claudecad"*: `addon` e `server` devono coincidere.
6. Se usi GitHub: `git push`.

La junction in `...\FreeCAD\v1-1\Mod\ClaudeCAD` punta a questa cartella:
FreeCAD vede subito i file aggiornati. Il venv del server MCP va reinstallato
solo se un aggiornamento cambia le dipendenze (sarà indicato nel commit).

## Test automatici (senza GUI)

```powershell
& "C:\Program Files\FreeCAD 1.1\bin\FreeCADCmd.exe" C:\dev\claude-cad\tests\run_tests.py
```

Se FreeCAD è installato altrove, cerca `FreeCADCmd.exe` nella cartella `bin`
dell'installazione. Il test usa una cartella temporanea e alla fine stampa
`143/143 test superati` (35 fase 1, 34 fase 2, 31 fase 4, 22 fase 3, 21 corpi).
Il pannello grafico non è coperto: va provato a mano.

## Installazione e aggiornamento con lo script

`install.ps1` esegue tutti i passi (si può rilanciare: cambia solo ciò che serve):
controlli (FreeCAD 1.1, Python 3.10+), chiusura dei server `claudecad` rimasti,
junction dell'addon nella cartella `Mod`, venv del server MCP, cartella di lavoro
con `CLAUDE.md`, registrazione nell'app Claude e in Claude Code, test automatici.

```powershell
# prima volta: prova senza modifiche
powershell -ExecutionPolicy Bypass -File C:\dev\claude-cad\install.ps1 -DryRun
# installazione / aggiornamento (app Claude chiusa con Quit)
powershell -ExecutionPolicy Bypass -File C:\dev\claude-cad\install.ps1
```

| Opzione | Effetto |
|---|---|
| `-DryRun` | mostra le azioni senza eseguirle |
| `-Uninstall` | rimuove junction e registrazioni (non tocca modelli, cartella di lavoro, venv) |
| `-Force` | se al posto della junction c'è una cartella vera, la rinomina in `.bak-…` |
| `-Workspace <cartella>` | cartella di lavoro (default `C:\dev\cad-progetti`) |
| `-FreeCADCmd <percorso>` | se FreeCAD non è nella posizione standard |
| `-SkipTests`, `-SkipDesktop`, `-SkipClaudeCode` | saltano i passi corrispondenti |

Il file `claude_desktop_config.json` viene modificato da `tools/claude_config.py`
(Python): conserva tutte le preferenze dell'app e salva un backup `.bak-…`.
Il file viene cercato in `%LOCALAPPDATA%\Claude-Data\claude_<id>\` (versioni
recenti dell'app), poi in `%LOCALAPPDATA%\Packages\Claude_<id>\LocalCache\Roaming\Claude\`
e in `%APPDATA%\Claude\`. Se ne esistono più di uno si usa il più recente e gli
altri vengono segnalati. Lo script non crea mai il file: se non lo trova, aprire
l'app, *Settings → Developer → Edit Config*, e rilanciare l'installer. La cartella
aperta da *Edit Config* è quella che l'app usa davvero.
Le regole di lavoro di riferimento sono in `docs/REGOLE_LAVORO.md`; lo script le
copia in `REGOLE_CLAUDECAD.md` nella cartella di lavoro e crea `CLAUDE.md` solo
se non esiste (un `CLAUDE.md` personalizzato non viene sovrascritto).

Con lo script, l'aggiornamento diventa: `git pull` del bundle, poi `install.ps1`.

## Note FreeCAD 1.1

- L'estrusione simmetrica usa `SideType = "Symmetric"`; `Midplane` è deprecato.
  L'addon usa `SideType` se esiste, altrimenti `Midplane`.
- Pocket asporta nel verso opposto alla normale dello sketch: se il materiale
  è dall'altra parte servono `reversed=true` o `symmetric=true`.
- `LinearPattern` con seconda direzione: su una feature appena creata FreeCAD
  1.1.3 inizializza `Spacings2` a `0.0` (copie sovrapposte) invece di `-1.0`
  (passo generale). L'addon imposta esplicitamente `Spacings`/`Spacings2` a `-1.0`.

## Prossimi passi

- Fase 5: vista a grafo delle dipendenze.
- Fase 6: pacchetto per Addon Manager.

## Regole di lavoro consigliate (Progetto / CLAUDE.md)

Testo di riferimento: [`docs/REGOLE_LAVORO.md`](docs/REGOLE_LAVORO.md). Va copiato
anche nelle istruzioni del Progetto «FreeCAD» dell'app Claude.
