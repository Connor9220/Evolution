# SPDX-License-Identifier: LGPL-2.1-or-later
# SPDX-FileCopyrightText: 2026 Billy Huddleston <billy@ivdc.com>
# SPDX-FileNotice: Part of the Evolution add-on.

"""The timeline strip: one icon per step of a Body, Part model or CAM Job, and a draggable marker.

It floats along the bottom of the active 3D view, over the model, and nowhere else.
"""

from dataclasses import dataclass

import FreeCAD
import FreeCADGui
from PySide import QtCore, QtGui, QtWidgets

from . import cam, part
from .sources import REBUILD, RESTYLE, BodySource, JobSource, PartSource, alive

PREFS = "User parameter:BaseApp/Preferences/Mod/Evolution"
SHOWN = "Shown"
PANEL_NAME = "EvolutionTimeline"
# FreeCAD's overlay sides that end above the strip
SIDE_PANELS = ("OverlayLeft", "OverlayRight")
OVERLAY_PARAMS = "User parameter:BaseApp/MainWindow/DockWindows/"
SLOT_GAP = 8
PAD = 10
ICON_TOP = 5
RULER_GAP = 9
BOTTOM_PAD = 4
RULER_TICK = 5
WHEEL_STEP = 2
SPAN_RADIUS = 5
MARKER_GRAB = 6
MARKER_WIDTH = 3
HANDLE = 5
PLAY_INTERVAL_MS = 500  # one step at 1x
PLAY_SPEEDS = ((0.5, "\u00bd\u00d7"), (1.0, "1\u00d7"), (2.0, "2\u00d7"))
PLAY_SPEED = "PlaySpeed"
ACTIVE_POLL_MS = 400
TINT_ALPHA = 110  # selected and failed: the icon shows through
HOVER_ALPHA = 55
STRIKE_WIDTH = 2
MARKER_COLOR = QtGui.QColor(190, 55, 50)
EMPTY_TEXT = "Activate a Body, or select a Part object"


class Sizes:
    """Strip geometry, at the icon size FreeCAD gives its toolbars."""

    def __init__(self):
        self.update()

    def update(self):
        self.icon = FreeCADGui.getMainWindow().iconSize().width()
        self.slot = self.icon + SLOT_GAP
        self.ruler_y = ICON_TOP + self.icon + RULER_GAP
        self.height = self.ruler_y + BOTTOM_PAD


SIZE = Sizes()


@dataclass
class Entry:
    name: str
    label: str
    icon: QtGui.QIcon
    suppressed: bool = False
    error: bool = False


def active_body():
    gdoc = FreeCADGui.ActiveDocument
    if gdoc is None:
        return None
    try:
        return gdoc.ActiveView.getActiveObject("pdbody")
    except Exception:
        return None


def selected_source():
    """A timeline for the first selected object: its CAM Job, its Body, its Part model, or None."""
    selection = FreeCADGui.Selection.getSelectionEx("", 0)
    if not selection:
        return None
    sel = selection[0]
    sub = (sel.SubElementNames or [""])[0]
    try:
        path = sel.Object.getSubObjectList(sub) if sub else [sel.Object]
    except Exception:
        return None
    for obj in reversed(path):
        job = cam.find_job(obj)
        if job is not None:
            return JobSource(job)
        if obj.isDerivedFrom("PartDesign::Body"):
            return BodySource(obj)
        if part.in_body(obj):
            return BodySource(obj.getParentGeoFeatureGroup())
    root = part.model_root(path[-1])
    # A Body nothing uses is a model of one step: its own timeline shows when it is active
    if root is None or root.isDerivedFrom("PartDesign::Body"):
        return None
    return PartSource(root)


def selection_color(fallback):
    """The color the tree selects with, so the timeline matches the theme.

    Themes are stylesheets; Qt puts a styled widget's selection color into that widget's own
    palette, so the tree has the real one while this widget's palette keeps Qt's default.
    """
    for tree in FreeCADGui.getMainWindow().findChildren(QtWidgets.QTreeView):
        if tree.inherits("Gui::TreeWidget"):
            return tree.palette().color(QtGui.QPalette.Highlight)
    return fallback.color(QtGui.QPalette.Highlight)


