# FreeCAD-MCP-Assistant (ClaudeCAD) – FreeCAD 1.1 / 26.3 + Claude (Windows)

> Independent project, not affiliated with Anthropic or with the FreeCAD project. "ClaudeCAD" is the internal name of the modules (addon `ClaudeCAD`, server `claudecad_mcp`). License: LGPL-2.1-or-later, the same as FreeCAD (see `LICENSE`). Repository: https://github.com/Korelabsbio/FreeCAD-MCP-Assistant

FreeCAD addon + MCP server for modelling with Claude, starting from the Sketcher.

```
Claude app / Claude Code ──stdio MCP──► claudecad_mcp.py ──XML-RPC 127.0.0.1:9877──► ClaudeCAD addon (in FreeCAD)
```

Version **0.12.0**: works with FreeCAD 1.1 and 26.3 (see "FreeCAD 26.3"). Phases 1–4 and multiple bodies verified on FreeCAD 1.1.3 (automated tests and a chat test);
drawings (0.6.0) also tested on Windows; 0.6.1–0.6.3 verified with the automated tests,
with and without GUI, on FreeCAD 1.1.3 for Linux; 0.6.4 also measured on a real part (a shaft with 11 dimensions
in the front view). 0.8.0 (plan phases and operation log) verified with the automated
tests and with a test of the panel in the GUI, on FreeCAD 1.1.3 for Linux; 0.8.1 and 0.9.0 with the automated
tests, with and without GUI (0.9.0 and 0.9.1 also with screenshots of the new features).

> Some user-facing names are still in Italian in the code and are quoted as such below:
> the parameter spreadsheet `Parametri`, the label styles `numero`/`nome`/`numero_nome`/`nessuna`,
> and the panel labels (e.g. "Piano ClaudeCAD", "Altre operazioni").

## Contents

| Path | Role |
|---|---|
| `addon/ClaudeCAD/InitGui.py` | starts the RPC server 2 s after the GUI opens |
| `addon/ClaudeCAD/claudecad_rpc.py` | XML-RPC server; queue on the Qt main thread, time limits, `status`, reload |
| `addon/ClaudeCAD/claudecad_state.py` | session code and transaction numbering (not reloaded) |
| `addon/ClaudeCAD/claudecad_ops.py` | operations on document, Sketcher, PartDesign, files, view, plan |
| `addon/ClaudeCAD/claudecad_drawing.py` | TechDraw drawings |
| `addon/ClaudeCAD/claudecad_assembly.py` | assemblies with joints (FreeCAD 1.1 Assembly module) |
| `addon/ClaudeCAD/claudecad_gears.py` | involute gears |
| `addon/ClaudeCAD/claudecad_exploded.py` | exploded views (native command of the Assembly workbench) |
| `addon/ClaudeCAD/claudecad_panel.py` | "Piano ClaudeCAD" (ClaudeCAD plan) panel (PySide) |
| `mcp_server/claudecad_mcp.py` | MCP server (`mcp` SDK 1.x or 2.x) |
| `tests/run_tests.py` | headless tests to run with `FreeCADCmd.exe` |

## FreeCAD 26.3 (0.12.0)

FreeCAD 26.3 is the version previously called 1.2; FreeCAD has adopted year-based
numbering. The addon and the server are the same for 1.1 and 26.3: where
FreeCAD behaves differently, the addon takes a path that works with
both.

**Verification**
- 26.3 RC3 on Windows (26.3.0, build of 27/11/2026): 420/420 headless tests.
- 26.3 development build of 16/9/2026 on Linux (conda-forge): 420/420 headless and
  450/450 with the GUI.
- 1.1.3 for Linux with the same files: 420/420 and 450/450.
- The RC3 source was checked for every difference found.

**Differences handled**
- **TechDraw page.** Double-clicking opens the page only if TechDraw's preferences
  enable switching workbench on click. With no page open, the 26.3 PDF export
  closes FreeCAD. The addon opens the page with the ViewProvider's `show()`.
- **Drawing screenshot.** With the tested build, `TechDrawGui.getSceneForPage`
  fails to return the scene to Python ("Failed to wrap object"). In that case
  the addon takes the scene from the graphics view of the page's tab.
- **Parameters after reopening.** After reopening a file, a sketch on a
  datum plane was not recomputed when the `Parametri` sheet changed.
  `set_parameter` and `try_parameters` mark the objects that use the parameter
  for recompute.
- **Joint references.** FreeCAD 26.3 swaps a joint's references to put the
  grounded part first. The motion of the parts does not change.

**First start and use**
- **First start.** FreeCAD 26.3 asks what to do with the 1.1 configuration:
  copy it, share it or start from scratch. With "Copy",
  `%APPDATA%\FreeCAD\v26-3` is created. On Windows the ClaudeCAD junction is copied as a
  junction to the same addon (verified). The installer checks the Mod folder of
  every version anyway.
- **One version at a time.** Both use port 9877 for Claude, so only one version
  must be open at a time.
- **Files saved with 26.3.** A file saved with 26.3 must not be reopened with 1.1.
- **Connected version.** The `version` tool reports the version and build of the
  connected FreeCAD, and warns if the version is not among the tested ones.

## Tools (87)

