# FreeCAD-MCP-Assistant (ClaudeCAD) – FreeCAD 1.1 / 26.3 + Claude (Windows)

> Progetto indipendente, non affiliato ad Anthropic né al progetto FreeCAD. «ClaudeCAD» è il nome interno dei moduli (addon `ClaudeCAD`, server `claudecad_mcp`). Licenza: LGPL-2.1-or-later, la stessa di FreeCAD (vedi `LICENSE`). Repository: https://github.com/Korelabsbio/FreeCAD-MCP-Assistant

Addon FreeCAD + server MCP per modellare con Claude partendo dallo Sketcher.

```
App Claude / Claude Code ──stdio MCP──► claudecad_mcp.py ──XML-RPC 127.0.0.1:9877──► addon ClaudeCAD (in FreeCAD)
```

Versione **0.12.0**: funziona con FreeCAD 1.1 e 26.3 (vedi «FreeCAD 26.3»). Fasi 1–4 e corpi multipli verificati su FreeCAD 1.1.3 (test automatici e prova in chat);
messe in tavola (0.6.0) provate anche su Windows; 0.6.1–0.6.3 verificate con i test automatici,
con e senza GUI, su FreeCAD 1.1.3 per Linux; 0.6.4 misurata anche su un pezzo reale (albero con 11 quote
nella vista frontale). 0.8.0 (fasi del piano e registro delle operazioni) verificata con i test
automatici e con una prova del pannello nella GUI, su FreeCAD 1.1.3 per Linux; 0.8.1 e 0.9.0 con i test
automatici, con e senza GUI (0.9.0 e 0.9.1 anche con screenshot delle feature nuove).

## Contenuto

| Percorso | Ruolo |
|---|---|
| `addon/ClaudeCAD/InitGui.py` | avvia il server RPC 2 s dopo l'apertura della GUI |
| `addon/ClaudeCAD/claudecad_rpc.py` | server XML-RPC; coda sul thread principale Qt, limiti di tempo, `status`, ricarica |
| `addon/ClaudeCAD/claudecad_state.py` | codice di sessione e numerazione delle transazioni (non ricaricato) |
| `addon/ClaudeCAD/claudecad_ops.py` | operazioni su documento, Sketcher, PartDesign, file, vista, piano |
| `addon/ClaudeCAD/claudecad_drawing.py` | messe in tavola TechDraw |
| `addon/ClaudeCAD/claudecad_assembly.py` | assiemi con vincoli (modulo Assembly di FreeCAD 1.1) |
| `addon/ClaudeCAD/claudecad_gears.py` | ruote dentate a evolvente |
| `addon/ClaudeCAD/claudecad_exploded.py` | viste esplose (comando nativo del workbench Assembly) |
| `addon/ClaudeCAD/claudecad_panel.py` | pannello "Piano ClaudeCAD" (PySide) |
| `mcp_server/claudecad_mcp.py` | server MCP (SDK `mcp` 1.x o 2.x) |
| `tests/run_tests.py` | test senza GUI da eseguire con `FreeCADCmd.exe` |

## FreeCAD 26.3 (0.12.0)

FreeCAD 26.3 è la versione che prima si chiamava 1.2; FreeCAD ha adottato una
numerazione per anno. L'addon e il server sono gli stessi per 1.1 e 26.3: dove
FreeCAD si comporta in modo diverso, l'addon usa una strada che funziona con
entrambe.

**Verifiche**
- 26.3 RC3 su Windows (26.3.0, build del 27/11/2026): 420/420 test senza GUI.
- 26.3 di sviluppo del 16/9/2026 su Linux (conda-forge): 420/420 senza GUI e
  450/450 con la GUI.
- 1.1.3 per Linux con gli stessi file: 420/420 e 450/450.
- Il sorgente della RC3 è stato controllato per ogni differenza trovata.

**Differenze gestite**
- **Pagina TechDraw.** Il doppio clic apre la pagina solo se nelle preferenze di
  TechDraw è attivo il cambio di workbench al clic. Senza pagina aperta,
  l'esportazione PDF di 26.3 chiude FreeCAD. L'addon apre la pagina con `show()`
  del ViewProvider.
- **Screenshot della tavola.** Con la build provata, `TechDrawGui.getSceneForPage`
  non riesce a restituire la scena a Python («Failed to wrap object»). In quel caso
  l'addon prende la scena dalla vista grafica della scheda della pagina.
- **Parametri dopo la riapertura.** Dopo la riapertura di un file, uno sketch su
  piano datum non si ricalcolava quando cambiava il foglio `Parametri`.
  `set_parameter` e `try_parameters` segnano da ricalcolare gli oggetti che usano
  il parametro.
- **Riferimenti dei vincoli.** FreeCAD 26.3 scambia i riferimenti di un vincolo per
  mettere per primo il pezzo fisso. Il movimento dei pezzi non cambia.

**Primo avvio e uso**
- **Primo avvio.** FreeCAD 26.3 chiede cosa fare della configurazione della 1.1:
  copiarla, condividerla o ripartire da zero. Con «Copia» nasce
  `%APPDATA%\FreeCAD\v26-3`. Su Windows la junction di ClaudeCAD viene copiata come
  junction verso lo stesso addon (verificato). L'installer controlla comunque la
  cartella Mod di ogni versione.
- **Una versione alla volta.** Entrambe usano la porta 9877 per Claude, quindi va
  aperta una sola versione per volta.
- **File salvati con 26.3.** Un file salvato con 26.3 non va riaperto con 1.1.
- **Versione collegata.** Lo strumento `version` riporta la versione e la build di
  FreeCAD collegata, e avvisa se la versione non è tra quelle provate.

## Strumenti (87)

