# SPDX-License-Identifier: LGPL-2.1-or-later
# SPDX-FileCopyrightText: 2026 Billy Huddleston <billy@ivdc.com>
# SPDX-FileNotice: Part of the Evolution add-on.

"""Headless tests for the timeline model: order, Tip moves and the reorder check."""

import unittest

import FreeCAD
import Part
import Sketcher  # noqa: F401  (registers Sketcher::SketchObject)

from freecad.Evolution import model, sources

V = FreeCAD.Vector


def add_polygon(sketch, points):
    for a, b in zip(points, points[1:] + points[:1]):
        sketch.addGeometry(Part.LineSegment(V(*a, 0), V(*b, 0)))


def top_face(feature):
    faces = feature.Shape.Faces
    best = max(range(len(faces)), key=lambda i: faces[i].CenterOfMass.z)
    return f"Face{best + 1}"


class TestTimelineModel(unittest.TestCase):
    """Body: Sketch, Pad, Sketch001 (on the Pad), Pocket, Fillet, Sketch002, Pad002."""

    def setUp(self):
        self.doc = FreeCAD.newDocument("TimelineTest")
        self.doc.UndoMode = 1
        doc = self.doc
        body = doc.addObject("PartDesign::Body", "Body")
        self.body = body
        xy = body.Origin.OriginFeatures[3]

        sketch = body.newObject("Sketcher::SketchObject", "Sketch")
        sketch.AttachmentSupport = [(xy, "")]
        sketch.MapMode = "FlatFace"
        add_polygon(sketch, [(0, 0), (20, 0), (20, 20), (0, 20)])
        pad = body.newObject("PartDesign::Pad", "Pad")
        pad.Profile = sketch
        pad.Length = 10
        doc.recompute()

        sketch1 = body.newObject("Sketcher::SketchObject", "Sketch001")
        sketch1.AttachmentSupport = [(pad, top_face(pad))]
        sketch1.MapMode = "FlatFace"
        sketch1.addGeometry(Part.Circle(V(10, 10, 0), V(0, 0, 1), 4))
        pocket = body.newObject("PartDesign::Pocket", "Pocket")
        pocket.Profile = sketch1
        pocket.Length = 3
        doc.recompute()

        edge = next(
            i
            for i, e in enumerate(pocket.Shape.Edges)
            if e.BoundBox.XLength < 1e-6 and e.BoundBox.YLength < 1e-6
        )
        fillet = body.newObject("PartDesign::Fillet", "Fillet")
        fillet.Base = (pocket, [f"Edge{edge + 1}"])
        fillet.Radius = 1

        sketch2 = body.newObject("Sketcher::SketchObject", "Sketch002")
        sketch2.AttachmentSupport = [(xy, "")]
        sketch2.MapMode = "FlatFace"
        add_polygon(sketch2, [(30, 0), (40, 0), (40, 10), (30, 10)])
        pad2 = body.newObject("PartDesign::Pad", "Pad002")
        pad2.Profile = sketch2
        pad2.Length = 5
        doc.recompute()
        self.o = {obj.Name: obj for obj in body.Group}

    def tearDown(self):
        FreeCAD.closeDocument(self.doc.Name)

    def names(self):
        return [obj.Name for obj in model.items(self.body)]

    def test_items_in_order(self):
        self.assertEqual(
            self.names(), ["Sketch", "Pad", "Sketch001", "Pocket", "Fillet", "Sketch002", "Pad002"]
        )
        self.assertFalse(any("Invalid" in o.State for o in self.body.Group))

    def test_marker_slots_skip_sketches(self):
        objs = model.items(self.body)
        self.assertEqual(model.marker_slots([model.can_be_tip(o) for o in objs]), [-1, 1, 3, 4, 6])
        self.assertEqual(model.tip_index(self.body, objs), 6)

    def test_marker_gap_takes_in_trailing_sketches(self):
        # Sketch, Pad, Sketch001, Pocket, Sketch002
        flags = [False, True, False, True, False]
        self.assertEqual(model.marker_gap(flags, 3), 5)
        self.assertEqual(model.marker_gap(flags, 1), 3)
        self.assertEqual(model.marker_gap(flags, -1), 1)
        self.assertEqual(model.slot_for_gap(flags, 5), 3)
        self.assertEqual(model.slot_for_gap(flags, 4), 3)
        self.assertEqual(model.slot_for_gap(flags, 2), 1)
        self.assertEqual(model.slot_for_gap(flags, 1), -1)
        self.assertEqual(model.slot_for_gap(flags, 0), -1)

    def roll(self, gap):
        return model.set_gap(self.body, model.items(self.body), gap)

    def gap(self):
        return model.current_gap(self.body, model.items(self.body))

    def has_marker(self):
        return model.MARKER in self.body.PropertiesList

    def test_roll_back_and_undo(self):
        full = self.body.Shape.Volume
        self.assertEqual(self.gap(), 7)
        self.assertTrue(self.roll(3))  # after Sketch001: the Tip alone puts the marker here
        self.assertEqual(self.body.Tip, self.o["Pad"])
        self.assertFalse(self.has_marker())
        self.assertAlmostEqual(self.body.Shape.Volume, 20 * 20 * 10, places=6)
        self.assertTrue(self.o["Pad"].Visibility)
        self.assertFalse(self.roll(3))

        self.doc.undo()
        self.assertEqual(self.body.Tip, self.o["Pad002"])
        self.doc.recompute()
        self.assertAlmostEqual(self.body.Shape.Volume, full, places=6)

    def test_marker_stops_before_a_sketch(self):
        self.roll(3)
        self.assertTrue(self.roll(2))  # between Pad and Sketch001: same Tip, kept on the Body
        self.assertEqual(self.body.Tip, self.o["Pad"])
        self.assertEqual(getattr(self.body, model.MARKER), "Pad")
        self.assertIn("Hidden", self.body.getEditorMode(model.MARKER))
        self.assertEqual(self.gap(), 2)

        self.doc.undo()
        self.assertEqual(self.gap(), 3)
        self.assertFalse(self.has_marker())
        self.doc.redo()
        self.assertEqual(self.gap(), 2)

        self.roll(3)
        self.assertFalse(self.has_marker())

    def test_preview_is_visibility_only(self):
        objs = model.items(self.body)
        model.preview_gap(self.body, objs, 2)
        self.assertEqual(self.body.Tip, self.o["Pad002"])
        self.assertTrue(self.o["Pad"].Visibility)
        self.assertFalse(self.doc.UndoNames)

    def test_sketch_visibility(self):
        objs = model.items(self.body)
        shown = model.sketch_visibility(objs, 3)  # Sketch, Pad, Sketch001 | Pocket
        self.assertEqual(shown, {"Sketch": False, "Sketch001": True, "Sketch002": False})
        self.assertFalse(model.sketch_visibility(objs, 4)["Sketch001"])  # the Pocket used it

    def test_body_source_shows_and_restores_sketches(self):
        src = sources.BodySource(self.body)
        objs = src.items()
        for name in ("Sketch", "Sketch001"):  # PartDesign's view providers do this in the GUI
            self.o[name].Visibility = False
        self.o["Sketch002"].Visibility = True
        src.set_gap(objs, 3)
        self.assertTrue(self.o["Sketch001"].Visibility)
        self.assertFalse(self.o["Sketch002"].Visibility)
        src.set_gap(objs, 7)
        self.assertFalse(self.o["Sketch001"].Visibility)
        self.assertTrue(self.o["Sketch002"].Visibility)

    def test_drag_is_one_undo_step(self):
        src = sources.BodySource(self.body)
        objs = src.items()
        for gap in (6, 5, 4, 2):
            src.preview(objs, gap)
        src.finish_drag(objs, 2)
        self.assertEqual(self.body.Tip, self.o["Pad"])
        self.assertEqual(len(self.doc.UndoNames), 1)
        self.doc.undo()
        self.assertEqual(self.body.Tip, self.o["Pad002"])

    def test_stale_marker_is_ignored(self):
        self.roll(2)
        self.body.Tip = self.o["Pocket"]  # moved without the timeline
        self.assertEqual(self.gap(), 4)
        self.roll(7)
        self.assertFalse(self.has_marker())

    def test_roll_to_start(self):
        self.roll(1)  # after Sketch: no Tip, default gap
        self.assertIsNone(self.body.Tip)
        self.assertFalse(self.has_marker())
        self.assertFalse(any(o.Visibility for o in self.body.Group if model.can_be_tip(o)))
        self.roll(0)
        self.assertIsNone(self.body.Tip)
        self.assertEqual(getattr(self.body, model.MARKER), model.START)
        self.assertEqual(self.gap(), 0)

    def test_new_feature_goes_in_at_the_marker(self):
        self.roll(3)
        sketch = self.body.newObject("Sketcher::SketchObject", "SketchNew")
        sketch.AttachmentSupport = [(self.body.Origin.OriginFeatures[3], "")]
        sketch.MapMode = "FlatFace"
        add_polygon(sketch, [(0, 30), (5, 30), (5, 35), (0, 35)])
        pad = self.body.newObject("PartDesign::Pad", "PadNew")
        pad.Profile = sketch
        self.doc.recompute()
        names = self.names()
        # Body.addObject puts it just before the next solid, after any sketches already there
        self.assertEqual(
            names[names.index("Pad") + 1 :][:4], ["Sketch001", "SketchNew", "PadNew", "Pocket"]
        )
        self.assertEqual(self.body.Tip, pad)
        self.assertEqual(self.o["Pocket"].BaseFeature, pad)

    def test_suppress_is_undoable(self):
        full = self.body.Shape.Volume
        model.toggle_suppressed(self.body, self.o["Pocket"])
        self.assertTrue(self.o["Pocket"].Suppressed)
        # recomputing only the Body still rebuilds the features after the suppressed one
        self.assertGreater(self.body.Shape.Volume, full)
        self.doc.undo()
        self.assertFalse(self.o["Pocket"].Suppressed)

    def test_move_refused_before_dependency(self):
        before = self.names()
        broken = model.move_feature(self.body, self.o["Pocket"], self.o["Pad"])
        self.assertTrue(broken)
        self.assertEqual(self.names(), before)
        self.assertEqual(self.o["Pocket"].BaseFeature, self.o["Pad"])

    def test_move_refused_before_attachment(self):
        before = self.names()
        self.assertTrue(model.move_feature(self.body, self.o["Sketch001"], None))
        self.assertEqual(self.names(), before)

    def test_move_refused_after_dependent(self):
        before = self.names()
        self.assertTrue(model.move_feature(self.body, self.o["Pad"], self.o["Sketch001"]))
        self.assertEqual(self.names(), before)

    def test_move_refused_past_a_dressup(self):
        # Fillet.Base is the Pocket: FreeCAD would quietly put the Fillet on the Pad instead
        before = self.names()
        self.assertTrue(model.move_feature(self.body, self.o["Pocket"], self.o["Fillet"]))
        self.assertEqual(self.names(), before)
        self.assertFalse(self.doc.UndoNames)  # refused before anything changed

    def test_move_allowed_and_relinked(self):
        self.assertEqual(model.move_feature(self.body, self.o["Sketch002"], self.o["Pad"]), [])
        self.assertEqual(model.move_feature(self.body, self.o["Pad002"], self.o["Sketch002"]), [])
        self.assertEqual(
            self.names(), ["Sketch", "Pad", "Sketch002", "Pad002", "Sketch001", "Pocket", "Fillet"]
        )
        self.assertEqual(self.o["Pad002"].BaseFeature, self.o["Pad"])
        self.assertEqual(self.o["Pocket"].BaseFeature, self.o["Pad002"])
        self.assertEqual(self.o["Fillet"].BaseFeature, self.o["Pocket"])
        # Pad002 was the Tip; taking it out of the Body hands the Tip to the solid before it
        self.assertEqual(self.body.Tip, self.o["Fillet"])
        self.assertFalse(any("Invalid" in o.State for o in self.body.Group))

        self.doc.undo()
        self.doc.undo()
        self.assertEqual(
            self.names(), ["Sketch", "Pad", "Sketch001", "Pocket", "Fillet", "Sketch002", "Pad002"]
        )

    def test_drop_after_tip_joins_the_model(self):
        model.move_feature(self.body, self.o["Sketch002"], self.o["Pad"])
        model.move_feature(self.body, self.o["Pad002"], self.o["Sketch002"])
        self.assertEqual(self.body.Tip, self.o["Fillet"])
        # dropped right after the Tip: it becomes the Tip instead of falling out of the model
        self.assertEqual(model.move_feature(self.body, self.o["Pad002"], self.o["Fillet"]), [])
        self.assertEqual(self.body.Tip, self.o["Pad002"])
        objs = model.items(self.body)
        self.assertEqual(model.current_gap(self.body, objs), len(objs))
        self.assertFalse(any("Invalid" in o.State for o in self.body.Group))
        self.doc.undo()
        self.assertEqual(self.body.Tip, self.o["Fillet"])

    def test_save_keeps_users_sketch_visibility(self):
        src = sources.BodySource(self.body)
        objs = src.items()
        for name in ("Sketch", "Sketch001", "Sketch002"):
            self.o[name].Visibility = False
        src.set_gap(objs, 3)
        self.assertTrue(self.o["Sketch001"].Visibility)
        src.suspend()  # before a save
        self.assertFalse(self.o["Sketch001"].Visibility)
        src.resume()  # after it
        self.assertTrue(self.o["Sketch001"].Visibility)

    def test_can_move(self):
        objs = model.items(self.body)
        self.assertFalse(model.can_move(objs, 2, 2))
        self.assertFalse(model.can_move(objs, 2, 3))
        self.assertTrue(model.can_move(objs, 2, 0))
        self.assertTrue(model.can_move(objs, 2, len(objs)))

    def test_gui_path(self):
        self.assertEqual(model.gui_path(self.body, self.o["Pad"]), (self.body, "Pad."))
        part = self.doc.addObject("App::Part", "Part")
        part.addObject(self.body)
        self.assertEqual(model.gui_path(self.body, self.o["Pad"]), (part, "Body.Pad."))


if __name__ == "__main__":
    unittest.main()