class TimelineStrip(QtWidgets.QWidget):
    """Paints the icons and the marker, and turns mouse input into signals."""

    hovered = QtCore.Signal(int)
    clicked = QtCore.Signal(int)
    doubleClicked = QtCore.Signal(int)
    menuRequested = QtCore.Signal(int, QtCore.QPoint)
    markerDragged = QtCore.Signal(int)
    markerReleased = QtCore.Signal()
    reorderRequested = QtCore.Signal(int, int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMouseTracking(True)
        self.setFixedHeight(SIZE.height)
        self.entries = []
        self.gap = 0
        self.stops = [0]
        self.spans = []
        self.hover = -1
        self.outside_hover = -1
        self.selected = set()
        self.empty_text = ""
        self.can_drop = None
        self.scroll_by = None
        self.reorderable = False
        self.text_color = None  # the theme's text colors, set by the panel
        self.dim_color = None
        self._press = None
        self._drag = None
        self._drop = -1
        self._resize()

    # layout

    def set_entries(self, entries):
        self.entries = entries
        self.hover = -1
        self._resize()
        self.update()

    def _resize(self):
        self.setMinimumWidth(2 * PAD + max(1, len(self.entries)) * SIZE.slot)

    def marker_x(self):
        return PAD + self.gap * SIZE.slot

    def index_at(self, x):
        i = int((x - PAD) // SIZE.slot) if x >= PAD else -1
        return i if 0 <= i < len(self.entries) else -1

    def gap_at(self, x):
        """Stop nearest to x. Gaps run from 0, before the first icon, to len(entries)."""
        gap = (x - PAD) / SIZE.slot
        return min(self.stops, key=lambda stop: (abs(stop - gap), stop))

    def span_of(self, i):
        """(start, end) of the group item i moves with: its dressup chain, or just itself."""
        return next(((a, b) for a, b in self.spans if a <= i < b), (i, i + 1))

    def icon_rect(self, i):
        x = PAD + i * SIZE.slot + (SIZE.slot - SIZE.icon) // 2
        return QtCore.QRect(x, ICON_TOP, SIZE.icon, SIZE.icon)

    # painting

    def paintEvent(self, _event):
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.Antialiasing)
        pal = self.palette()
        if not self.entries:
            p.setPen(self.ink())
            rect = self.rect().adjusted(PAD, 0, 0, 0)
            p.drawText(rect, QtCore.Qt.AlignVCenter | QtCore.Qt.AlignLeft, self.empty_text)
            return
        highlight = selection_color(pal)
        gap = self.gap
        ink = self.ink()
        for start, end in self.spans:
            group = self.icon_rect(start).united(self.icon_rect(end - 1)).adjusted(-4, -4, 4, 4)
            p.setPen(QtGui.QPen(self.dim(), 1))
            p.setBrush(QtCore.Qt.NoBrush)
            p.drawRoundedRect(group, SPAN_RADIUS, SPAN_RADIUS)
        if self._drag == "item":
            start, end = self.span_of(self._press[1])
            moving = self.icon_rect(start).united(self.icon_rect(end - 1)).adjusted(-3, -3, 3, 3)
            p.fillRect(moving, self._alpha(highlight, HOVER_ALPHA))
        for i, e in enumerate(self.entries):
            rect = self.icon_rect(i)
            back = rect.adjusted(-3, -3, 3, 3)
            if e.error:
                p.fillRect(back, self._alpha(MARKER_COLOR, TINT_ALPHA))
            if e.name in self.selected:
                p.fillRect(back, self._alpha(highlight, TINT_ALPHA))
            elif i in (self.hover, self.outside_hover):
                p.fillRect(back, self._alpha(highlight, HOVER_ALPHA))
            dim = e.suppressed or i >= gap
            mode = QtGui.QIcon.Disabled if dim else QtGui.QIcon.Normal
            e.icon.paint(p, rect, QtCore.Qt.AlignCenter, mode)
            if e.suppressed:
                p.setPen(QtGui.QPen(MARKER_COLOR, STRIKE_WIDTH))
                p.drawLine(rect.bottomLeft(), rect.topRight())
        self._paint_ruler(p, gap, ink)
        self._paint_marker(p, self.marker_x(), MARKER_COLOR)
        if self._drag == "item" and self._drop >= 0:
            ok = self.can_drop is not None and self.can_drop(self._press[1], self._drop)
            x = PAD + self._drop * SIZE.slot
            pen = QtGui.QPen(highlight if ok else self.dim(), 2)
            if not ok:
                pen.setStyle(QtCore.Qt.DashLine)
            p.setPen(pen)
            p.drawLine(x, 2, x, SIZE.height - 2)

    def ink(self):
        """Line and text color: the theme's text color, as the buttons use."""
        return self.text_color or self.palette().color(QtGui.QPalette.WindowText)

    def dim(self):
        """The theme's color for disabled text: the ruler past the marker and dressup boxes."""
        return self.dim_color or self.palette().color(
            QtGui.QPalette.Disabled, QtGui.QPalette.WindowText
        )

    @staticmethod
    def _alpha(color, alpha):
        c = QtGui.QColor(color)
        c.setAlpha(alpha)
        return c

    def _paint_ruler(self, p, gap, color):
        """A baseline under the icons with a tick up to each; dimmed past the marker."""
        centers = [PAD + i * SIZE.slot + SIZE.slot // 2 for i in range(len(self.entries))]
        dim = self.dim()
        for i, x in enumerate(centers):
            p.setPen(QtGui.QPen(color if i < gap else dim, 1))
            p.drawLine(x, SIZE.ruler_y - RULER_TICK, x, SIZE.ruler_y)
            if i + 1 < len(centers):
                p.drawLine(x, SIZE.ruler_y, centers[i + 1], SIZE.ruler_y)

    @staticmethod
    def _paint_marker(p, x, color):
        p.setPen(QtGui.QPen(color, MARKER_WIDTH))
        p.drawLine(x, HANDLE + 1, x, SIZE.height - 2)
        p.setPen(QtCore.Qt.NoPen)
        p.setBrush(color)
        p.drawPolygon(
            QtGui.QPolygon(
                [
                    QtCore.QPoint(x - HANDLE, 0),
                    QtCore.QPoint(x + HANDLE, 0),
                    QtCore.QPoint(x, HANDLE + 2),
                ]
            )
        )

    # mouse

    def event(self, ev):
        if ev.type() == QtCore.QEvent.ToolTip:
            i = self.index_at(ev.pos().x())
            if i >= 0:
                QtWidgets.QToolTip.showText(ev.globalPos(), self.tooltip(i), self)
            else:
                QtWidgets.QToolTip.hideText()
            return True
        return super().event(ev)

    def tooltip(self, i):
        e = self.entries[i]
        notes = []
        if e.suppressed:
            notes.append("suppressed")
        elif i >= self.gap:
            notes.append("rolled back")
        if e.error:
            notes.append("error")
        return f"{e.label} ({', '.join(notes)})" if notes else e.label

    def mousePressEvent(self, ev):
        if ev.button() != QtCore.Qt.LeftButton or not self.entries:
            return super().mousePressEvent(ev)
        x = ev.pos().x()
        if abs(x - self.marker_x()) <= MARKER_GRAB:
            self._drag = "marker"
            self.setCursor(QtCore.Qt.SizeHorCursor)
        else:
            self._press = (ev.pos(), self.index_at(x))

    def mouseMoveEvent(self, ev):
        if self._drag and not ev.buttons() & QtCore.Qt.LeftButton:
            # the release went elsewhere: the marker stays where it was dragged, a move is off
            self.end_drag(cancel=True)
            return
        x = ev.pos().x()
        if self._drag == "marker":
            gap = self.gap_at(x)
            if gap != self.gap:
                self.markerDragged.emit(gap)
            return
        if self.reorderable and self._press and self._press[1] >= 0:
            moved = (ev.pos() - self._press[0]).manhattanLength()
            if self._drag == "item" or moved >= QtWidgets.QApplication.startDragDistance():
                self._drag = "item"
                self._drop = self.gap_at(x)
                self.update()
                return
        i = self.index_at(x)
        if i != self.hover:
            self.hover = i
            self.hovered.emit(i)
            self.update()

    def mouseReleaseEvent(self, ev):
        press, dragged = self._press, self._drag
        self.end_drag()
        if not dragged and press is not None:
            self.clicked.emit(press[1])

    def end_drag(self, cancel=False):
        """Finish whatever drag is under way; safe to call when there is none. With cancel, an
        icon drag is dropped nowhere."""
        drag, press, drop = self._drag, self._press, self._drop
        self._drag, self._press, self._drop = None, None, -1
        self.unsetCursor()
        if drag == "marker":
            self.markerReleased.emit()
        elif drag == "item":
            self.update()
            if cancel:
                return
            self.reorderRequested.emit(press[1], drop)

    def wheelEvent(self, ev):
        delta = ev.angleDelta()
        if self.scroll_by is not None:
            self.scroll_by(-(delta.y() or delta.x()) // WHEEL_STEP)

    def mouseDoubleClickEvent(self, ev):
        i = self.index_at(ev.pos().x())
        if i >= 0 and ev.button() == QtCore.Qt.LeftButton:
            self.doubleClicked.emit(i)

    def contextMenuEvent(self, ev):
        i = self.index_at(ev.pos().x())
        if i >= 0:
            self.menuRequested.emit(i, ev.globalPos())

    def leaveEvent(self, _ev):
        if self.hover != -1:
            self.hover = -1
            self.hovered.emit(-1)
            self.update()


class DocObserver:
    def __init__(self, panel):
        self.panel = panel

    def _ours(self, doc):
        source = self.panel.source
        return source is not None and source.alive() and doc == source.doc

    def slotCreatedObject(self, obj):
        if self._ours(obj.Document):
            self.panel.schedule(REBUILD)

    def slotDeletedObject(self, obj):
        source = self.panel.source
        if source is not None and obj == source.anchor:
            self.panel.set_source(None)
        elif self._ours(obj.Document):
            self.panel.schedule(REBUILD)

    def slotChangedObject(self, obj, prop):
        if self._ours(obj.Document):
            what = self.panel.source.watch(obj, prop, self.panel.names)
            if what:
                self.panel.schedule(what)

    def slotRecomputedDocument(self, doc):
        if self._ours(doc):
            self.panel.schedule(self.panel.source.recompute_refresh)

    def slotUndoDocument(self, doc):
        if self._ours(doc):
            self.panel.after_undo()

    slotRedoDocument = slotUndoDocument

    def slotStartSaveDocument(self, doc, _label):
        """A roll back is only on screen: the file keeps the user's own visibility."""
        source = self.panel.kept(doc)
        if source is not None:
            source.suspend()

    def slotFinishSaveDocument(self, doc, _label):
        source = self.panel.kept(doc)
        if source is not None:
            source.resume()

    def slotDeletedDocument(self, doc):
        if self._ours(doc):
            self.panel.set_source(None)
        self.panel.forget_document(doc.Name)


class SelectionObserver:
    def __init__(self, panel):
        self.panel = panel

    def setPreselection(self, doc, obj, sub):
        self.panel.outside_hover(doc, obj, sub)

    def removePreselection(self, _doc, _obj, _sub):
        self.panel.outside_hover(None, None, None)

    def addSelection(self, _doc, _obj, _sub, _pnt):
        self.panel.selection_changed()

    def removeSelection(self, _doc, _obj, _sub):
        self.panel.selection_changed()

    def setSelection(self, _doc):
        self.panel.selection_changed()

    def clearSelection(self, _doc):
        self.panel.selection_changed()


class TimelinePanel(QtWidgets.QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Timeline")
        self.source = None
        self.objs = []
        self.names = set()
        self._pending = 0
        self._selection_moved = True
        self._doc_name = None
        self._by_doc = {}
        self._active_body = {}
        self._undo_sync = False
        self._drag_gap = None
        self._selecting = False  # selecting from the strip

        sp = QtWidgets.QStyle.StandardPixmap
        self.text_probe = QtWidgets.QLabel(self)
        self.text_probe.hide()
        layout = QtWidgets.QHBoxLayout(self)
        layout.setContentsMargins(2, 0, 2, 0)
        layout.setSpacing(1)
        self.buttons = []
        self.stock = []  # Qt's stock icon for each button, drawn in the theme's text color
        for icon, tip, slot in (
            (sp.SP_MediaSkipBackward, "Roll back to the start", self.to_first),
            (sp.SP_MediaSeekBackward, "Step back one", self.step_back),
            (sp.SP_MediaPlay, "Play: step forward to the end", self.toggle_play),
            (sp.SP_MediaSeekForward, "Step forward one", self.step_forward),
            (sp.SP_MediaSkipForward, "Roll forward to the end", self.to_last),
        ):
            button = QtWidgets.QToolButton(self)
            button.setAutoRaise(True)
            button.setIconSize(QtCore.QSize(SIZE.icon, SIZE.icon))
            button.setToolTip(tip)
            button.clicked.connect(slot)
            layout.addWidget(button)
            self.buttons.append(button)
            self.stock.append(icon)
        self.play_button = self.buttons[2]
        self.speed_button = QtWidgets.QToolButton(self)
        self.speed_button.setAutoRaise(True)
        self.speed_button.setToolTip("Play speed: click to change")
        self.speed_button.clicked.connect(self.next_speed)
        self.speed_button.installEventFilter(self)  # refit when the theme changes its font
        layout.addWidget(self.speed_button)
        self.buttons.append(self.speed_button)

        self.strip = TimelineStrip()
        self.strip.can_drop = self.can_drop
        self.strip.scroll_by = self.scroll_by
        self.scroll = QtWidgets.QScrollArea(self)
        self.scroll.setWidget(self.strip)
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QtWidgets.QFrame.NoFrame)
        self.scroll.setVerticalScrollBarPolicy(QtCore.Qt.ScrollBarAlwaysOff)
        # The wheel scrolls the strip, so no scrollbar takes up room under it
        self.scroll.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarAlwaysOff)
        self.scroll.setFixedHeight(SIZE.height)
        layout.addWidget(self.scroll, 1)

        # see-through: the model shows between the buttons and icons
        self.setObjectName(PANEL_NAME)
        self.scroll.viewport().setAutoFillBackground(False)
        self.strip.setAutoFillBackground(False)
        self.setStyleSheet(
            f"#{PANEL_NAME}, #{PANEL_NAME} QScrollArea, #{PANEL_NAME} QScrollArea > QWidget"
            " { background: transparent; border: none; }"
        )
        self.on_content = None  # told when the strip's width changes

        s = self.strip
        s.hovered.connect(self.on_hover)
        s.clicked.connect(self.on_click)
        s.doubleClicked.connect(self.edit)
        s.menuRequested.connect(self.on_menu)
        s.markerDragged.connect(self.on_marker_drag)
        s.markerReleased.connect(self.on_marker_release)
        s.reorderRequested.connect(self.on_reorder)

        self.refresh_timer = QtCore.QTimer(self)
        self.refresh_timer.setSingleShot(True)
        self.refresh_timer.timeout.connect(self._refresh)
        self.play_timer = QtCore.QTimer(self)
        self.play_timer.timeout.connect(self._play_step)
        self.set_speed(FreeCAD.ParamGet(PREFS).GetFloat(PLAY_SPEED, 1.0))
        self.theme_icons()
        self.poll_timer = QtCore.QTimer(self)
        self.poll_timer.setInterval(ACTIVE_POLL_MS)
        self.poll_timer.timeout.connect(self.follow_active)

        # FreeCAD sets its window's icon size from the toolbar icon size preference
        FreeCADGui.getMainWindow().iconSizeChanged.connect(self.icon_size_changed)

        self.doc_observer = DocObserver(self)
        self.sel_observer = SelectionObserver(self)

    def set_running(self, on):
        """Watch FreeCAD only while the timeline is turned on: off, nothing runs in the background."""
        if on == self.poll_timer.isActive():
            return
        if on:
            FreeCAD.addDocumentObserver(self.doc_observer)
            FreeCADGui.Selection.addObserver(self.sel_observer)
            self.poll_timer.start()
            self._doc_name = None  # pick up whatever changed while it was off
            self._selection_moved = True
            self.follow_active()
        else:
            self.poll_timer.stop()
            FreeCAD.removeDocumentObserver(self.doc_observer)
            FreeCADGui.Selection.removeObserver(self.sel_observer)
            self.set_source(None)  # nothing stays rolled back with no strip to roll it forward

    def theme_icons(self):
        """Qt's stock transport icons, in the theme's text color.

        Themes set it in their stylesheet, which puts it in a styled widget's own palette. Not every
        theme styles tool buttons, but they all style labels, so a hidden label carries it.
        """
        sp = QtWidgets.QStyle.StandardPixmap
        self.text_probe.ensurePolished()
        color = self.text_probe.palette().color(QtGui.QPalette.WindowText)
        tinted = {icon: self.tinted(icon, color) for icon in self.stock + [sp.SP_MediaPause]}
        self.play_icon, self.pause_icon = tinted[sp.SP_MediaPlay], tinted[sp.SP_MediaPause]
        for button, icon in zip(self.buttons, self.stock):
            button.setIcon(tinted[icon])
        palette = self.speed_button.palette()
        palette.setColor(QtGui.QPalette.ButtonText, color)
        self.speed_button.setPalette(palette)
        self.fit_speed_button()
        self.strip.text_color = color
        self.strip.dim_color = self.text_probe.palette().color(
            QtGui.QPalette.Disabled, QtGui.QPalette.WindowText
        )
        self.strip.update()
        if self.play_timer.isActive():
            self.play_button.setIcon(self.pause_icon)

    def tinted(self, which, color):
        """Stock icon which, with its shape kept and its color replaced by color."""
        stock = self.style().standardIcon(which)
        ratio = self.devicePixelRatioF()
        icon = QtGui.QIcon()
        pixmap = stock.pixmap(QtCore.QSize(SIZE.icon, SIZE.icon), ratio)
        painter = QtGui.QPainter(pixmap)
        painter.setCompositionMode(QtGui.QPainter.CompositionMode_SourceIn)
        painter.fillRect(pixmap.rect(), color)
        painter.end()
        icon.addPixmap(pixmap)
        return icon

    def showEvent(self, event):
        self.theme_icons()  # FreeCAD applies the theme after the add-ons load
        super().showEvent(event)

    def eventFilter(self, watched, event):
        if watched is self.speed_button and event.type() in (
            QtCore.QEvent.FontChange,
            QtCore.QEvent.StyleChange,
            QtCore.QEvent.Polish,
        ):
            QtCore.QTimer.singleShot(0, self.fit_speed_button)
        return False

    def changeEvent(self, event):
        if event.type() in (QtCore.QEvent.StyleChange, QtCore.QEvent.PaletteChange):
            if getattr(self, "play_timer", None) is not None:
                self.theme_icons()
        super().changeEvent(event)

    def icon_size_changed(self, _size):
        SIZE.update()
        self.apply_sizes()

    def apply_sizes(self):
        icon = QtCore.QSize(SIZE.icon, SIZE.icon)
        for button in self.findChildren(QtWidgets.QToolButton):
            button.setIconSize(icon)
        self.theme_icons()
        self.strip.setFixedHeight(SIZE.height)
        self.scroll.setFixedHeight(SIZE.height)
        self.strip.set_entries(self.strip.entries)
        self.content_changed()

    def content_width(self):
        """Width that shows every button and icon, or the empty text."""
        layout = self.layout()
        margins = layout.contentsMargins()
        width = margins.left() + margins.right()
        for button in self.buttons:
            # a fixed width (the speed button) wins over the width its text asks for
            width += max(button.sizeHint().width(), button.minimumWidth()) + layout.spacing()
        strip = self.strip
        if strip.entries:
            width += strip.minimumWidth()
        else:
            width += strip.fontMetrics().horizontalAdvance(strip.empty_text) + 2 * PAD
        return width

    def content_changed(self):
        if self.on_content is not None:
            self.on_content()

    def scroll_by(self, pixels):
        bar = self.scroll.horizontalScrollBar()
        bar.setValue(bar.value() + pixels)

    # what the timeline shows

    def follow_active(self):
        """Show what the user last worked on, per document.

        Activating a Body, or selecting something in one, shows that Body; selecting something
        in a CAM Job or a Part model shows that. A Body that merely stays active changes nothing,
        and clearing the selection keeps what is shown. Each document remembers its timeline, so
        switching documents brings it back.
        """
        if self._drag_gap is not None:
            if QtWidgets.QApplication.mouseButtons() & QtCore.Qt.LeftButton:
                return
            self.strip.end_drag()  # the button is up but the release never reached the strip
            self.on_marker_release()
        gdoc = FreeCADGui.ActiveDocument
        name = gdoc.Document.Name if gdoc is not None else None
        body = active_body()
        body_name = body.Name if body is not None else None
        if name != self._doc_name:
            self._doc_name = name
            self._active_body[name] = body_name
            kept = self._by_doc.get(name)
            if kept is not None and kept.alive():
                self.set_source(kept)
            else:
                self.set_source(BodySource(body) if body is not None else None)
            # a click in another document's tree switches document and selects at once
        elif body_name != self._active_body.get(name):
            self._active_body[name] = body_name
            if body is not None:
                self._selection_moved = False
                self.set_source(BodySource(body))
                return
        if self._selection_moved:
            self._selection_moved = False
            source = selected_source()
            if source is not None:
                self.set_source(source)
        if self.source is not None and not self._alive_source():
            self.set_source(None)

    def kept(self, doc):
        """The timeline shown or remembered for doc, if it is still there."""
        source = self._by_doc.get(doc.Name)
        return source if source is not None and source.alive() else None

    def forget_document(self, name):
        self._by_doc.pop(name, None)
        self._active_body.pop(name, None)

    def _alive_source(self):
        return self.source is not None and self.source.alive()

    def set_source(self, source):
        if source is not None and self._alive_source() and source.same(self.source):
            return
        if source is None and self.source is None:
            return
        self.stop_play()
        self._drag_gap = None
        if self._alive_source():
            self.source.release()
        self.source = source
        if source is not None:
            self._by_doc[source.doc.Name] = source
        self.objs = []
        self.names = set()
        self.schedule(REBUILD)

    def selection_changed(self):
        if not self._selecting:
            self._selection_moved = True
        self.schedule(RESTYLE)

    def schedule(self, what):
        self._pending = max(self._pending, what)
        self.refresh_timer.start(0)

    def after_undo(self):
        self._undo_sync = True
        self.schedule(REBUILD)

    def _refresh(self):
        what, self._pending = self._pending, 0
        if self.source is not None and not self.source.alive():
            self.source = None
        if what == REBUILD:
            self._rebuild()
        self._restyle()

    def _rebuild(self):
        source = self.source
        self.objs = source.items() if source is not None else []
        self.names = {o.Name for o in self.objs}
        entries = []
        for obj in self.objs:
            vo = obj.ViewObject
            icon = vo.Icon if vo is not None else QtGui.QIcon()
            entries.append(Entry(obj.Name, obj.Label, icon))
        strip = self.strip
        strip.empty_text = EMPTY_TEXT if source is None else source.empty_text
        strip.reorderable = source is not None and source.can_reorder
        strip.set_entries(entries)
        self.content_changed()

    def _restyle(self):
        strip = self.strip
        source = self.source
        if source is None:
            strip.gap = 0
            strip.selected = set()
            strip.update()
            return
        if self._undo_sync:
            source.after_undo()
        self._undo_sync = False
        source.note_tip()
        for obj, e in zip(self.objs, strip.entries):
            if not alive(obj):
                self.schedule(REBUILD)
                return
            e.label = obj.Label
            vo = obj.ViewObject
            if vo is not None:
                e.icon = vo.Icon
            e.suppressed = source.is_off(obj)
            e.error = "Invalid" in obj.State
        strip.stops = source.stops(self.objs)
        strip.spans = source.spans(self.objs)
        old_gap = strip.gap
        strip.gap = self._drag_gap if self._drag_gap is not None else source.gap(self.objs)
        strip.selected = self._selected_names()
        strip.update()
        if strip.gap != old_gap:
            x = strip.marker_x()
            self.scroll.ensureVisible(x, SIZE.height // 2, SIZE.slot, 0)

    def _selected_names(self):
        found = set()
        for sel in FreeCADGui.Selection.getSelectionEx(self.source.doc.Name, 0):
            for sub in sel.SubElementNames or [""]:
                leaf = self.leaf(sel.Object, sub)
                if leaf is not None:
                    found.add(leaf.Name)
        return found

    def leaf(self, top, sub):
        """The timeline object a (top object, subname) selection points at, if any."""
        try:
            path = top.getSubObjectList(sub) if sub else [top]
        except Exception:
            return None
        for obj in reversed(path):
            if obj.Name in self.names and obj.Document == self.source.doc:
                return obj
        return None

    def outside_hover(self, doc, obj, sub):
        strip = self.strip
        index = -1
        if doc is not None and self._alive_source() and doc == self.source.doc.Name:
            top = self.source.doc.getObject(obj)
            leaf = self.leaf(top, sub) if top is not None else None
            if leaf is not None:
                index = self.objs.index(leaf)
        if index != strip.outside_hover:
            strip.outside_hover = index
            strip.update()

    # actions

    def busy(self):
        """True while a task panel is open; the timeline stays read-only then."""
        if FreeCADGui.Control.activeDialog():
            FreeCADGui.getMainWindow().statusBar().showMessage(
                "Timeline: close the task panel first", 3000
            )
            return True
        return False

    def obj(self, i):
        if not self._alive_source() or not 0 <= i < len(self.objs):
            return None
        obj = self.objs[i]
        return obj if alive(obj) else None

    def roll_to(self, gap):
        if not self._alive_source() or self.busy():
            return False
        changed = self.source.set_gap(self.objs, gap)
        self._refresh()
        return changed

    def step(self, delta):
        stops = self.strip.stops
        here = min(range(len(stops)), key=lambda k: abs(stops[k] - self.strip.gap))
        return self.roll_to(stops[max(0, min(len(stops) - 1, here + delta))])

    def to_first(self):
        self.stop_play()
        self.roll_to(0)

    def to_last(self):
        self.stop_play()
        self.roll_to(len(self.objs))

    def step_back(self):
        self.stop_play()
        self.step(-1)

    def step_forward(self):
        self.stop_play()
        self.step(1)

    def toggle_play(self):
        if self.play_timer.isActive():
            self.stop_play()
            return
        if not self._alive_source() or self.busy():
            return
        if self.strip.gap >= len(self.objs):
            self.roll_to(0)
        self.play_button.setIcon(self.pause_icon)
        self.play_timer.start()

    def set_speed(self, speed):
        speeds = [s for s, _ in PLAY_SPEEDS]
        self.speed = speed if speed in speeds else 1.0
        self.speed_button.setText(dict(PLAY_SPEEDS)[self.speed])
        self.play_timer.setInterval(round(PLAY_INTERVAL_MS / self.speed))
        FreeCAD.ParamGet(PREFS).SetFloat(PLAY_SPEED, self.speed)
        self.content_changed()

    def fit_speed_button(self):
        """As wide as its widest label, so the strip doesn't shift as the speed changes."""
        button = self.speed_button
        button.ensurePolished()  # the theme's stylesheet can set its font
        button.setMinimumWidth(0)
        button.setMaximumWidth(16777215)
        metrics = button.fontMetrics()
        padding = button.sizeHint().width() - metrics.horizontalAdvance(button.text())
        widest = max(metrics.horizontalAdvance(label) for _, label in PLAY_SPEEDS)
        button.setFixedWidth(widest + padding)
        self.content_changed()

    def next_speed(self):
        speeds = [s for s, _ in PLAY_SPEEDS]
        self.set_speed(speeds[(speeds.index(self.speed) + 1) % len(speeds)])

    def _play_step(self):
        if not self.step(1) or self.strip.gap >= len(self.objs):
            self.stop_play()

    def stop_play(self):
        if self.play_timer.isActive():
            self.play_timer.stop()
            self.play_button.setIcon(self.play_icon)

    def on_marker_drag(self, gap):
        """Preview only (visibility); the real move happens once, on release."""
        self.stop_play()
        if not self._alive_source() or self.busy():
            return
        self._drag_gap = gap
        self.source.preview(self.objs, gap)
        self._refresh()

    def on_marker_release(self):
        gap, self._drag_gap = self._drag_gap, None
        if gap is not None and self._alive_source():
            self.source.finish_drag(self.objs, gap)
        self._refresh()

    def on_hover(self, i):
        obj = self.obj(i)
        if obj is None:
            FreeCADGui.Selection.clearPreselection()
            return
        top, sub = self.source.path(obj)
        FreeCADGui.Selection.setPreselection(top, sub)

    def select(self, obj):
        """Select obj as the tree would; the timeline shown stays, whatever obj belongs to."""
        top, sub = self.source.path(obj)
        self._selecting = True
        try:
            FreeCADGui.Selection.clearSelection()
            FreeCADGui.Selection.addSelection(top, sub)
        finally:
            self._selecting = False

    def on_click(self, i):
        self.stop_play()
        obj = self.obj(i)
        if obj is None:
            FreeCADGui.Selection.clearSelection()
        else:
            self.select(obj)

    def edit(self, i):
        obj = self.obj(i)
        if obj is None or self.busy():
            return
        FreeCADGui.getDocument(obj.Document.Name).setEdit(obj, 0)

    def toggle_off(self, i):
        obj = self.obj(i)
        if obj is not None and not self.busy():
            self.source.toggle_off(self.objs, obj)

    def show_in_tree(self, i):
        obj = self.obj(i)
        if obj is not None:
            self.select(obj)
            FreeCADGui.runCommand("Std_TreeSelection")

    def on_menu(self, i, pos):
        obj = self.obj(i)
        if obj is None:
            return
        menu = QtWidgets.QMenu(self)
        menu.addAction("Edit", lambda: self.edit(i))
        text = self.source.off_action(obj)
        if text:
            menu.addAction(text, lambda: self.toggle_off(i))
        stops = self.strip.stops
        before = max((stop for stop in stops if stop <= i), default=0)
        after = min((stop for stop in stops if stop > i), default=len(self.objs))
        menu.addSeparator()
        menu.addAction("Roll to before", lambda: self.roll_to(before))
        menu.addAction("Roll to after", lambda: self.roll_to(after))
        menu.addSeparator()
        menu.addAction("Show in tree", lambda: self.show_in_tree(i))
        menu.exec(pos)

    def can_drop(self, index, drop):
        if not self._alive_source() or not self.source.can_reorder:
            return False
        return 0 <= index < len(self.objs) and self.source.can_drop(self.objs, index, drop)

    def on_reorder(self, index, drop):
        if not self.can_drop(index, drop) or self.busy():
            return
        feature = self.objs[index]
        try:
            broken = self.source.move(self.objs, index, drop)
        except Exception as error:  # FreeCAD refused it; the move was undone
            QtWidgets.QMessageBox.warning(
                self, "Timeline", f"Can't move {feature.Label} there: {error}"
            )
            return
        if broken:
            QtWidgets.QMessageBox.warning(
                self, "Timeline", f"Can't move {feature.Label} there:\n\n" + "\n".join(broken)
            )


_host = None


class ViewHost(QtCore.QObject):
    """Keeps the timeline floating along the bottom of the active 3D view, over the model.

    It is no dock: nothing can float it, dock it elsewhere or overlay it, and it is not there over
    other windows, such as the CAM simulator's or a drawing. As wide as its content, so the rest of
    the view's bottom edge still takes clicks. FreeCAD's side panels, as overlays, end just above
    it, as they do above FreeCAD's own bottom overlay.
    """

    def __init__(self, mw):
        super().__init__(mw)
        self.mw = mw
        self.shown = FreeCAD.ParamGet(PREFS).GetBool(SHOWN, True)
        self.panel = TimelinePanel(mw)
        self.panel.on_content = self.place
        self.panel.hide()
        self.shortened = set()  # side panels ended above the strip
        self.floor = None  # bottom edge of the last view, where FreeCAD ends the side panels
        self._shortening = False
        # FreeCAD's side panels over the view, as overlays: they end above the strip
        self.sides = [
            w for w in mw.findChildren(QtWidgets.QTabWidget) if w.objectName() in SIDE_PANELS
        ]
        for side in self.sides:
            side.installEventFilter(self)
        # The views come and go; FreeCAD's window area, which holds them, stays. Its size is theirs
        # in tabbed mode, and the poll catches a view moved or opened in a window of its own.
        self.mdi = mw.findChild(QtWidgets.QMdiArea)
        if self.mdi is not None:
            self.mdi.installEventFilter(self)
            self.mdi.subWindowActivated.connect(self.place)
            self.panel.poll_timer.timeout.connect(self.place)
        self.panel.set_running(self.shown)

    def active_view(self):
        """The 3D view in front in FreeCAD's window area, looked up anew each time so the strip
        never holds on to a view FreeCAD may delete."""
        window = self.mdi.currentSubWindow() if self.mdi is not None else None
        view = window.widget() if window is not None else None
        if view is None or not view.inherits("Gui::View3DInventor"):
            return None
        if not view.isVisible() or view.window() is not self.mw:
            return None
        return view

    def eventFilter(self, watched, event):
        if event.type() in (
            QtCore.QEvent.Resize,
            QtCore.QEvent.Move,
            QtCore.QEvent.Show,
            QtCore.QEvent.Hide,
        ):
            if watched is self.mdi:
                self.place()
            elif not self._shortening:
                self.make_room(watched)
        return False

    def make_room(self, side):
        """End side above the strip, or down to the view's bottom again once the strip is gone."""
        panel = self.panel
        box = side.geometry()
        top = panel.geometry().top()
        overlaps = (
            panel.isVisible()
            and side.isVisible()
            and box.top() < top <= box.bottom()
            and box.left() < panel.geometry().right()
            and panel.geometry().left() < box.right()
        )
        self._shortening = True
        try:
            if overlaps:
                self.shortened.add(side)
                side.setGeometry(box.x(), box.y(), box.width(), top - box.y())
            elif side in self.shortened and not panel.isVisible():
                self.shortened.discard(side)
                if self.floor is not None and box.bottom() < self.floor:
                    # less the gap the user set for that side in FreeCAD's overlay settings
                    gap = FreeCAD.ParamGet(OVERLAY_PARAMS + side.objectName()).GetInt("Offset2", 0)
                    side.setGeometry(box.x(), box.y(), box.width(), self.floor - gap - box.y())
        finally:
            self._shortening = False

    def place(self, _window=None):
        view, panel = self.active_view(), self.panel
        if not self.shown or view is None:
            if panel.isVisible():
                panel.hide()
                self.make_room_all()
            return
        area = view.centralWidget() or view
        corner = area.mapTo(self.mw, QtCore.QPoint(0, 0))
        height = panel.sizeHint().height()
        self.floor = corner.y() + area.height()
        box = QtCore.QRect(
            corner.x(), self.floor - height, min(panel.content_width(), area.width()), height
        )
        if panel.isVisible() and panel.geometry() == box:
            return
        panel.setGeometry(box)
        panel.show()
        panel.raise_()
        self.make_room_all()

    def make_room_all(self):
        for side in self.sides:
            self.make_room(side)

    def toggle(self):
        self.shown = not self.shown
        FreeCAD.ParamGet(PREFS).SetBool(SHOWN, self.shown)
        self.panel.set_running(self.shown)
        self.place()


def install():
    """Make the timeline, once."""
    global _host
    if _host is None:
        _host = ViewHost(FreeCADGui.getMainWindow())
    return _host


def toggle():
    install().toggle()