| Group | Tools |
|---|---|
| State | `version`, `get_state`, `sketch_status`, `recompute` |
| Document | `new_document`, `list_documents`, `set_active_document`, `create_body`, `create_datum_plane` |
| Bodies | `set_body_placement`, `find_faces`, `align_bodies`, `check_interference` |
| Sketch | `create_sketch`, `add_geometry`, `add_constraints`, `set_datum`, `delete_constraints`, `delete_geometry` |
| Features | `pad`, `pocket` (also `through_all`), `edit_feature`, `revolve`, `groove`, `hole` |
| Edges | `find_edges`, `fillet`, `chamfer` |
| Advanced features | `thickness`, `draft`, `loft`, `sweep`, `helix` |
| Text | `add_text`, `edit_text` |
| Patterns | `linear_pattern`, `polar_pattern`, `mirror` |
| Files | `save_document`, `export` (STEP, STL) |
| Parameters | `set_parameter`, `get_parameters`, `link_to_parameter`, `unlink_parameter`, `delete_parameter`, `promote_to_parameters`, `try_parameters` |
| Plan | `update_plan`, `set_step_status`, `get_plan`, `rollback_to_step`, `restore_rolled_back_steps` |
| Drawings | `create_drawing`, `set_title_block`, `find_view_edges`, `add_dimension`, `auto_dimension`, `add_section`, `drawing_layout`, `move_dimension`, `export_drawing` (PDF, SVG, DXF), `delete_drawing` |
| Other | `undo`, `screenshot` (also of a drawing: `view="page"`) |
| Robustness | `status`, `reload_addon` |
| Tree | `rename_object`, `set_visibility` |
| Assemblies | `create_assembly`, `add_part`, `ground_part`, `add_joint`, `solve_assembly`, `get_assembly`, `bill_of_materials`, `drive_joint`, `set_joint_limits`, `create_assembly_drawing` |
| Gears | `add_gear`, `gear_pair`, `couple_joints` |
| Deletion | `delete_objects`, `delete_joints`, `remove_part` |
| Exploded views | `create_exploded_view`, `get_exploded_view`, `edit_exploded_view` (plus `screenshot` and `create_assembly_drawing` with `exploded`) |

Every operation that modifies the document is a transaction: a single
*Undo* reverts it entirely.

## Parameters (`Parametri` sheet)

Each document can have a `Parametri` spreadsheet (column A name,
B value with alias, C description). Sketch dimensions and feature
properties (e.g. `Pad.Length`) are linked to parameters with expressions such as
`Parametri.spessore` or `Parametri.larghezza / 2`.

- `promote_to_parameters(sketch)`: creates a parameter for each named dimension and links it.
- `set_parameter`: creates or modifies a parameter and recomputes the model.
- `set_datum` and `edit_feature` refuse to modify a linked dimension:
  change the parameter, or unlink it with `unlink_parameter`.
- `delete_parameter` refuses to delete a parameter in use, unless `force=true`.
- The sheet is a normal Spreadsheet: it can also be edited by hand in FreeCAD.

## Phase 4 features

- `revolve` / `groove`: axis `sketch_v`, `sketch_h` (sketch axes) or `X`, `Y`, `Z` (Body axes).
- `find_edges(where)`: edges of the current solid filtered by geometry
  (`type`, `parallel_to` for lines, `axis` for circles, `x`/`y`/`z`, limits
  `x_min`…`z_max`, `radius`, `length`). `EdgeN` names change after every
  feature: `fillet` and `chamfer` must always be preceded by `find_edges`.
- `hole`: one hole for each circle of the sketch; free diameter or ISO thread
  with pitch (`M6x1.0`). The thread is not modelled: the hole is at the tap-drill
  diameter and the thread stays in the properties. Counterbore and countersink.
  Flat bottom.
- `linear_pattern` (one or two directions, extent or spacing), `polar_pattern`, `mirror`.
- Radii, chamfers, diameters and number of copies are linked to parameters with `link_to_parameter`.

## Advanced Part Design features (0.9.0)

Behaviour measured on FreeCAD 1.1.3 (automated tests):

- `thickness(faces, thickness_mm, inward, join)`: shell. The given faces (from
  `find_faces`) become openings. `inward=true` (default) hollows inwards and
  the overall size does not change (40×25×10 block open on top, walls 2: 3952 mm³);
  `inward=false` adds the walls outside (44×29×12). FreeCAD calls the inward
  direction `Reversed`. `join`: `arc` or `intersection`. Impossible thickness → rolled back.
- `draft(faces, angle_deg, neutral, reversed)`: draft. Neutral plane: origin plane,
  datum plane or `FaceN`. Positive angle: the faces narrow moving away from the neutral
  plane; `reversed` widens them.
- `loft(sections, ruled, closed, subtractive)`: at least two sketches of the same Body,
  in order (the first is the profile).
- `sweep(profile, path, path_edges, mode, transition, subtractive)`: PartDesign Pipe.
  The profile goes at the start of the path and perpendicular to it; without `path_edges` all
  the edges of the path sketch are used. `frenet` for helical paths.
- `helix(profile, axis, pitch_mm, height_mm, turns, left_handed, subtractive)`: two of
  pitch, height and turns. A pitch not larger than the profile's size along the axis
  gives intersecting turns that FreeCAD 1.1.3 still reports as valid: the command
  refuses them before creating the feature. It does not replace the threads of `hole`.
- Thicknesses, angles, pitches and heights are linked to parameters (`Value`, `Angle`,
  `Pitch`, `Height`, `Turns`) and appear in `get_state`.
- Ribs do not exist in FreeCAD 1.1 Part Design: they are modelled with a
  pad of a closed profile.

## Text on 3D (0.9.1)

`add_text` creates a **ShapeString** (Draft workbench) inside the Body, attached to an
origin plane or a datum plane, and uses it as the profile of a **Pad** (embossed,
`mode="emboss"`) or of a **Pocket** (engraved, `mode="engrave"`).

- Position: `x`, `y` in the plane, alignment `align` (left/center/right) and `valign`
  (bottom/middle/top, on the real height of the letters), `offset_mm` along the normal
  (the height of the face), `angle_deg`. The text reads correctly when looking at the plane from the
  normal side; for a face pointing the other way use `mirror=true` (verified:
  bottom of the part with embossing downwards; front wall with `XZ_Plane` without
  `mirror`).
- Font: default **osifont**, included in FreeCAD
  (`data/Mod/TechDraw/Resources/fonts/osifont-lgpl3fe.ttf`); or a path or the
  name of an installed font (`arial` → `C:\Windows\Fonts\arial.ttf`). Closed
  outlines are required: single-stroke engraving fonts do not work.
