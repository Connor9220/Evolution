# SPDX-License-Identifier: LGPL-2.1-or-later
# SPDX-FileCopyrightText: 2026 Billy Huddleston <billy@ivdc.com>
# SPDX-FileNotice: Part of the Evolution add-on.

"""Headless tests for the CAM Job timeline."""

import unittest

import FreeCAD
import Part
import Path.Dressup.Array as PathDressupArray
import Path.Dressup.Boundary as PathDressupBoundary
import Path.Dressup.Tags as PathDressupTags
import Path.Main.Job as PathJob
import Path.Op.Profile as PathProfile

from freecad.Evolution import cam, sources


class TestCamTimeline(unittest.TestCase):
    """Job: ProfileA, ProfileB+Array+Boundary, ProfileC+Tags (Tags leaves its base listed)."""

    def setUp(self):
        self.doc = FreeCAD.newDocument("TimelineCam")
        self.doc.UndoMode = 1
        model = self.doc.addObject("Part::Feature", "Box")
        model.Shape = Part.makeBox(20, 20, 10)
        self.job = PathJob.Create("Job", [model])
        self.a = PathProfile.Create("ProfileA", parentJob=self.job)
        self.b = PathProfile.Create("ProfileB", parentJob=self.job)
        self.array = PathDressupArray.Create(self.b)
        self.boundary = PathDressupBoundary.Create(self.array)
        self.c = PathProfile.Create("ProfileC", parentJob=self.job)
        self.doc.recompute()  # Tags needs its base's path to place tags
        self.tags = PathDressupTags.Create(self.c)
        self.doc.recompute()
        self.doc.clearUndos()

    def tearDown(self):
        FreeCAD.closeDocument(self.doc.Name)

    def names(self, objs):
        return [o.Name for o in objs]

    def test_chains_and_stops(self):
        groups = cam.chains(self.job)
        flat = [self.names(g) for g in groups]
        self.assertIn(["ProfileB", self.array.Name, self.boundary.Name], flat)
        self.assertIn(["ProfileC", self.tags.Name], flat)
        self.assertEqual(sum(len(g) for g in groups), 6)  # ProfileC is not listed twice
        self.assertEqual(cam.bounds(groups), [0, 1, 4, 6])

    def test_find_job(self):
        self.assertEqual(cam.find_job(self.b), self.job)
        self.assertEqual(cam.find_job(self.boundary), self.job)
        self.assertEqual(cam.find_job(self.job), self.job)
        self.assertIsNone(cam.find_job(self.doc.getObject("Box")))

    def test_move_chain_is_one_undo_step(self):
        src = sources.JobSource(self.job)
        objs = src.items()
        before = self.names(self.job.Operations.Group)
        self.assertFalse(src.can_drop(objs, 2, 3))  # inside a chain
        self.assertFalse(src.can_drop(objs, 2, 1))  # where it already is
        self.assertTrue(src.can_drop(objs, 2, 0))
        src.move(objs, 2, 0)  # grab the Array: the whole B chain goes first
        objs = src.items()
        self.assertEqual(self.names(objs[:3]), ["ProfileB", self.array.Name, self.boundary.Name])
        self.assertEqual(objs[3], self.a)
        self.assertEqual(len(self.doc.UndoNames), 1)
        self.doc.undo()
        self.assertEqual(self.names(self.job.Operations.Group), before)

    def test_move_to_end_keeps_unlisted_entries(self):
        src = sources.JobSource(self.job)
        objs = src.items()
        src.move(objs, 0, 6)
        objs = src.items()
        self.assertEqual(objs[-1], self.a)
        self.assertIn(self.c, self.job.Operations.Group)  # the base Tags left listed stays

    def test_rollback_hides_paths_past_the_marker(self):
        src = sources.JobSource(self.job)
        objs = src.items()
        for obj in objs:
            obj.Visibility = obj in (self.a, self.boundary, self.tags)
        self.a.Visibility = False  # the user's own choice before the marker must stand
        src.set_gap(objs, 4)
        self.assertFalse(self.a.Visibility)
        self.assertTrue(self.boundary.Visibility)
        self.assertFalse(self.tags.Visibility)
        src.set_gap(objs, 6)
        self.assertTrue(self.tags.Visibility)
        self.assertFalse(self.doc.UndoNames)

    def test_active_toggle(self):
        src = sources.JobSource(self.job)
        objs = src.items()
        self.assertEqual(src.off_action(self.b), "Deactivate")
        src.toggle_off(objs, self.b)
        self.assertTrue(src.is_off(self.b))
        self.doc.undo()
        self.assertFalse(src.is_off(self.b))


if __name__ == "__main__":
    unittest.main()
