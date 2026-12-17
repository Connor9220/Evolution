# SPDX-License-Identifier: LGPL-2.1-or-later
# SPDX-FileCopyrightText: 2026 Billy Huddleston <billy@ivdc.com>
# SPDX-FileNotice: Part of the Evolution add-on.

"""Run the headless tests: FreeCADCmd tests/run_tests.py"""

import os
import sys
import unittest

import freecad

HERE = os.path.dirname(os.path.abspath(__file__))
SOURCE = os.path.join(os.path.dirname(HERE), "freecad")
freecad.__path__.insert(0, SOURCE)
# FreeCAD already imported an installed copy at startup; test this checkout instead
if installed := sys.modules.get("freecad.Evolution"):
    installed.__path__[:] = [os.path.join(SOURCE, "Evolution")]
sys.path.insert(0, HERE)

result = unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.discover(HERE))
sys.exit(0 if result.wasSuccessful() else 1)
