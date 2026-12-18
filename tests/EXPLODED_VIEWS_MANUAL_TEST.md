# Manual test of exploded views (0.11.2)

The installer tests (`FreeCADCmd.exe`) run without a graphical interface: for exploded
views they only check that a clear error is returned without the GUI. This test is done
once in FreeCAD 1.1, opened normally, with Claude connected.

## 1. Test assembly (in chat)

> Create a new document with three Bodies: Flange (ring Ø80/Ø30, 10 mm high), Wheel
> (ring Ø50/Ø30, 8 mm high) and Pin (cylinder Ø30, 30 mm high). Make an assembly
> "Group" with the three parts, ground the Flange, Wheel resting on top of the Flange
> with a Revolute joint on the hole, Pin coaxial with a Fixed joint on the bottom of the Flange.

## 2. Automatic exploded view

> Create an automatic exploded view along Z with a 10 mm gap and `numero_nome` labels,
> then take an isometric screenshot of the exploded view.

Expected:
- Reported offsets: Pin +20 mm and Wheel +50 mm. The Flange is the fixed part.
- `interferences` empty.
- In the screenshot the parts are separated and joined by the dashed explosion lines.
- Each part has a label ("1 - Flange", "2 - Pin", "3 - Wheel") with its leader line.
- After the screenshot, in the FreeCAD window the assembly is assembled and there are
  no labels.
- The Edit → Undo list does not contain the screenshot.

## 3. FreeCAD's native view

In the tree, inside the assembly, open "Exploded Views" and double-click the
exploded view.
- FreeCAD's panel opens with the offsets and the exploded assembly.
- Close with **Cancel**: the assembly returns to its assembled state.

## 4. Exploded drawing

> Make the assembly drawing with the exploded view in the isometric, balloons with the
> labels and the Zone column in the bill of materials. Then a screenshot of the drawing.

Expected:
- The isometric is exploded; the Front and Top views are assembled.
- The balloons have the rectangular frame with "1 - Flange" etc. and point to the
  exploded parts.
- The bill of materials has the Zone column, with the same reference (e.g. D5) as the
  sheet zone where the balloon tip lies.

## 5. Editing and deletion

> Change the Pin's label to "Pin Ø30" and add a 30° rotation around Z to the Flange.

Expected: the other labels stay the same.

> Delete the exploded view (preview first).

Expected:
- With the drawing present the deletion is refused, because the drawing uses the view.
- After `delete_drawing`, the preview lists the view and its offsets; on confirmation,
  the view is deleted.

If something does not match, copy Claude's response and FreeCAD's Report view.