| Gruppo | Strumenti |
|---|---|
| Stato | `version`, `get_state`, `sketch_status`, `recompute` |
| Documento | `new_document`, `list_documents`, `set_active_document`, `create_body`, `create_datum_plane` |
| Corpi | `set_body_placement`, `find_faces`, `align_bodies`, `check_interference` |
| Sketch | `create_sketch`, `add_geometry`, `add_constraints`, `set_datum`, `delete_constraints`, `delete_geometry` |
| Feature | `pad`, `pocket` (anche `through_all`), `edit_feature`, `revolve`, `groove`, `hole` |
| Spigoli | `find_edges`, `fillet`, `chamfer` |
| Feature avanzate | `thickness`, `draft`, `loft`, `sweep`, `helix` |
| Testo | `add_text`, `edit_text` |
| Pattern | `linear_pattern`, `polar_pattern`, `mirror` |
| File | `save_document`, `export` (STEP, STL) |
| Parametri | `set_parameter`, `get_parameters`, `link_to_parameter`, `unlink_parameter`, `delete_parameter`, `promote_to_parameters`, `try_parameters` |
| Piano | `update_plan`, `set_step_status`, `get_plan`, `rollback_to_step`, `restore_rolled_back_steps` |
| Tavole | `create_drawing`, `set_title_block`, `find_view_edges`, `add_dimension`, `auto_dimension`, `add_section`, `drawing_layout`, `move_dimension`, `export_drawing` (PDF, SVG, DXF), `delete_drawing` |
| Altro | `undo`, `screenshot` (anche di una tavola: `view="page"`) |
| Robustezza | `status`, `reload_addon` |
| Albero | `rename_object`, `set_visibility` |
| Assiemi | `create_assembly`, `add_part`, `ground_part`, `add_joint`, `solve_assembly`, `get_assembly`, `bill_of_materials`, `drive_joint`, `set_joint_limits`, `create_assembly_drawing` |
| Ruote dentate | `add_gear`, `gear_pair`, `couple_joints` |
| Cancellazione | `delete_objects`, `delete_joints`, `remove_part` |
| Viste esplose | `create_exploded_view`, `get_exploded_view`, `edit_exploded_view` (più `screenshot` e `create_assembly_drawing` con `exploded`) |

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

## Feature avanzate di Part Design (0.9.0)

Comportamenti misurati su FreeCAD 1.1.3 (test automatici):

- `thickness(faces, thickness_mm, inward, join)`: svuotamento. Le facce indicate (da
  `find_faces`) diventano aperture. `inward=true` (default) svuota verso l'interno e
  l'ingombro non cambia (blocco 40×25×10 aperto sopra, pareti 2: 3952 mm³);
  `inward=false` aggiunge le pareti all'esterno (44×29×12). FreeCAD chiama `Reversed`
  il verso interno. `join`: `arc` o `intersection`. Spessore impossibile → annullato.
- `draft(faces, angle_deg, neutral, reversed)`: sformo. Piano neutro: piano d'origine,
  piano datum o `FaceN`. Angolo positivo: le facce si stringono allontanandosi dal piano
  neutro; `reversed` le allarga.
- `loft(sections, ruled, closed, subtractive)`: almeno due sketch dello stesso Body,
  nell'ordine (il primo è il profilo).
- `sweep(profile, path, path_edges, mode, transition, subtractive)`: PartDesign Pipe.
  Il profilo va all'inizio del percorso e perpendicolare; senza `path_edges` si usano
  tutti gli spigoli dello sketch del percorso. `frenet` per percorsi elicoidali.
- `helix(profile, axis, pitch_mm, height_mm, turns, left_handed, subtractive)`: due tra
  passo, altezza e giri. Un passo non maggiore dell'ingombro del profilo lungo l'asse
  dà spire compenetrate che FreeCAD 1.1.3 dichiara comunque valide: il comando le
  rifiuta prima di creare la feature. Non sostituisce le filettature di `hole`.
- Spessori, angoli, passi e altezze si collegano ai parametri (`Value`, `Angle`,
  `Pitch`, `Height`, `Turns`) e compaiono in `get_state`.
- Le nervature (*Rib*) non esistono in Part Design di FreeCAD 1.1: si modellano con un
  pad di un profilo chiuso.

## Testo sul 3D (0.9.1)

`add_text` crea uno **ShapeString** (workbench Draft) dentro il Body, agganciato a un
piano d'origine o a un piano datum, e lo usa come profilo di un **Pad** (rilievo,
`mode="emboss"`) o di un **Pocket** (incisione, `mode="engrave"`).

- Posizione: `x`, `y` nel piano, allineamento `align` (left/center/right) e `valign`
  (bottom/middle/top, sull'altezza reale delle lettere), `offset_mm` lungo la normale
  (la quota della faccia), `angle_deg`. Il testo si legge guardando il piano dal lato
  della normale; per una faccia rivolta dall'altra parte `mirror=true` (verificato:
  fondo del pezzo con rilievo verso il basso; parete frontale con `XZ_Plane` senza
  `mirror`).
- Font: predefinito **osifont**, incluso in FreeCAD
  (`data/Mod/TechDraw/Resources/fonts/osifont-lgpl3fe.ttf`); oppure un percorso o il
  nome di un font installato (`arial` → `C:\Windows\Fonts\arial.ttf`). Servono
  contorni chiusi: i font a tratto singolo da incisione non funzionano.
- Controlli: il rilievo deve aggiungere materiale e l'incisione toglierlo, altrimenti
  l'operazione è annullata con la causa (offset sbagliato o piano rivolto verso il
  pezzo); se il testo esce dall'ingombro del pezzo c'è un `warning`. La risposta
  riporta larghezza e altezza reali del testo.
