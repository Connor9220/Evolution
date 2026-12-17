# SPDX-License-Identifier: LGPL-2.1-or-later
# SPDX-FileCopyrightText: 2026 Billy Huddleston <billy@ivdc.com>
# SPDX-FileNotice: Part of the Evolution add-on.

"""Adds the timeline strip over the 3D view and a View menu entry, Timeline, that shows or hides it."""

import os

import FreeCADGui

from .panel import install, toggle

ICON = os.path.join(os.path.dirname(__file__), "Resources", "Icons", "Evolution.svg")


class ToggleTimeline:
    def GetResources(self):
        return {
            "MenuText": "Timeline",
            "ToolTip": "Show or hide the timeline of the active Body, Part model or CAM Job",
            "Pixmap": ICON,
        }

    def Activated(self):
        toggle()

    def IsActive(self):
        return True


class TimelineManipulator:
    def modifyMenuBar(self):
        return [{"insert": "Evolution_Toggle", "menuItem": "Std_DockViewMenu", "after": ""}]


FreeCADGui.addCommand("Evolution_Toggle", ToggleTimeline())
FreeCADGui.addWorkbenchManipulator(TimelineManipulator())

install()
