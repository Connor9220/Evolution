# SPDX-License-Identifier: LGPL-2.1-or-later
# SPDX-FileCopyrightText: 2026 Billy Huddleston <billy@ivdc.com>
# SPDX-FileNotice: Part of the Evolution add-on.

"""Headless tests for the Part workbench timeline."""

import unittest

import FreeCAD
import Part
import Sketcher  # noqa: F401  (registers Sketcher::SketchObject)

from freecad.Evolution import part, sources

V = FreeCAD.Vector


class TestPartTimeline(unittest.TestCase):
    """Box, Cylinder, Cut, Sketch (on the Cut's top), Extrusion, Fuse(Cut, Extrusion)."""

    def setUp(self):
        self.doc = doc = FreeCAD.newDocument("TimelinePart")
        box = doc.addObject("Part::Box", "Box")
        box.Length = box.Width = 20
        box.Height = 10
        cyl = doc.addObject("Part::Cylinder", "Cylinder")
        cyl.Radius = 3
        cyl.Placement.Base = V(10, 10, 0)
        cut = doc.addObject("Part::Cut", "Cut")
        cut.Base, cut.Tool = box, cyl
        doc.recompute()
        faces = cut.Shape.Faces
        top = max(range(len(faces)), key=lambda i: faces[i].CenterOfMass.z)
        sketch = doc.addObject("Sketcher::SketchObject", "Sketch")
        sketch.AttachmentSupport = [(cut, f"Face{top + 1}")]
        sketch.MapMode = "FlatFace"
        sketch.addGeometry(Part.Circle(V(3, 3, 0), V(0, 0, 1), 2))
        ext = doc.addObject("Part::Extrusion", "Extrude")
        ext.Base = sketch
        ext.LengthFwd = 5
        ext.Solid = True
        fuse = doc.addObject("Part::Fuse", "Fusion")
        fuse.Base, fuse.Tool = cut, ext
        doc.recompute()
        for obj in doc.Objects:
            obj.Visibility = obj is fuse
        self.o = {obj.Name: obj for obj in doc.Objects}

    def tearDown(self):
        FreeCAD.closeDocument(self.doc.Name)

    def shown(self):
        return {o.Name for o in self.doc.Objects if o.Visibility}

    def test_root_and_steps(self):
        for name in ("Box", "Sketch", "Cut", "Fusion"):
            self.assertEqual(part.model_root(self.o[name]), self.o["Fusion"])
        names = [o.Name for o in part.steps(self.o["Fusion"])]
        self.assertEqual(names, ["Box", "Cylinder", "Cut", "Sketch", "Extrude", "Fusion"])

    def test_visibility_by_gap(self):
        objs = part.steps(self.o["Fusion"])
        expect = {
            2: {"Box", "Cylinder"},
            3: {"Cut"},
            4: {"Cut", "Sketch"},  # the Sketch is attached to the Cut, it doesn't use it up
            5: {"Cut", "Extrude"},
            6: {"Fusion"},
        }
        for gap, names in expect.items():
            shown = part.visibility(objs, gap)
            self.assertEqual({n for n, s in shown.items() if s}, names, gap)

    def test_source_rolls_and_restores(self):
        self.o["Box"].Visibility = True  # the user's own choice must come back
        src = sources.PartSource(self.o["Fusion"])
        objs = src.items()
        self.assertEqual(src.gap(objs), 6)
        src.set_gap(objs, 3)
        self.assertEqual(self.shown(), {"Cut"})
        self.assertEqual(src.gap(objs), 3)
        src.set_gap(objs, 6)
        self.assertEqual(self.shown(), {"Fusion", "Box"})
        self.assertFalse(self.doc.UndoNames)

    def test_save_keeps_users_visibility(self):
        self.o["Box"].Visibility = True
        src = sources.PartSource(self.o["Fusion"])
        objs = src.items()
        src.set_gap(objs, 3)
        self.assertEqual(self.shown(), {"Cut"})
        src.suspend()  # before a save: the file gets the user's own visibility
        self.assertEqual(self.shown(), {"Fusion", "Box"})
        src.resume()  # after it: rolled back again
        self.assertEqual(self.shown(), {"Cut"})
        self.assertEqual(src.gap(objs), 3)

    def test_new_step_moves_the_end_and_restores(self):
        src = sources.PartSource(self.o["Fusion"])
        objs = src.items()
        src.set_gap(objs, 2)
        mirror = self.doc.addObject("Part::Mirroring", "Mirror")
        mirror.Source = self.o["Fusion"]
        self.doc.recompute()
        objs = src.items()
        self.assertEqual(src.root, mirror)
        self.assertEqual(src.gap(objs), 7)
        self.assertTrue(self.o["Fusion"].Visibility)

    def test_gui_path(self):
        self.assertEqual(part.gui_path(self.o["Cut"]), (self.o["Cut"], ""))
        group = self.doc.addObject("App::Part", "Part")
        group.addObject(self.o["Fusion"])
        self.assertEqual(part.gui_path(self.o["Fusion"]), (group, "Fusion."))


if __name__ == "__main__":
    unittest.main()