- `edit_text`: testo, altezza, profondità, posizione, rotazione, font. Altezza
  (`ShapeString.Size`) e profondità (`Length`) si collegano ai parametri.
- Le lettere sono B-spline e segmenti: `auto_dimension` non le quota come fori.
- Solo superfici piane: il testo avvolto su un cilindro non è previsto.

## Screenshot senza animazione (0.9.1)

Con le animazioni di navigazione attive (default di FreeCAD) `screenshot` poteva
salvare l'immagine a metà della rotazione: una vista «dall'alto» inclinata, osservata
dopo una vista isometrica. Ora le animazioni sono sospese durante il cambio di vista.

## Viste esplose (0.11.2)

FreeCAD 1.1 ha nel workbench Assembly il comando «Create Exploded View». L'addon crea
gli stessi oggetti nativi: la vista sta nel gruppo «Exploded Views» dell'assieme, ogni
spostamento è un oggetto «Move» (tipo Normal o Radial) e la vista si modifica anche a
mano con doppio clic. Il modulo di FreeCAD (`CommandCreateView`) si importa solo con
l'interfaccia grafica: senza GUI questi strumenti rispondono con un errore chiaro.
Verificato su FreeCAD 1.1.3 per Linux, dentro la GUI:

- **L'assieme resta montato.** La configurazione esplosa si calcola senza spostare i
  pezzi (`_calculateExplodedPlacements` di FreeCAD).
- **`create_exploded_view`**:
  - `auto` (asse e gioco): il pezzo fisso resta fermo, gli altri si impilano lungo
    l'asse; le copie dello stesso Body alla stessa quota si muovono insieme;
  - `moves` espliciti: traslazione, rotazione attorno a un centro (default il centro
    dei pezzi dopo gli spostamenti precedenti) o radiale;
  - riporta interferenze nella configurazione esplosa (escluse quelle già presenti a
    montaggio tra pezzi fermi l'uno rispetto all'altro), spostamento di ogni pezzo,
    ingombro esploso e montato;
  - con lo spostamento radiale i pezzi coassiali al centro restano fermi, e il
    resoconto lo segnala.
- **Etichette:** `numero`, `nome`, `numero_nome` (numeri della distinta), `nessuna` o
  testi liberi per pezzo o Body, salvate nella vista (proprietà `ClaudeCADLabels`).
- **`screenshot(exploded=...)`**:
  - esplode l'assieme e mostra le linee di esplosione;
  - aggiunge le etichette come annotazioni (`App::AnnotationLabel`, rivolte verso lo
    schermo, con linea di richiamo);
  - nasconde i simboli dei vincoli, scatta e rimonta;
  - tutto avviene in una transazione annullata: undo, registro, oggetti e indicatore
    di modifica restano invariati.
- **`create_assembly_drawing(exploded=...)`**:
  - l'isometrica ha come sorgente la vista esplosa; TechDraw la disegna con
    `getExplodedShape`, mentre le viste ortogonali restano montate;
  - i pallini puntano ai pezzi nella posizione esplosa;
  - `balloon_text`: numero, nome, numero_nome o etichette; i testi non numerici
    hanno il riquadro rettangolare;
  - `zones=true`: riferimento della griglia del foglio (es. C5, dai marcatori dei
    modelli ISO 5457) per ogni pallino e colonna Zona nella distinta.
- **Modifica e cancellazione:**
  - `edit_exploded_view`: aggiunge o toglie spostamenti, rifà l'automatico, cambia le
    etichette;
  - `delete_objects` elimina la vista con i suoi spostamenti, e rifiuta se la vista è
    sorgente di una tavola;
  - un singolo spostamento non si elimina con `delete_objects`;
  - `remove_part` toglie il pezzo da spostamenti ed etichette;
  - eliminare l'assieme elimina anche le viste esplose.
- **Prova a mano:** i test automatici dell'installer girano senza GUI e saltano questa
  parte; la prova a mano è in [`tests/PROVA_VISTE_ESPLOSE.md`](tests/PROVA_VISTE_ESPLOSE.md).

## Cancellazione di oggetti, vincoli e pezzi (0.11.1)

Prima della 0.11.1 l'assistente poteva cancellare solo vincoli e geometria degli sketch,
parametri e tavole: un vincolo d'assieme creato prima di un riavvio di FreeCAD si
toglieva solo a mano. Verificato su FreeCAD 1.1.3:

- **`delete_objects(names, with_dependents, preview)`**: feature, sketch, piani datum,
  testi, Body interi (con origine e contenuto), assiemi interi (vincoli e Link; i Body
  restano e tornano visibili). Una feature in mezzo alla cronologia si toglie con
  `Body.removeObject`, che ricollega la successiva alla precedente (`BaseFeature`) e
  sposta il Tip se serve. Le dipendenze sono i collegamenti propri degli altri oggetti
  (profilo, appoggio, riferimenti come gli spigoli di un raccordo, espressioni,
  sorgenti delle tavole, Link): il solo collegamento della cronologia (`BaseFeature`),
  che FreeCAD elenca tra gli utilizzatori, non blocca. Con dipendenze rifiuta ed
  elenca, salvo `with_dependents`. `preview=true` esegue in una transazione annullata
  e riporta oggetti, volumi prima/dopo, errori e sketch o piani rimasti senza uso
  (`left_unused`). Rifiuta foglio Parametri, tavole, vincoli e Link d'assieme, origine.
  Una cancellazione che lascia errori nuovi è annullata come le altre operazioni.
- **`delete_joints`**: vincoli e fissaggi; toglie gli accoppiamenti di `couple_joints`
  che li usavano, risolve e riporta i pezzi liberi.
- **`remove_part`**: toglie un Link; con vincoli rifiuta, salvo `with_joints`; il Body
  torna visibile se nessun altro Link lo usa.
