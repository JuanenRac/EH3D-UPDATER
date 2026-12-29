# =============================================================================
# EH3D-UPDATER - tests/test_window_layout.py
# Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>
# GPL-3.0-or-later - see LICENSE
# =============================================================================
"""The registry table of the real window, measured headless at several window
sizes: the name column keeps its width and no column is pushed out of its row.
Each size runs in its own process, because a window needs a Qt application of
another kind than the one the bridge tests create. Skipped where PySide6 is not
installed."""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from repo_helpers import manifest_text

pytest.importorskip("PySide6")

NAMES = ("EH3D-TOOL-MANAGER", "EH3D-GERBERVIEWER", "EH3D-PHOENIX-CNC")

PROBE = r"""
import json, sys
from pathlib import Path
from PySide6.QtCore import QEventLoop, QPointF, QTimer, QUrl
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtQuick import QQuickWindow
from shiboken6 import getCppPointer, wrapInstance
from eh3d_updater import qt_gui

workspace, width, height = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
app = QGuiApplication([])
engine = QQmlApplicationEngine()
bridge = qt_gui.UpdaterBridge(Path(workspace), None, ephemeral=True, lang="en")
engine.rootContext().setContextProperty("backend", bridge)
engine.setInitialProperties({"visibility": 2, "width": width, "height": height})
engine.load(QUrl.fromLocalFile(str(Path(qt_gui.__file__).with_name("qml") / "Main.qml")))
window = wrapInstance(getCppPointer(engine.rootObjects()[0])[0], QQuickWindow)
loop = QEventLoop()
QTimer.singleShot(1500, loop.quit)
loop.exec()

found = {}
WANTED = {"ecosystemPanel", "safePanel", "logPanel", "headerName", "headerState", "rowName", "rowState", "ecosystemScroll", "safeScroll"}

def walk(item):
    name = item.objectName()
    if name in WANTED and item.isVisible():
        left = item.mapToScene(QPointF(0, 0)).x()
        parent = item.parentItem()
        box = {"left": left, "right": left + item.width(), "width": item.width(), "height": item.height(),
               "parent_right": parent.mapToScene(QPointF(parent.width(), 0)).x()}
        if name in ("ecosystemScroll", "safeScroll"):
            box["content_height"] = item.property("contentHeight")
        found.setdefault(name, []).append(box)
    for child in item.childItems():
        walk(child)

walk(window.contentItem())
print("LAYOUT=" + json.dumps(found))
"""


@pytest.mark.parametrize(("width", "height"), [(2100, 1000), (1500, 900), (1366, 768), (1100, 680)])
def test_the_registry_columns_fit_the_window(tmp_path: Path, width: int, height: int) -> None:
    workspace = tmp_path / "work"
    for name in NAMES:
        (workspace / name).mkdir(parents=True)
        (workspace / name / "eh3d.project.json").write_text(manifest_text("1.0.0", name), encoding="utf-8")
    env = dict(os.environ)
    env["QT_QPA_PLATFORM"] = "offscreen"
    env["PYTHONPATH"] = str(Path(__file__).resolve().parent.parent / "src")
    run = subprocess.run([sys.executable, "-c", PROBE, str(workspace), str(width), str(height)],
                         env=env, capture_output=True, text=True, timeout=120)
    lines = [line for line in run.stdout.splitlines() if line.startswith("LAYOUT=")]
    assert lines, run.stderr
    found = json.loads(lines[-1][len("LAYOUT="):])

    assert len(found["rowName"]) == len(NAMES), found
    # no side panel is squeezed or pushed out of the window, whatever the fonts of the computer
    for panel in ("ecosystemPanel", "safePanel", "logPanel"):
        assert found[panel][0]["width"] >= 210, found[panel]
    assert found["logPanel"][0]["right"] <= width - 27, found["logPanel"]
    header = found["headerName"][0]
    assert header["width"] >= 150
    for name_box, state_box in zip(found["rowName"], found["rowState"]):
        assert name_box["width"] >= 150, found
        assert name_box["right"] <= state_box["left"], found
        assert state_box["right"] <= state_box["parent_right"] + 0.5, found
        assert abs(state_box["left"] - found["headerState"][0]["left"]) <= 1, found
    # in the lowest window the panel of the update buttons is taller than its frame, and scrolls
    if height == 680:
        box = found["safeScroll"][0]
        assert box["content_height"] > box["height"], found