- Checks: embossing must add material and engraving must remove it, otherwise
  the operation is rolled back with the cause (wrong offset or plane facing the
  part); if the text goes outside the part's bounding box there is a `warning`. The response
  reports the real width and height of the text.
- `edit_text`: text, height, depth, position, rotation, font. Height
  (`ShapeString.Size`) and depth (`Length`) can be linked to parameters.
- The letters are B-splines and segments: `auto_dimension` does not dimension them as holes.
- Planar surfaces only: text wrapped on a cylinder is not supported.

## Screenshots without animation (0.9.1)

With navigation animations enabled (FreeCAD default) `screenshot` could
save the image halfway through the rotation: a tilted "top" view, observed
after an isometric view. Animations are now suspended during the view change.

## Exploded views (0.11.2)

FreeCAD 1.1 has the "Create Exploded View" command in the Assembly workbench. The addon creates
the same native objects: the view lives in the assembly's "Exploded Views" group, each
offset is a "Move" object (type Normal or Radial) and the view can also be edited by
hand with a double-click. FreeCAD's module (`CommandCreateView`) can only be imported with
the graphical interface: without GUI these tools respond with a clear error.
Verified on FreeCAD 1.1.3 for Linux, inside the GUI:

- **The assembly stays assembled.** The exploded configuration is computed without moving the
  parts (FreeCAD's `_calculateExplodedPlacements`).
- **`create_exploded_view`**:
  - `auto` (axis and gap): the grounded part stays still, the others stack along
    the axis; copies of the same Body at the same height move together;
  - explicit `moves`: translation, rotation around a centre (default: the centre
    of the parts after the previous offsets) or radial;
  - reports interferences in the exploded configuration (excluding those already present when
    assembled between parts that do not move relative to each other), the offset of each part,
    exploded and assembled bounding box;
  - with a radial offset, parts coaxial with the centre stay still, and the
    report says so.
- **Labels:** `numero` (number), `nome` (name), `numero_nome` (number and name; BOM numbers), `nessuna` (none) or
  free texts per part or Body, saved in the view (`ClaudeCADLabels` property).
- **`screenshot(exploded=...)`**:
  - explodes the assembly and shows the explosion lines;
  - adds the labels as annotations (`App::AnnotationLabel`, facing the
    screen, with a leader line);
  - hides the joint symbols, captures and reassembles;
  - everything happens in a transaction that is then aborted: undo, log, objects and modified
    flag stay unchanged.
- **`create_assembly_drawing(exploded=...)`**:
  - the isometric's source is the exploded view; TechDraw draws it with
    `getExplodedShape`, while the orthogonal views stay assembled;
  - the balloons point to the parts in their exploded position;
  - `balloon_text`: number, name, number_name or labels; non-numeric texts
    have the rectangular frame;
  - `zones=true`: sheet grid reference (e.g. C5, from the markers of the
    ISO 5457 templates) for each balloon and a Zone column in the bill of materials.
- **Editing and deletion:**
  - `edit_exploded_view`: adds or removes offsets, redoes the automatic layout, changes the
    labels;
  - `delete_objects` deletes the view with its offsets, and refuses if the view is
    the source of a drawing;
  - a single offset cannot be deleted with `delete_objects`;
  - `remove_part` removes the part from offsets and labels;
  - deleting the assembly also deletes its exploded views.
- **Manual test:** the installer's automated tests run without GUI and skip this
  part; the manual test is in [`tests/EXPLODED_VIEWS_MANUAL_TEST.md`](tests/EXPLODED_VIEWS_MANUAL_TEST.md).

## Deleting objects, joints and parts (0.11.1)

Before 0.11.1 the assistant could only delete sketch constraints and geometry,
parameters and drawings: an assembly joint created before a FreeCAD restart could
only be removed by hand. Verified on FreeCAD 1.1.3:

- **`delete_objects(names, with_dependents, preview)`**: features, sketches, datum planes,
  texts, whole Bodies (with origin and content), whole assemblies (joints and Links; the Bodies
  stay and become visible again). A feature in the middle of the history is removed with
  `Body.removeObject`, which reconnects the next one to the previous one (`BaseFeature`) and
  moves the Tip if needed. Dependencies are the other objects' own links
  (profile, support, references such as the edges of a fillet, expressions,
  drawing sources, Links): the history link alone (`BaseFeature`),
  which FreeCAD lists among the users, does not block. With dependencies it refuses and
  lists them, unless `with_dependents`. `preview=true` runs in a transaction that is aborted
  and reports objects, volumes before/after, errors and sketches or planes left unused
  (`left_unused`). It refuses the Parametri sheet, drawings, assembly joints and Links, and origins.
  A deletion that leaves new errors is rolled back like any other operation.
- **`delete_joints`**: joints and grounding; removes the `couple_joints` couplings
  that used them, solves and reports the free parts.
- **`remove_part`**: removes a Link; with joints it refuses, unless `with_joints`; the Body
  becomes visible again if no other Link uses it.
- Working rule: preview and explicit confirmation before every deletion.

## Gears (0.11.0)

Uses the involute gear **included in Part Design** (`InvoluteGearFeature.py`):
no external addon. Verified on FreeCAD 1.1.3:

- **`add_gear`**: one gear per empty Body, centred on the origin, Z axis. External
  or internal teeth (ring gear with a `rim_mm` ring), round or hexagonal bore, profile
  shift (`ProfileShiftCoefficient`), helical or **herringbone** teeth. The herringbone
  is two `AdditiveHelix` (or `SubtractiveHelix` for the ring gear) features of the gear's
  profile, from mid-height with opposite hands: a single valid solid, with the same volume
  as the spur gear. FreeCAD's right-hand helix rotates the profile counter-clockwise
  going up. Diameters measured on the profile; undercut warning below
  2(1−x)/sin²α teeth.
- **`gear_pair`**: centre distance m(z1+z2)/2 (ring gear: m(z2−z1)/2) and **phase found by measurement**:
  2D sections of the gear at the lower height, rotation of gear2 over one pitch at 60
  positions plus bisection of the edges of the non-overlapping interval; the gear
  goes to the centre of the interval. The width of the interval is the backlash (`backlash_mm`
  on the pitch circle); `flank_clearance_mm` is the minimum distance between the flanks; then the
  3D solid check. The measured backlash matches the theoretical
  2·|x|·m·tan α per gear (test). With ring gears the computation is limited to the contact
  zone. Checks: same module and pressure angle, helix hands (external
  opposite, internal equal), ring gear with at least 8 more teeth than the gear.
- **`couple_joints`**: FreeCAD's solver does not couple mechanical joints (0.10.0),
  so the ratio is applied by `drive_joint`, also in chains. The automatic ratio
  (−z1/z2, with a ring gear +z1/z2) is converted into joint positions **by measurement**:
  the gear is rotated by 1° and the change in the joint position is read. Test: with the
  right ratio the travel has no tooth collisions, with the wrong sign it does.
  The `ClaudeCADCoupledTo` and `ClaudeCADRatio` properties of the driven joint are saved
  in the file.
- Not handled: bevel gears, worm gears, racks (Part Design does not
  generate them).

Herringbone planetary test case (m 1.5; sun and planets 18 teeth, ring 54; 25°;
x = −0.2 / +0.2; helix 30°; 12 mm high; Ø 94.8 mm): planets assemble without adjustment
((zs+zc)/3 integer), backlash 0.56 mm, 0.25 mm between the flanks in the section and
0.224 mm in the solid; rotating the sun with the planetary kinematics the backlash
stays constant and there are no interpenetrations.

## Assemblies: motion, limits, assembly drawing (0.10.0)

Behaviour verified on FreeCAD 1.1.3 for Linux (the tests accept only what has been
measured; on Windows the solver has already behaved differently, see 0.7.0).

- **`drive_joint`** moves a Revolute (degrees), Slider (mm) or Cylindrical
  (`motion`) joint. It moves the moving part **and all downstream parts** along the degree of
  freedom, then solves and verifies: moving only the moving part, the solver
  pulls it back towards the parts fixed to it. Positions are absolute (part 2
  relative to part 1 of the joint; the current one is in `get_assembly`).
  - `value`: position kept, can be undone (`keep=false` to just try).
  - `start`, `end`, `steps`: stepped travel with the new interferences at each step, the
    first collision with the contact point refined by bisection (`contact_at`)
    and the free travel (`free_range`); at the end the assembly returns to its start and the
    undo history stays unchanged (a "prova" (trial) entry in the log).
  - If the grounded part is the second reference of the joint, part 1's side moves.
    With closed chains the position reached depends on the solver (`reached`).
- **`set_joint_limits`** writes the limits into FreeCAD's joint properties
  (`EnableAngleMin`, `AngleMax`, `LengthMin`…), also linked to parameters.
  `asm.solve()` **does not enforce them** (with a 60° limit a position at 100° is accepted with
  code 0): `drive_joint` enforces them, and `get_assembly` reports `outside_limits`.
- **FreeCAD mechanical joints not exposed** (since 0.11.0 there is `couple_joints`): with a Gears joint between two revolute wheels,
  rotating the first and solving, the second stays still; the simulation API cannot be
  imported without the graphical interface. Deferred to the gears phase.
- **`create_assembly_drawing`**: drawing with the assembly parts as the source of the
  views (default Front, Top and isometric, A3), `DrawViewBalloon` balloons on the isometric
  (one per item, on a visible point of the part, outside the view frame) and a
  `DrawViewSpreadsheet` bill of materials in the band to the left of the title block. The bill of materials
  sheet is drawn in units of 25.4/96 mm. Bill of materials and balloons do not update
  by themselves: `delete_drawing` (which also removes balloons, table and sheet) and recreate.
- `drive_joint` calls the solver in the open FreeCAD, without the trial in a separate
  process used by `add_joint`: it moves joints that have already been verified.

## Plan and panel (phase 3)

- The plan lives in the document metadata (`Meta["ClaudeCAD.plan"]`, JSON) and is
  saved in the `.FCStd`. FreeCAD's undo does not modify it.
- **Piano ClaudeCAD** (ClaudeCAD plan) panel (*View → Panels*): tree of steps with a status symbol and
  colour (○ planned, ⟳ in progress, ✔ done, ✖ error, – skipped);
  status, linked objects and notes in the hover tooltip.
  It appears by itself when the document has a plan.
- Click on a step: selects the objects in the 3D view.
- Context menu **Annulla dal passo N in poi…** (undo from step N onwards, with confirmation): undoes the
  operations since the start of that step. Claude's operations are numbered
  in the history with a session code (`Claude#<session>-N: ...`) and each
  step records its first operation: the rollback goes exactly back to
  there, detects manual changes (asks for a second confirmation) and refuses if
  that operation is no longer in the history (reopened document, previous
  FreeCAD session, undo limit).
- A step can be rolled back only if it was set `in_progress` before running it.
- Context menu **Ripristina i passi annullati** (restore rolled-back steps): right after a rollback
  it redoes the operations with *Redo* and puts steps, statuses and objects back as they were.
  It is disabled (with the reason in the tooltip) if after the rollback the
  model or the plan changed and the *Redo* history no longer matches.
  From chat: `restore_rolled_back_steps`.

## Plan phases and operation log (0.8.0)

Before 0.8.0 the panel was only updated when the plan changed: operations
done without a step in progress did not appear, and on a resumed document with a
completed plan `update_plan` refused the new plan (completed steps cannot be removed).

- **Log**: every Claude operation that modifies the model (successful, automatically
  rolled back or failed), undos, step rollbacks and restores, and
  saves go into `Meta["ClaudeCAD.log"]` (last 200 entries, saved in the file).
  Like the plan, the metadata do not follow undo and do not create transactions: step
  rollback does not change. Exports and screenshots are not logged (they do not modify the
  document); neither are manual changes.
- **Panel**: in each step's tooltip, the operations performed during the step;
  **Altre operazioni** (other operations) group with those outside steps (↺ automatically rolled back,
  ✖ not executed, the message in the tooltip); **Fasi precedenti** (previous phases) group (collapsed,
  read only); at the bottom, the latest operation. The panel also appears by itself
  on a document without a plan, at the first logged operation.
- **Phases**: `update_plan(..., new_phase=true)` archives the current plan in
  `Meta["ClaudeCAD.plan_history"]` and opens a new one (phase 2, 3…). If the current plan
  is completed (no planned or in-progress step) and the new steps do not keep it, the
  new phase opens by itself; if it is not completed the refusal suggests `new_phase`.
  Steps of previous phases cannot be rolled back from the panel.
- `get_plan(log_limit=20)` also reports the phase, previous phases and the latest operations
  of the current phase: the server instructions ask to call it first on a
  resumed document.
- `save_document` clears the GUI's modified flag: in FreeCAD 1.1.3 saving
  through the API does not, and after a save by Claude FreeCAD asked to
  save on close (and `get_state` reported `unsaved_changes`). A log entry
  written after the save (rolled-back operation, undo) marks the
  document as modified again: the log is part of the file.

## Requirements as relations and parameter trials (0.8.1)

A case that came up while preparing the course: a plate with holes "10 mm from the edges", with the
hole positions as independent parameters and the pattern extent as a number.
With `lunghezza` (length) 140 the model was valid, but the holes ended up 20 mm from the short sides.

- **Rule**: position requirements are linked to parameters with expressions
  (`foro_x = lunghezza/2 - 10 mm`, `Schiera.Length = lunghezza - 20 mm`). Units
  are mandatory: `lunghezza/2 - 10` is refused (*Unit mismatch*) and rolled back.
- **`try_parameters({name: value, …}, body)`**: sets the parameters in a transaction,
  recomputes, measures and always rolls back. For each Body it reports volume, bounding box and complete
  cylindrical holes (centre, axis, diameter, distance of the centre from the sides
  of the bounding box `x-`/`x+`/`y-`/`y+` and the minimum), before and during the trial, plus errors and
  probable cause if the change would break the model. The model, the sheet and the
  undo history stay unchanged (`restored`); the trial appears in the log (?).
  Distances are from the sides of the bounding box, not from the profile: with non-rectangular
  outlines they must be read carefully.
- **Unused parameters**: `get_parameters` reports `unused`; `link_to_parameter`
  on an already linked dimension reports `now_unused` (e.g. `foro_x` after linking
  to `lunghezza/2 - 10 mm`).

## Multiple bodies in the same document (0.5.4)

- Rule: with "on the active document" in the request Claude adds a Body to the
  active document; without it, it creates a new document.
- `set_body_placement`: absolute position (x, y, z, rotation around X/Y/Z).
  Can be linked to parameters: `link_to_parameter(body, "Placement.Base.x", "interasse")`
  (also `.y`, `.z`, `Placement.Rotation.Angle`).
- `find_faces`: faces with outward normal (planar) or axis and radius (cylindrical).
- `align_bodies` (static: does not follow later changes of the fixed body):

  | moving reference → fixed | result | `offset_mm` |
  |---|---|---|
  | circle → circle | coaxial, centres coincident | along the normal |
  | plane → plane | faces in contact | gap between the faces |
  | circle → plane | circle resting on the face | distance |
  | cylinder → cylinder | coaxial, axial position unchanged | along the axis |
  | line → line | same line | along the edge |

  For circles and planar faces the direction is the body's outward normal
  (for a circle, that of the adjacent planar face): "contact" means
  faces against each other; `flip=true` makes them point the same way.
- `check_interference`: common volume and minimum distance between two Bodies.

## Drawings (0.6.0)

- `create_drawing(body, template, views, scale, projection, hidden_lines, isometric)`:
  page with an ISO 5457 template (default `A4_Landscape_ISO5457_minimal`), view
  group (default Front, Top, Right; European projection `First angle`), hidden
  lines, optional isometric view. Fills in title (the Body's label), author,
  date and scale and clears the template's sample values.
- **Layout**: views sit on a grid (columns and rows according to the
  projection) with 22 mm between views for dimensions. The `auto` scale is the largest
  of the ISO 5455 series (…, 2:1, 1:1, 1:2, 1:5, 1:10, …) that fits the usable area:
  the drawing area minus the band of the title block and the labels above it.
  Sizes are computed from the solid, not from the drawn view.
- **Author**: the addon's `Author` preference, otherwise the author set in
  FreeCAD (*Preferences → General → Document*), otherwise "Kore Anodos".
  ```python
  App.ParamGet("User parameter:BaseApp/Preferences/Mod/ClaudeCAD").SetString("Author", "First Last")
  ```
- `set_title_block`: convenience names (`title`, `author`, `date`, `material`,
  `drawing_number`, `revision`, `approved_by`, `document_type`, `tolerances`)
  mapped to the template fields; `fields` for the original names.
- `find_view_edges`: the view's `EdgeN` edges in unscaled 2D coordinates
  (origin at the centre of the view). Indices follow TechDraw's order:
  visible edges first, then hidden ones.
- `add_dimension` (Distance, DistanceX, DistanceY, Radius, Diameter, Angle) and
  `auto_dimension` (overall sizes, one diameter per hole size with "4×",
  radii on request). The returned value is computed from the view geometry.
  Labels are placed outside the view in successive rows; `move_dimension`
  moves them.
- **Threaded holes (0.6.1)**: circles belonging to a Hole feature with a
  thread are recognised (`find_view_edges` → `thread`) and dimensioned with the
  ISO designation: `M8` for coarse pitch, `M10×1` for fine pitch, with the
  number of holes (`4× M8`). The thin 3/4 arc at the nominal diameter is added
  (ISO 6410). At small scales the arc almost coincides with the tap-drill
  circle (for M8 at 1:2 the difference is 0.3 mm on paper). Blind holes:
  designation without depth, reported in `warnings`. Not covered: holes
  copied by patterns or mirrors.
- FreeCAD 1.1 gives cosmetic edges created from Python the line type of the
  `CenterLineStyle` preference (dashed) and ignores the style passed: the addon
  sets the preference to "continuous" only while creating the arc.
- **Distances between circles**: TechDraw measures the distance between two circles from edge to
  edge (104 − 6.8 = 97.2 for two M8 holes). `add_dimension` adds a vertex
  at the centre of each circle and dimensions between the centres (`refs_used`).
- **Dimension placement**: each dimension goes in the first free row on its side,
  computed from where the dimensions actually are (it stays correct after undo or
  deletions). Diameters and radii go below the view with leader lines at
  45° outwards. The space between views and towards the borders takes into account the
  existing dimensions: after `add_dimension` and `auto_dimension` the drawing is re-laid out
  if needed (`scale_changed` if the scale changes). `drawing_layout` also reports
  labels outside the area, on top of another view or overlapping each other.
- `add_section(view, direction, origin, label)`: hatched section, placed
  in the free cell next to the view that allows the largest scale.
- `drawing_layout(page)`: frames and problems (views outside the area, overlapping or
  less than 11 mm apart); with `scale` it re-lays out and updates the title block. Dimensions
  follow the model (`set_parameter`), the layout does not: after changes to the
  overall sizes call `drawing_layout(page, "auto")` again.
- `export_drawing`: PDF and SVG require FreeCAD's GUI; DXF also works
  from `FreeCADCmd`. Same writing rules as `export`.
- With the GUI, TechDraw computes hidden lines in a separate thread and skips a
  recompute that arrives while the thread is working (the view stays, for example, at
  the previous scale). The addon waits for the computation to finish and, if the geometry is not
  consistent with the expected size, forces a new recompute.
- Templates other than ISO 5457 (for example `A4_Landscape_TD`): the title block
  is not recognised and the layout does not avoid it (`create_drawing` reports this).

## Diagnosis and automatic rollback (0.6.2)

- Every operation that modifies the model records the state of every
  object at the start and, after recompute, compares it: the response reports in `recompute`
  the new errors, the resolved ones and the pre-existing ones, the volumes of the Bodies that
  change and the **probable cause** (the first object in error that does not depend
  on other objects in error). For a sketch the cause includes degrees of freedom
  and conflicting or redundant constraints.
- If the operation introduces new errors, the transaction is **rolled back**: the
  model returns to its previous state and the response contains `rolled_back: true` with the
  diagnosis. This also applies to a valid feature that breaks something further downstream and
  to a constraint that conflicts.
- `set_parameter`, `set_datum` and `edit_feature` accept `allow_errors=true` for
  an intended intermediate state (for example two parameters to change one after
  the other); the response then has `ok: false` and the errors in `recompute`.
- TechDraw objects do not trigger a rollback (with the GUI their state
  can be transient): their errors are reported in `drawing_errors`.

## Assemblies with joints (0.7.0)

Built on the FreeCAD 1.1 Assembly module. Flow: `create_assembly` → `add_part` for each
Body → `ground_part` on the reference part → `add_joint` → `get_assembly`.

- **Parts.** Each Body enters as an `App::Link` (labels `Name_1`, `Name_2`… for multiple
  copies of the same Body). The Body stays editable, is hidden, and the
  part's position is the Link's `Placement`. Joint references are the
  `FaceN`, `EdgeN`, `VertexN` names from `find_faces`/`find_edges` on the Body.
- **Joints.** Fixed, Revolute, Cylindrical, Slider, Ball, Distance, Parallel,
  Perpendicular, Angle. Distances and angles accept a parameter or
  an expression: the assembly follows the `Parametri` sheet. Joints also follow
  changes to the parts (FreeCAD solves the assembly at every recompute).
- **FreeCAD 1.1.3's solver is not reliable** (verified):
  - `solve()` can return 0 ("solved") while leaving a joint violated. Every
    joint is therefore **verified geometrically** after solving
    (distance between the reference frames of the two elements, angle between the axes;
    for Distance between planar faces, distance along the normal). Combinations that cannot be
    verified are reported as such. A joint violated by an operation
    (even by a `set_parameter`) makes it roll back, like errors in the parts.
  - Some joints **crash FreeCAD** inside the solver (for example
    Distance between two circular edges). For this reason every new joint is first
    tried in a separate `FreeCADCmd` on a copy of the document (about 1 s):
    if that process crashes or the joint turns out violated, the joint is
    refused and the open document is not touched. Distance between two circles is
    refused immediately. The crash was reproduced on FreeCAD 1.1.3 for Linux; on
    Windows (same version) the test case does not crash. The refusal stays as a
    precaution; since 0.9.0 the detection test simulates the crash, so it is
    the same on every platform. On Windows the same case makes the solver fail
    (code -1) with a joint that cannot be verified: since 0.9.0 a joint is
    refused when the solver finds no solution and the geometric check
    does not confirm it.
- `get_assembly`/`solve_assembly`: joints with their verification, parts not connected to the
  grounded part, interferences between all pairs of parts.
- `bill_of_materials`: position, quantity, volume for each Body.
- Not yet: mechanical joints (gears, screw, belt, rack and pinion),
  joint motion with collision checking, assembly drawing, parts from
  other files.

## Response times and drawings with many dimensions (0.6.4)

Measurements on a shaft with 11 dimensions in the front view (FreeCAD 1.1.3, GUI):

- **Recomputing a view with dimensions.** Recomputing a view also recomputes
  all its dimensions: about 28 s with 11 dimensions, versus 0.1 s without dimensions.
  Assigning a position or scale to a view, *even with the same value*, is enough to
  mark it for recompute. Up to 0.6.3 every `add_dimension` reassigned scale and
  positions (re-layout) and took about 40 s; since 0.6.4 only what changes is
  assigned and after dimensioning **the views are not moved**: if more
  space is needed, the response contains `layout_warning` with the problems and
  `drawing_layout(page, "same")` repositions the views at unchanged scale.
  Result: `add_dimension` 0.2–0.4 s, `auto_dimension` 0.5 s.
- **Claude app limit.** The app stops waiting for a tool after about
  60 s (beyond 30 s it is not reliable). During a long recompute FreeCAD runs
  C++ code without releasing the Python lock: the addon cannot respond until
  it has finished, not even to `status`. The limit is therefore in the **MCP server** (a separate
  process): each call starts in a thread and, if it has not finished after 30 s, the
  tool responds `running` with a `ticket`; the call goes on and
  `status(ticket)` waits up to 25 s and returns its result. If FreeCAD
  is busy, `status` says so in the `freecad` field.
- Every result reports `elapsed_s`; operations over 5 s are written to the
  Report view.
- The frame of a drawing created on another PC (non-existent path) is
  read from the copy included in the document or from the template with the same name.
- `delete_drawing` no longer deletes the layout data: after an undo the restored
  drawing stays usable.

## Limits found on a complex part (0.6.3)

- **Degenerate edges.** Where several fillets meet at a vertex OpenCascade
  creates zero-length edges without a curve: reading their curve makes FreeCAD fail
  ("undefined curve type"), and up to 0.6.2 a single such edge blocked all of
  `find_edges`. They are now skipped (`degenerated_skipped`) and every unknown type
  becomes `other`. New types: `ellipse`, `bspline` edges; `cone`,
  `sphere`, `torus`, `bspline` faces. Same protection in `find_faces`, `align_bodies`
  and in view edges.
- **Concentric circles.** `auto_dimension` dimensions only the smallest circle of
  each centre (the hole); the rings of chamfers, countersinks and counterbores are listed
  in `concentric_not_dimensioned` (`include_concentric=true` to dimension them).
- **Scale.** After `add_dimension` and `auto_dimension` the views move to make
  room for the dimensions **at unchanged scale**; if they do not fit the response contains
  `layout_warning`. The scale changes only with `create_drawing` or `drawing_layout`.
- `rename_object` changes the label (Label), not the internal name;
  `set_visibility` shows or hides objects; `delete_drawing` deletes a drawing
  with views, dimensions and frame (can be undone).

## Queue, time limits and status (0.6.2)

- Calls go through a queue run on FreeCAD's main thread.
  **Queue wait** at most 30 s: if FreeCAD does not start the operation, the
  call is really cancelled (up to 0.6.1 it stayed in the queue and was executed
  later). **Execution** at most 120 s (300–600 s for drawings, dimensions,
  screenshots, exports and interferences): beyond the limit the response is
  `running` with a `call_id`, and the result is read with `status(call_id)`.
- `status` responds without going through the queue: version, whether the GUI responds (a
  heartbeat updated by the main thread every 30 ms), operation in progress and for how
  long, queued calls, outcome of the last 10 calls.
- The XML-RPC server serves several requests at once (one thread per request), so
  `status` responds even while another call is waiting.
- The MCP server checks the addon version before each call (without
  queueing), so it also notices a reload done from the panel.

## Reloading the addon (0.6.2)

- The `reload_addon` tool or, in the "Piano ClaudeCAD" panel, right click →
  **Ricarica ClaudeCAD** (reload ClaudeCAD). Reloads operations, drawings and panel without closing
  FreeCAD or the documents; refused if there are queued or running calls.
- Session code and transaction numbering live in
  `claudecad_state.py`, which is not reloaded: rollback and restore of
  plan steps also work for steps executed before the reload.
- `claudecad_rpc.py` (server and queue) and `InitGui.py` are not reloaded: if they change,
  FreeCAD must be restarted (the response says so). Moving from 0.6.1 to
  0.6.2 therefore requires a FreeCAD restart.
- If the MCP server also changes, the Claude app must be restarted with *Quit*.

## Version check

At the first call the MCP server checks that FreeCAD has loaded the addon
of its own version. If not, every tool stops without touching the
model and says which component is old:
- **old addon** → close and reopen FreeCAD;
- **old server** → close the Claude app with *Quit*, close any
  `claudecad` servers still running (see *Updating*), open a new chat.

`version` reports both versions (`addon` and `server`).

## Disk writing rules

- `save_document`, `export` and `export_drawing` write **only inside the working folder**,
  by default `C:\dev\cad-progetti`. Relative paths start from there; `..`,
  external absolute paths and links pointing outside are refused.
- Existing files are **not overwritten** without `overwrite=true`.
  Exception: `save_document` without a path saves to the file already associated
  with the document, if it is inside the working folder.
- To change the working folder, from FreeCAD's Python console:
  ```python
  App.ParamGet("User parameter:BaseApp/Preferences/Mod/ClaudeCAD").SetString("WorkspaceRoot", r"D:\other\path")
  ```

## Updating

The project is under git: **do not extract zips over this folder**, because
they would overwrite the `.git` folder and the local history.
Updates arrive as `claude-cad.bundle` files:

Since 0.6.2, if an update only touches the addon (operations, drawings, panel),
`git pull` followed by **Ricarica ClaudeCAD** from the panel (or `reload_addon`) is enough, without
closing FreeCAD. For everything else the full procedure is:

1. Close FreeCAD and the Claude app (*Quit* from the notification-area icon).
2. Apply the bundle (the working tree must be clean):
   ```powershell
   cd C:\dev\claude-cad
   git status
   git pull "$env:USERPROFILE\Downloads\claude-cad.bundle" main
   git log --oneline -3
   ```
3. Run the automated tests (next section).
4. Close any `claudecad` servers still running. The app starts one
   server per session and an already open session keeps using its own,
   even if the file has been updated:
   ```powershell
   Get-CimInstance Win32_Process -Filter "Name like 'python%'" | Where-Object CommandLine -like '*claudecad*' | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }
   ```
5. Reopen FreeCAD, then the Claude app, and open a **new chat**. In chat:
   *"use the claudecad version tool"*: `addon` and `server` must match.
6. If you use GitHub: `git push`.

The junction in `...\FreeCAD\v1-1\Mod\ClaudeCAD` points to this folder:
FreeCAD sees the updated files immediately. The MCP server's venv only needs reinstalling
if an update changes the dependencies (it will be stated in the commit).

## Automated tests

```powershell
# headless (1.1 or 26.3)
& "C:\Program Files\FreeCAD 26.3\bin\freecadcmd.exe" C:\dev\claude-cad\tests\run_tests.py
# inside the GUI: FreeCAD opens, runs the tests (about 10 minutes) and closes by itself;
# result in %TEMP%\claudecad_gui_tests.txt. FreeCAD must not already be open.
& "C:\Program Files\FreeCAD 26.3\bin\freecad.exe" C:\dev\claude-cad\tests\run_gui_tests.py
```

If FreeCAD is installed elsewhere, look for `FreeCADCmd.exe` in the `bin` folder
of the installation. The test uses a temporary folder and at the end prints
`420/420 test superati` (35 phase 1, 34 phase 2, 31 phase 4, 22 phase 3, 19 phases and log, 10 parameter trials, 20 advanced features, 20 text,
21 bodies, 42 drawings, 16 threads and dimensions, 24 robustness, 15 limits 0.6.3–0.6.4, 19 assemblies, 32 motion and assembly drawing, 32 gears, 27 deletion, 1 exploded views without GUI). Run inside FreeCAD's GUI the
same file runs 31 exploded-view tests instead of the headless one (450 in total).
The MCP server has a separate test, without FreeCAD (`tests/test_mcp_server.py`, 6 tests),
also run by the installer with the venv's Python. The queue tests use a server
on port 9898. Without GUI the PDF cannot be exported: the test checks that it is
refused. The graphical panel is not covered by the automated tests: it must be tested by hand.

## Installing and updating with the script

`install.ps1` performs all the steps (it can be rerun: it only changes what is needed):
checks (FreeCAD 1.1 and/or 26.3, Python 3.10+), closing leftover `claudecad` servers,
addon junction in the `Mod` folder of every version found, MCP server venv, working folder
with `CLAUDE.md`, registration in the Claude app and in Claude Code, automated tests with
every FreeCAD version found (versions other than 1.1 and 26.3 are skipped
with a warning).

```powershell
# first time: dry run without changes
powershell -ExecutionPolicy Bypass -File C:\dev\claude-cad\install.ps1 -DryRun
# install / update (Claude app closed with Quit)
powershell -ExecutionPolicy Bypass -File C:\dev\claude-cad\install.ps1
```

| Option | Effect |
|---|---|
| `-DryRun` | shows the actions without performing them |
| `-Uninstall` | removes junctions and registrations (does not touch models, working folder, venv) |
| `-Force` | if a real folder is in place of the junction, renames it to `.bak-…` |
| `-Workspace <folder>` | working folder (default `C:\dev\cad-progetti`) |
| `-FreeCADCmd <path>` | uses only this FreeCAD (if it is not in the standard location) |
| `-GuiTests` | also runs the tests inside the GUI, for each version (about 10 minutes each, FreeCAD closed) |
| `-SkipTests`, `-SkipDesktop`, `-SkipClaudeCode` | skip the corresponding steps |

The `claude_desktop_config.json` file is modified by `tools/claude_config.py`
(Python): it keeps all the app's preferences and saves a `.bak-…` backup.
The file is searched for in `%LOCALAPPDATA%\Claude-Data\claude_<id>\` (recent
versions of the app), then in `%LOCALAPPDATA%\Packages\Claude_<id>\LocalCache\Roaming\Claude\`
and in `%APPDATA%\Claude\`. If more than one exists, the most recent is used and the
others are reported. The script never creates the file: if it does not find it, open
the app, *Settings → Developer → Edit Config*, and rerun the installer. The folder
opened by *Edit Config* is the one the app actually uses.
The reference working rules are in `docs/WORK_RULES.md`; the script
copies them to `REGOLE_CLAUDECAD.md` in the working folder and creates `CLAUDE.md` only
if it does not exist (a customised `CLAUDE.md` is not overwritten).

With the script, updating becomes: `git pull` of the bundle, then `install.ps1`.

## FreeCAD 1.1 notes

- Symmetric extrusion uses `SideType = "Symmetric"`; `Midplane` is deprecated.
  The addon uses `SideType` if it exists, otherwise `Midplane`.
- Pocket cuts in the direction opposite to the sketch normal: if the material
  is on the other side, `reversed=true` or `symmetric=true` is needed.
- `LinearPattern` with a second direction: on a newly created feature FreeCAD
  1.1.3 initialises `Spacings2` to `0.0` (overlapping copies) instead of `-1.0`
  (overall spacing). The addon explicitly sets `Spacings`/`Spacings2` to `-1.0`.

## Next steps

- Extended bill of materials (native BOM command of the Assembly workbench, codes, materials).
- Dependency graph view; Addon Manager package.

## Recommended working rules (Project / CLAUDE.md)

Reference text: [`docs/WORK_RULES.md`](docs/WORK_RULES.md). It should also be copied
into the instructions of the "FreeCAD" Project in the Claude app.