- Regola di lavoro: anteprima e conferma esplicita prima di ogni cancellazione.

## Ruote dentate (0.11.0)

Usa la ruota dentata a evolvente **inclusa in Part Design** (`InvoluteGearFeature.py`):
nessun addon esterno. Verificato su FreeCAD 1.1.3:

- **`add_gear`**: una ruota per Body vuoto, centrata sull'origine, asse Z. Dentatura
  esterna o interna (corona con anello `rim_mm`), foro tondo o esagonale, spostamento
  di profilo (`ProfileShiftCoefficient`), denti elicoidali o a **spina di pesce**. La spina
  di pesce sono due `AdditiveHelix` (o `SubtractiveHelix` per la corona) del profilo
  della ruota, da metà altezza con versi opposti: solido unico e valido, volume uguale
  alla ruota dritta. L'elica destra di FreeCAD ruota il profilo in senso antiorario
  salendo. Diametri misurati sul profilo; avviso di sottotaglio sotto
  2(1−x)/sin²α denti.
- **`gear_pair`**: interasse m(z1+z2)/2 (corona: m(z2−z1)/2) e **fase cercata per misura**:
  sezioni 2D della ruota alla quota inferiore, rotazione di gear2 su un passo a 60
  posizioni più bisezione dei bordi dell'intervallo senza sovrapposizione; la ruota
  va al centro dell'intervallo. L'ampiezza dell'intervallo è il gioco (`backlash_mm`
  sul primitivo); `flank_clearance_mm` è la distanza minima tra i fianchi; poi il
  controllo del solido 3D. Il gioco misurato coincide con quello teorico
  2·|x|·m·tan α per ruota (test). Con le corone il calcolo è limitato alla zona di
  contatto. Controlli: stesso modulo e angolo di pressione, versi d'elica (esterne
  opposti, interne uguali), corona con almeno 8 denti più della ruota.
- **`couple_joints`**: il solutore di FreeCAD non accoppia i vincoli meccanici (0.10.0),
  quindi il rapporto lo applica `drive_joint`, anche a catena. Il rapporto automatico
  (−z1/z2, con corona +z1/z2) è convertito nelle posizioni dei vincoli **per misura**:
  si ruota la ruota di 1° e si legge come cambia la posizione del vincolo. Test: con il
  rapporto giusto la corsa non ha collisioni tra i denti, con il segno sbagliato sì.
  Le proprietà `ClaudeCADCoupledTo` e `ClaudeCADRatio` del vincolo condotto si salvano
  nel file.
- Non gestite: ruote coniche, viti senza fine, cremagliere (Part Design non le
  genera).

Planetario a spina di pesce di prova (m 1,5; solare e satelliti 18 denti, corona 54; 25°;
x = −0,2 / +0,2; elica 30°; alto 12 mm; Ø 94,8 mm): satelliti montabili senza ritocchi
(condizione (zs+zc)/3 intera), gioco 0,56 mm, 0,25 mm tra i fianchi nella sezione e
0,224 mm nel solido; ruotando il solare con la cinematica del planetario il gioco
resta costante e non ci sono compenetrazioni.

## Assiemi: movimento, limiti, tavola d'assieme (0.10.0)

Comportamenti verificati su FreeCAD 1.1.3 per Linux (i test accettano solo ciò che è
stato misurato; su Windows il solutore si è già comportato in modo diverso, vedi 0.7.0).

- **`drive_joint`** muove un vincolo Revolute (gradi), Slider (mm) o Cylindrical
  (`motion`). Sposta il pezzo mobile **e tutti i pezzi a valle** lungo il grado di
  libertà, poi risolve e verifica: spostando solo il pezzo mobile il solutore lo
  riporta indietro verso i pezzi fissati a lui. Le posizioni sono assolute (pezzo 2
  rispetto al pezzo 1 del vincolo; quella attuale è in `get_assembly`).
  - `value`: posizione mantenuta, annullabile con undo (`keep=false` per provare).
  - `start`, `end`, `steps`: corsa a passi con le interferenze nuove a ogni passo, la
    prima collisione con il punto di contatto affinato per bisezione (`contact_at`)
    e il tratto libero (`free_range`); alla fine l'assieme torna alla partenza e la
    cronologia di undo resta invariata (voce «prova» nel registro).
  - Se il pezzo fisso è il secondo riferimento del vincolo si muove il lato del
    pezzo 1. Con catene chiuse la posizione raggiunta dipende dal solutore (`reached`).
- **`set_joint_limits`** scrive i limiti nelle proprietà del vincolo di FreeCAD
  (`EnableAngleMin`, `AngleMax`, `LengthMin`…), anche collegati ai parametri.
  `asm.solve()` **non li applica** (con limite 60° una posizione a 100° è accettata con
  codice 0): li fa rispettare `drive_joint`, e `get_assembly` segnala `outside_limits`.
