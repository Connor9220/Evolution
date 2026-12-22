# Evolution

<img src="https://raw.githubusercontent.com/Connor9220/Evolution/main/freecad/Evolution/Resources/Icons/Evolution.svg" alt="Evolution icon" width="96" align="right">

A visual timeline of your model's evolution, along the bottom of the 3D view. It shows, in order:

- the active PartDesign Body's features, with the Body's Tip as the marker;
- with no active Body, the Part workbench model of the selected object: its finished result and
  everything it is built from, in creation order;
- with no active Body, the CAM Job of the selected object: its operations, each dressup chain
  shown together (needs the CAM workbench).

![Playing a Body's timeline from the first sketch to the finished part](docs/images/playthrough.gif)

Common to all three:

- Drag the marker, or use the buttons (start, back, play, forward, end), to roll back.
- The button after them sets the play speed: ½×, 1× or 2× (one step every 1, ½ or ¼ second).
- Icons past the marker are greyed, with a ruler under the icons.
- Suppressed features and inactive operations are greyed with a red strike line; a feature that
  fails to recompute gets a red tint.
- Hover an icon to highlight it in 3D; click to select it; double-click to edit it.
- Right-click for Edit, Roll to before/after, Show in tree, and Suppress (Body) or
  Activate/Deactivate (CAM).

Up close: features in the model, two suppressed ones with the red strike line, and the marker
with the rolled-back features greyed after it.

![The timeline up close](docs/images/timeline.png)

Rolled back halfway: the features past the marker are greyed and left out of the model. Hover
an icon for its name and state.

![Rolled back halfway](docs/images/rolled-back.png)

Two features suppressed: their icons get the red strike line, and the model loses the small
ribs they cut.

![Two features suppressed](docs/images/suppressed.png)

**Body.** Rolling back moves the Tip; one marker move is one undo step. Sketches the marker has
passed but no feature has used yet are shown. Where the Tip alone can't place the marker (just
past a sketch) it is kept in a hidden `EvolutionMarker` property on the Body. Dragging an icon
reorders features; a move that would put a feature before something it uses, or leave a feature
failing to recompute, is refused.

**Part model.** Rolling back only hides and shows objects: what each step made shows until a
later step uses it up. Nothing is written to the file and your own visibility comes back at the
end.

**CAM Job.** The marker stops between dressup chains and hides the paths past it, visibility
only. Dragging any icon of a chain moves the whole chain; a chain can't be split.

View > Timeline shows or hides it. It floats along the bottom of the active 3D view, over the
model, and isn't shown over other windows (drawings, spreadsheets, the CAM simulator). FreeCAD's
side panels in overlay mode end just above it. Its buttons and ruler take their colors from your
FreeCAD theme, and its icons follow FreeCAD's toolbar icon size.

## Install

Copy or clone this folder into FreeCAD's `Mod` folder and restart FreeCAD. It needs FreeCAD 1.1
or later.

## Tests

    FreeCADCmd tests/run_tests.py