- **Vincoli meccanici di FreeCAD non esposti** (dalla 0.11.0 c'è `couple_joints`): con un vincolo Gears tra due ruote rotoidali,
  ruotando la prima e risolvendo la seconda resta ferma; l'API di simulazione non è
  importabile senza interfaccia grafica. Rimandati alla fase degli ingranaggi.
- **`create_assembly_drawing`**: tavola con i pezzi dell'assieme come sorgente delle
  viste (default Front, Top e isometrica, A3), pallini `DrawViewBalloon` sull'isometrica
  (uno per voce, su un punto visibile del pezzo, fuori dal riquadro della vista) e
  distinta `DrawViewSpreadsheet` nella fascia a sinistra del cartiglio. Il foglio della
  distinta è disegnato in unità di 25,4/96 mm. Distinta e pallini non si aggiornano da
  soli: `delete_drawing` (che toglie anche pallini, tabella e foglio) e ricreare.
- `drive_joint` chiama il solutore nel FreeCAD aperto, senza la prova in un processo
  separato usata da `add_joint`: muove vincoli già verificati.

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

## Fasi del piano e registro delle operazioni (0.8.0)

Prima della 0.8.0 il pannello si aggiornava solo quando cambiava il piano: le operazioni
fatte senza un passo in corso non comparivano, e su un documento ripreso con un piano
concluso `update_plan` rifiutava il piano nuovo (i passi eseguiti non si possono togliere).

- **Registro**: ogni operazione di Claude che modifica il modello (riuscita, annullata
  automaticamente o fallita), gli annulla, gli annullamenti e ripristini dei passi e i
  salvataggi finiscono in `Meta["ClaudeCAD.log"]` (ultime 200 voci, si salva nel file).
  Come il piano, i metadati non seguono l'undo e non creano transazioni: l'annullamento
  dei passi non cambia. Export e screenshot non sono registrati (non modificano il
  documento); le modifiche manuali nemmeno.
- **Pannello**: nel suggerimento di ogni passo le operazioni eseguite durante il passo;
  gruppo **Altre operazioni** con quelle fuori dai passi (↺ annullata automaticamente,
  ✖ non eseguita, il messaggio nel suggerimento); gruppo **Fasi precedenti** (chiuso,
  solo consultazione); in fondo l'ultima operazione. Il pannello compare da solo anche
  su un documento senza piano, alla prima operazione registrata.
- **Fasi**: `update_plan(..., new_phase=true)` archivia il piano attuale in
  `Meta["ClaudeCAD.plan_history"]` e ne apre uno nuovo (fase 2, 3…). Se il piano attuale
  è concluso (nessun passo pianificato o in corso) e i passi nuovi non lo conservano, la
  fase nuova si apre da sola; se non è concluso il rifiuto suggerisce `new_phase`.
  I passi delle fasi precedenti non si annullano dal pannello.
- `get_plan(log_limit=20)` riporta anche fase, fasi precedenti e ultime operazioni
  della fase corrente: le istruzioni del server chiedono di chiamarlo per primo su un
  documento ripreso.
- `save_document` azzera l'indicatore di modifiche della GUI: in FreeCAD 1.1.3 il
  salvataggio dall'API non lo fa, e dopo un salvataggio di Claude FreeCAD chiedeva di
  salvare alla chiusura (e `get_state` riportava `unsaved_changes`). Una voce del
  registro scritta dopo il salvataggio (operazione annullata, annulla) segna di nuovo il
  documento come modificato: il registro fa parte del file.

## Requisiti come relazioni e prova dei parametri (0.8.1)

Caso emerso preparando il corso: una piastra con i fori «a 10 mm dai bordi», con le
posizioni dei fori come parametri indipendenti e l'estensione della schiera come numero.
Con `lunghezza` 140 il modello era valido, ma i fori finivano a 20 mm dai lati corti.

- **Regola**: i requisiti di posizione si collegano ai parametri con espressioni
  (`foro_x = lunghezza/2 - 10 mm`, `Schiera.Length = lunghezza - 20 mm`). Le unità
  sono obbligatorie: `lunghezza/2 - 10` è rifiutata (*Unit mismatch*) e annullata.
- **`try_parameters({nome: valore, …}, body)`**: imposta i parametri in una transazione,
  ricalcola, misura e annulla sempre. Per ogni Body riporta volume, ingombro e fori
  cilindrici completi (centro, asse, diametro, distanza del centro dai lati
  dell'ingombro `x-`/`x+`/`y-`/`y+` e la minima), prima e durante la prova, più errori e
  causa probabile se la modifica romperebbe il modello. Il modello, il foglio e la
  cronologia di undo restano invariati (`restored`); la prova compare nel registro (?).
  Le distanze sono dai lati dell'ingombro, non dal profilo: con contorni non
  rettangolari vanno lette con attenzione.
- **Parametri inutilizzati**: `get_parameters` riporta `unused`; `link_to_parameter`
  su una quota già collegata riporta `now_unused` (es. `foro_x` dopo il collegamento
  a `lunghezza/2 - 10 mm`).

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

## Messe in tavola (0.6.0)

- `create_drawing(body, template, views, scale, projection, hidden_lines, isometric)`:
  pagina con modello ISO 5457 (default `A4_Landscape_ISO5457_minimal`), gruppo di
  viste (default Front, Top, Right; proiezione europea `First angle`), linee
  nascoste, vista isometrica opzionale. Compila titolo (etichetta del Body), autore,
  data e scala e svuota i valori d'esempio del modello.
- **Impaginazione**: le viste stanno in una griglia (colonne e righe secondo la
  proiezione) con 22 mm tra le viste per le quote. La scala `auto` è la più grande
  della serie ISO 5455 (…, 2:1, 1:1, 1:2, 1:5, 1:10, …) che entra nell'area utile:
  l'area di disegno meno la fascia del cartiglio e delle etichette sopra di esso.
  Gli ingombri si calcolano dal solido, non dalla vista disegnata.
- **Autore**: preferenza `Author` dell'addon, altrimenti l'autore impostato in
  FreeCAD (*Preferenze → Generale → Documento*), altrimenti «Kore Anodos».
  ```python
  App.ParamGet("User parameter:BaseApp/Preferences/Mod/ClaudeCAD").SetString("Author", "Nome Cognome")
  ```
- `set_title_block`: nomi di comodo (`title`, `author`, `date`, `material`,
  `drawing_number`, `revision`, `approved_by`, `document_type`, `tolerances`)
  tradotti nei campi del modello; `fields` per i nomi originali.
- `find_view_edges`: spigoli `EdgeN` della vista in coordinate 2D non in scala
  (origine al centro della vista). Gli indici seguono l'ordine di TechDraw:
  prima gli spigoli visibili, poi i nascosti.
- `add_dimension` (Distance, DistanceX, DistanceY, Radius, Diameter, Angle) e
  `auto_dimension` (ingombri, un diametro per misura di foro con «4×»,
  raggi a richiesta). Il valore restituito è calcolato dalla geometria della vista.
  Le etichette sono messe fuori dalla vista in file successive; `move_dimension`
  le sposta.
- **Fori filettati (0.6.1)**: i cerchi che appartengono a una feature Hole con
  filettatura sono riconosciuti (`find_view_edges` → `thread`) e quotati con la
  designazione ISO: `M8` per il passo grosso, `M10×1` per il passo fine, con il
  numero dei fori (`4× M8`). Viene aggiunto l'arco sottile di 3/4 al diametro
  nominale (ISO 6410). A scale piccole l'arco quasi coincide con il cerchio di
  preforatura (per M8 a 1:2 la differenza è 0,3 mm sulla carta). Fori ciechi:
  designazione senza profondità, segnalata in `warnings`. Non coperti: i fori
  copiati da pattern o specchiature.
- FreeCAD 1.1 dà agli spigoli cosmetici creati da Python il tipo di linea della
  preferenza `CenterLineStyle` (tratteggiata) e ignora lo stile passato: l'addon
  imposta la preferenza a «continua» solo durante la creazione dell'arco.
- **Distanze tra cerchi**: TechDraw misura la distanza tra due cerchi da bordo a
  bordo (104 − 6,8 = 97,2 per due fori M8). `add_dimension` aggiunge un vertice
  nel centro di ogni cerchio e quota tra i centri (`refs_used`).
- **Posizione delle quote**: ogni quota va nella prima fila libera del suo lato,
  calcolata da dove stanno davvero le quote (resta corretta dopo undo o
  cancellazioni). Diametri e raggi stanno sotto la vista con linee di richiamo a
  45° verso l'esterno. Lo spazio tra le viste e verso i bordi tiene conto delle
  quote presenti: dopo `add_dimension` e `auto_dimension` la tavola si reimpagina
  se serve (`scale_changed` se cambia la scala). `drawing_layout` segnala anche le
  etichette fuori area, sopra un'altra vista o sovrapposte tra loro.
- `add_section(view, direction, origin, label)`: sezione con tratteggio, messa
  nella cella libera accanto alla vista che permette la scala più grande.
- `drawing_layout(page)`: riquadri e problemi (viste fuori area, sovrapposte o
  a meno di 11 mm); con `scale` reimpagina e aggiorna il cartiglio. Le quote
  seguono il modello (`set_parameter`), l'impaginazione no: dopo modifiche agli
  ingombri va richiamato `drawing_layout(page, "auto")`.
- `export_drawing`: PDF e SVG richiedono la GUI di FreeCAD; DXF funziona anche
  da `FreeCADCmd`. Stesse regole di scrittura di `export`.
- Con la GUI TechDraw calcola le linee nascoste in un thread separato e salta un
  ricalcolo che arriva mentre il thread lavora (la vista resta, per esempio, con
  la scala precedente). L'addon aspetta la fine del calcolo e, se la geometria non
  è coerente con l'ingombro atteso, forza un nuovo ricalcolo.
- Modelli diversi dagli ISO 5457 (per esempio `A4_Landscape_TD`): il cartiglio
  non viene riconosciuto e l'impaginazione non lo evita (`create_drawing` lo segnala).

## Diagnosi e annullamento automatico (0.6.2)

- Ogni operazione che modifica il modello registra all'inizio lo stato di ogni
  oggetto e, dopo il ricalcolo, lo confronta: la risposta riporta in `recompute`
  gli errori nuovi, quelli risolti e quelli già presenti, i volumi dei Body che
  cambiano e la **causa probabile** (il primo oggetto in errore che non dipende
  da altri oggetti in errore). Per uno sketch la causa include gradi di libertà
  e vincoli in conflitto o ridondanti.
- Se l'operazione introduce errori nuovi, la transazione viene **annullata**: il
  modello torna com'era e la risposta contiene `rolled_back: true` con la
  diagnosi. Vale anche per una feature valida che rompe qualcosa più a valle e
  per un vincolo che va in conflitto.
- `set_parameter`, `set_datum` ed `edit_feature` accettano `allow_errors=true` per
  uno stato intermedio voluto (per esempio due parametri da cambiare uno dopo
  l'altro); la risposta ha allora `ok: false` e gli errori in `recompute`.
- Gli oggetti TechDraw non provocano l'annullamento (con la GUI il loro stato
  può essere transitorio): i loro errori sono riportati in `drawing_errors`.

## Assiemi con vincoli (0.7.0)

Sul modulo Assembly di FreeCAD 1.1. Flusso: `create_assembly` → `add_part` per ogni
Body → `ground_part` sul pezzo di riferimento → `add_joint` → `get_assembly`.

- **Pezzi.** Ogni Body entra come `App::Link` (etichette `Nome_1`, `Nome_2`… per più
  copie dello stesso Body). Il Body resta modificabile, viene nascosto, e la
  posizione del pezzo è la `Placement` del Link. I riferimenti dei vincoli sono i
  nomi `FaceN`, `EdgeN`, `VertexN` di `find_faces`/`find_edges` sul Body.
- **Vincoli.** Fixed, Revolute, Cylindrical, Slider, Ball, Distance, Parallel,
  Perpendicular, Angle. Distanze e angoli accettano un parametro o
  un'espressione: l'assieme segue il foglio `Parametri`. I vincoli seguono anche
  le modifiche dei pezzi (FreeCAD risolve l'assieme a ogni ricalcolo).
- **Il solutore di FreeCAD 1.1.3 non è affidabile** (verificato):
  - `solve()` può restituire 0 («risolto») lasciando un vincolo violato. Ogni
    vincolo viene quindi **verificato geometricamente** dopo la soluzione
    (distanza tra i sistemi di riferimento dei due elementi, angolo tra gli assi;
    per Distance tra facce piane, distanza lungo la normale). Combinazioni non
    verificabili sono indicate come tali. Un vincolo violato da un'operazione
    (anche da un `set_parameter`) la fa annullare, come gli errori dei pezzi.
  - Alcuni vincoli fanno **crashare FreeCAD** dentro il solutore (per esempio
    Distance tra due spigoli circolari). Per questo ogni vincolo nuovo viene prima
    provato in un `FreeCADCmd` separato su una copia del documento (circa 1 s):
    se quel processo crasha o il vincolo risulta violato, il vincolo viene
    rifiutato e il documento aperto non viene toccato. Distance tra due cerchi è
    rifiutato subito. Il crash è stato riprodotto su FreeCAD 1.1.3 per Linux; su
    Windows (stessa versione) il caso di prova non crasha. Il rifiuto resta come
    misura prudenziale; dalla 0.9.0 il test del rilevamento simula il crash, così è
    lo stesso su ogni piattaforma. Su Windows lo stesso caso fa fallire il solutore
    (codice -1) con un vincolo non verificabile: dalla 0.9.0 un vincolo viene
    rifiutato quando il solutore non trova una soluzione e la verifica geometrica
    non lo conferma.
- `get_assembly`/`solve_assembly`: vincoli con la verifica, pezzi non collegati al
  pezzo fisso, interferenze tra tutte le coppie di pezzi.
- `bill_of_materials`: posizione, quantità, volume per ogni Body.
- Non ancora: vincoli meccanici (ingranaggi, vite, cinghia, pignone-cremagliera),
  movimento dei vincoli con controllo delle collisioni, tavola d'assieme, pezzi da
  altri file.

## Tempi di risposta e tavole con molte quote (0.6.4)

Misure su un albero con 11 quote nella vista frontale (FreeCAD 1.1.3, GUI):

- **Ricalcolo di una vista con quote.** Ricalcolare una vista ricalcola anche
  tutte le sue quote: circa 28 s con 11 quote, contro 0,1 s senza quote.
  Basta assegnare a una vista posizione o scala, *anche con lo stesso valore*, per
  segnarla da ricalcolare. Fino alla 0.6.3 ogni `add_dimension` riassegnava scala e
  posizioni (reimpaginazione) e richiedeva circa 40 s; dalla 0.6.4 si assegna solo
  ciò che cambia e dopo le quote **le viste non vengono spostate**: se servono più
  spazio, la risposta contiene `layout_warning` con i problemi e
  `drawing_layout(page, "same")` riposiziona le viste a scala invariata.
  Risultato: `add_dimension` 0,2–0,4 s, `auto_dimension` 0,5 s.
- **Limite dell'app Claude.** L'app smette di aspettare uno strumento dopo circa
  60 s (oltre i 30 s non è affidabile). Durante un ricalcolo lungo FreeCAD esegue
  codice C++ senza rilasciare il lock di Python: l'addon non può rispondere finché
  non ha finito, nemmeno a `status`. Il limite è quindi nel **server MCP** (processo
  separato): ogni chiamata parte in un thread e, se dopo 30 s non è finita, lo
  strumento risponde `running` con un `ticket`; la chiamata prosegue e
  `status(ticket)` aspetta fino a 25 s e ne restituisce il risultato. Se FreeCAD
  è occupato, `status` lo dice nel campo `freecad`.
- Ogni risultato riporta `elapsed_s`; le operazioni oltre 5 s sono scritte nella
  Report view.
- La squadratura di una tavola creata su un altro PC (percorso inesistente) viene
  letta dalla copia inclusa nel documento o dal modello con lo stesso nome.
- `delete_drawing` non cancella più i dati di impaginazione: dopo un undo la tavola
  ripristinata resta utilizzabile.

## Limiti emersi su un pezzo complesso (0.6.3)

- **Spigoli degeneri.** Dove più raccordi si incontrano in un vertice OpenCascade
  crea spigoli di lunghezza zero senza curva: leggerne la curva fa fallire FreeCAD
  («undefined curve type»), e fino alla 0.6.2 un solo spigolo così bloccava tutto
  `find_edges`. Ora sono saltati (`degenerated_skipped`) e ogni tipo sconosciuto
  diventa `other`. Nuovi tipi: spigoli `ellipse`, `bspline`; facce `cone`,
  `sphere`, `torus`, `bspline`. Stessa protezione in `find_faces`, `align_bodies`
  e negli spigoli delle viste.
- **Cerchi concentrici.** `auto_dimension` quota solo il cerchio più piccolo di
  ogni centro (il foro); gli anelli di smussi, svasature e lamature sono elencati
  in `concentric_not_dimensioned` (`include_concentric=true` per quotarli).
- **Scala.** Dopo `add_dimension` e `auto_dimension` le viste si spostano per fare
  spazio alle quote **a scala invariata**; se non entrano la risposta contiene
  `layout_warning`. La scala cambia solo con `create_drawing` o `drawing_layout`.
- `rename_object` cambia l'etichetta (Label), non il nome interno;
  `set_visibility` mostra o nasconde oggetti; `delete_drawing` elimina una tavola
  con viste, quote e squadratura (annullabile).

## Coda, limiti di tempo e stato (0.6.2)

- Le chiamate passano da una coda eseguita sul thread principale di FreeCAD.
  **Attesa in coda** al massimo 30 s: se FreeCAD non inizia l'operazione, la
  chiamata è annullata davvero (fino alla 0.6.1 restava in coda e veniva eseguita
  più tardi). **Esecuzione** al massimo 120 s (300–600 s per tavole, quote,
  screenshot, export e interferenze): oltre il limite la risposta è
  `running` con un `call_id`, e il risultato si legge con `status(call_id)`.
- `status` risponde senza passare dalla coda: versione, se la GUI risponde (un
  battito aggiornato dal thread principale ogni 30 ms), operazione in corso e da
  quanto, chiamate in coda, esito delle ultime 10 chiamate.
- Il server XML-RPC serve più richieste insieme (un thread per richiesta), così
  `status` risponde anche mentre un'altra chiamata aspetta.
- Il server MCP controlla la versione dell'addon prima di ogni chiamata (senza
  coda), così si accorge anche di una ricarica fatta dal pannello.

## Ricarica dell'addon (0.6.2)

- Strumento `reload_addon` oppure, nel pannello «Piano ClaudeCAD», clic destro →
  **Ricarica ClaudeCAD**. Ricarica operazioni, tavole e pannello senza chiudere
  FreeCAD né i documenti; rifiutata se ci sono chiamate in coda o in corso.
- Codice di sessione e numerazione delle transazioni stanno in
  `claudecad_state.py`, che non viene ricaricato: annullamento e ripristino dei
  passi del piano funzionano anche per passi eseguiti prima della ricarica.
- Non si ricaricano `claudecad_rpc.py` (server e coda) e `InitGui.py`: se cambiano,
  serve riavviare FreeCAD (la risposta lo segnala). Il passaggio dalla 0.6.1 alla
  0.6.2 richiede quindi un riavvio di FreeCAD.
- Se cambia anche il server MCP, l'app Claude va riavviata con *Quit*.

## Controllo di versione

Alla prima chiamata il server MCP verifica che FreeCAD abbia caricato l'addon
della sua stessa versione. Se no, ogni strumento si ferma senza toccare il
modello e indica quale componente è vecchio:
- **addon vecchio** → chiudere e riaprire FreeCAD;
- **server vecchio** → chiudere l'app Claude con *Quit*, chiudere i server
  `claudecad` rimasti attivi (vedi *Aggiornamento*), aprire una chat nuova.

`version` riporta entrambe le versioni (`addon` e `server`).

## Regole di scrittura su disco

- `save_document`, `export` ed `export_drawing` scrivono **solo dentro la cartella di lavoro**,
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

Dalla 0.6.2, se un aggiornamento tocca solo l'addon (operazioni, tavole, pannello),
basta `git pull` e poi **Ricarica ClaudeCAD** dal pannello (o `reload_addon`), senza
chiudere FreeCAD. Per tutto il resto la procedura completa è:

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

## Test automatici

```powershell
# senza GUI (1.1 oppure 26.3)
& "C:\Program Files\FreeCAD 26.3\bin\freecadcmd.exe" C:\dev\claude-cad\tests\run_tests.py
# dentro la GUI: FreeCAD si apre, esegue i test (circa 10 minuti) e si chiude da solo;
# risultato in %TEMP%\claudecad_gui_tests.txt. FreeCAD non deve essere gia' aperto.
& "C:\Program Files\FreeCAD 26.3\bin\freecad.exe" C:\dev\claude-cad\tests\run_gui_tests.py
```

Se FreeCAD è installato altrove, cerca `FreeCADCmd.exe` nella cartella `bin`
dell'installazione. Il test usa una cartella temporanea e alla fine stampa
`420/420 test superati` (35 fase 1, 34 fase 2, 31 fase 4, 22 fase 3, 19 fasi e registro, 10 prova dei parametri, 20 feature avanzate, 20 testo,
21 corpi, 42 tavole, 16 filettature e quote, 24 robustezza, 15 limiti 0.6.3–0.6.4, 19 assiemi, 32 movimento e tavola d'assieme, 32 ruote dentate, 27 cancellazione, 1 viste esplose senza GUI). Eseguito dentro la GUI di FreeCAD lo
stesso file fa 31 test sulle viste esplose al posto di quello senza GUI (450 in tutto).
Il server MCP ha un test a parte, senza FreeCAD (`tests/test_mcp_server.py`, 6 test),
eseguito anche dall'installer con il Python del venv. I test della coda usano un server
sulla porta 9898. Senza GUI il PDF non si può esportare: il test verifica che venga
rifiutato. Il pannello grafico non è coperto dai test automatici: va provato a mano.

## Installazione e aggiornamento con lo script

`install.ps1` esegue tutti i passi (si può rilanciare: cambia solo ciò che serve):
controlli (FreeCAD 1.1 e/o 26.3, Python 3.10+), chiusura dei server `claudecad` rimasti,
junction dell'addon nella cartella `Mod` di ogni versione trovata, venv del server MCP, cartella di lavoro
con `CLAUDE.md`, registrazione nell'app Claude e in Claude Code, test automatici con
ogni versione di FreeCAD trovata (le versioni diverse da 1.1 e 26.3 vengono saltate
con un avviso).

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
| `-FreeCADCmd <percorso>` | usa solo questo FreeCAD (se non è nella posizione standard) |
| `-GuiTests` | esegue anche i test dentro la GUI, per ogni versione (circa 10 minuti ciascuna, FreeCAD chiuso) |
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

- Distinta base estesa (comando BOM nativo del workbench Assembly, codici, materiali).
- Vista a grafo delle dipendenze; pacchetto per Addon Manager.

## Regole di lavoro consigliate (Progetto / CLAUDE.md)

Testo di riferimento: [`docs/REGOLE_LAVORO.md`](docs/REGOLE_LAVORO.md). Va copiato
anche nelle istruzioni del Progetto «FreeCAD» dell'app Claude.
