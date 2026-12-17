# SPDX-License-Identifier: LGPL-2.1-or-later
# SPDX-FileCopyrightText: 2026 Billy Huddleston <billy@ivdc.com>
# SPDX-FileNotice: Part of the Evolution add-on.

"""What a timeline shows: a PartDesign Body, a Part workbench model or a CAM Job. No GUI."""

from . import cam, model, part

REBUILD = 2
RESTYLE = 1


def alive(obj):
    try:
        return obj is not None and obj.Document is not None and bool(obj.Name)
    except Exception:
        return False


def restore(doc, saved):
    """Put back the visibility saved before rolling back."""
    if doc is None or not saved:
        return
    for name, shown in saved.items():
        obj = doc.getObject(name)
        if obj is not None and obj.Visibility != shown:
            obj.Visibility = shown


class BodySource:
    """The active Body: the Tip is the marker, moving it is undoable, items can be reordered."""

    empty_text = "Empty Body"
    can_reorder = True
    recompute_refresh = RESTYLE

    def __init__(self, body):
        self.body = body
        self.tip_name = self._tip_name()
        self.saved = None

    @property
    def anchor(self):
        return self.body

    @property
    def doc(self):
        return self.body.Document

    def alive(self):
        return alive(self.body)

    def same(self, other):
        return isinstance(other, BodySource) and other.body == self.body

    def items(self):
        return model.items(self.body)

    def gap(self, objs):
        return model.current_gap(self.body, objs)

    def set_gap(self, objs, gap):
        changed = model.set_gap(self.body, objs, gap)
        self.show_sketches(objs, gap)
        return changed

    def preview(self, objs, gap):
        model.preview_gap(self.body, objs, gap)
        self.show_sketches(objs, gap)

    def finish_drag(self, objs, gap):
        """Make the previewed gap real in one undo step, or put the view back if it didn't move."""
        if not model.set_gap(self.body, objs, gap):
            model.show_tip(self.body)
        self.show_sketches(objs, gap)

    def show_sketches(self, objs, gap):
        """Show the sketches drawn but not used yet; at the end, put back what the user had."""
        if gap >= len(objs):
            self.release()
            return
        if self.saved is None:
            self.saved = {o.Name: o.Visibility for o in objs if model.is_sketch(o)}
        sketches = model.sketch_visibility(objs, gap)
        for obj in objs:
            shown = sketches.get(obj.Name)
            if shown is not None and obj.Visibility != shown:
                obj.Visibility = shown

    def path(self, obj):
        return model.gui_path(self.body, obj)

    def watch(self, obj, prop, names):
        if obj == self.body:
            if prop == "Group":
                return REBUILD
            if prop in ("Tip", model.MARKER):
                return RESTYLE
        elif obj.Name in names:
            if prop in ("Suppressed", "Label"):
                return RESTYLE
            if prop == "Transformations":
                return REBUILD
        return None

    def _tip_name(self):
        tip = self.body.Tip
        return tip.Name if tip is not None else None

    def after_undo(self):
        """Undo puts the Tip back but not which feature is shown: show the Tip if it moved."""
        name = self._tip_name()
        if name != self.tip_name:
            model.show_tip(self.body)
            objs = self.items()
            self.show_sketches(objs, self.gap(objs))
        self.tip_name = name

    def note_tip(self):
        self.tip_name = self._tip_name()

    def stops(self, objs):
        return list(range(len(objs) + 1))

    def spans(self, objs):
        return []

    def is_off(self, obj):
        return bool(getattr(obj, "Suppressed", False))

    def off_action(self, obj):
        if not hasattr(obj, "Suppressed"):
            return None
        return "Unsuppress" if obj.Suppressed else "Suppress"

    def toggle_off(self, objs, obj):
        model.toggle_suppressed(self.body, obj)

    def can_drop(self, objs, index, drop):
        return model.can_move(objs, index, drop)

    def move(self, objs, index, drop):
        """Lines saying why the move was refused; empty when it went through."""
        feature = objs[index]
        target = objs[drop - 1] if drop > 0 else None
        if target is feature:
            return []
        return model.move_feature(self.body, feature, target)

    def release(self):
        restore(self.doc if self.alive() else None, self.saved)
        self.saved = None

    def suspend(self):
        """Put the user's sketch visibility back for a save, keeping the roll back."""
        restore(self.doc, self.saved)

    def resume(self):
        """Show the rolled back sketches again after a save."""
        if self.saved is not None:
            objs = self.items()
            self.show_sketches(objs, self.gap(objs))


class VisibilitySource:
    """A timeline rolled back by visibility alone, with the marker kept here.

    Nothing goes into the document. The items' own visibility is kept on the first move off the
    end and put back when the marker returns there, the items change, or the timeline moves on.
    """

    recompute_refresh = REBUILD
    can_reorder = False

    def __init__(self):
        self.rolled = None
        self.saved = None
        self.names = ()

    def items(self):
        objs = self.collect()
        names = tuple(o.Name for o in objs)
        if names != self.names:
            self.release()
            self.names = names
        return objs

    def gap(self, objs):
        return len(objs) if self.rolled is None else min(self.rolled, len(objs))

    def set_gap(self, objs, gap):
        if gap == self.gap(objs):
            return False
        if gap >= len(objs):
            self.release()
            return True
        if self.saved is None:
            self.saved = {o.Name: o.Visibility for o in objs}
        shown = self.shown(objs, gap)
        for obj in objs:
            if obj.Visibility != shown[obj.Name]:
                obj.Visibility = shown[obj.Name]
        self.rolled = gap
        return True

    def preview(self, objs, gap):
        self.set_gap(objs, gap)

    def finish_drag(self, objs, gap):
        pass

    def release(self):
        """Back to the end: restore the visibility the items had before rolling back."""
        restore(self.doc if self.alive() else None, self.saved)
        self.saved, self.rolled = None, None

    def suspend(self):
        """Put the user's visibility back for a save, so the file never keeps a roll back."""
        restore(self.doc, self.saved)

    def resume(self):
        """Roll back again after a save."""
        if self.rolled is None or self.saved is None:
            return
        objs = self.collect()
        shown = self.shown(objs, self.rolled)
        for obj in objs:
            if obj.Name in shown and obj.Visibility != shown[obj.Name]:
                obj.Visibility = shown[obj.Name]

    def path(self, obj):
        return part.gui_path(obj)

    def stops(self, objs):
        return list(range(len(objs) + 1))

    def spans(self, objs):
        return []

    def is_off(self, obj):
        return False

    def off_action(self, obj):
        return None

    def can_drop(self, objs, index, drop):
        return False

    def after_undo(self):
        pass

    def note_tip(self):
        pass


class PartSource(VisibilitySource):
    """A Part model: what each step made shows until a later step uses it up."""

    empty_text = "Empty model"

    def __init__(self, root):
        super().__init__()
        self.root = root

    @property
    def anchor(self):
        return self.root

    @property
    def doc(self):
        return self.root.Document

    def alive(self):
        return alive(self.root)

    def same(self, other):
        return isinstance(other, PartSource) and other.root == self.root

    def collect(self):
        """The model's steps. A new operation that uses up the result becomes the new end."""
        self.root = part.model_root(self.root) or self.root
        return part.steps(self.root)

    def shown(self, objs, gap):
        return part.visibility(objs, gap)

    def watch(self, obj, prop, names):
        if prop == "Label" and obj.Name in names:
            return RESTYLE
        return None


class JobSource(VisibilitySource):
    """A CAM Job: its operations in order, each dressup chain one unit.

    The marker stops only between chains. Paths past it are hidden; before it, the user's own
    visibility stands. Chains can be dragged to a new place in the Job, but never split.
    """

    empty_text = "No operations"
    recompute_refresh = RESTYLE
    can_reorder = True

    def __init__(self, job):
        super().__init__()
        self.job = job
        self.groups = []

    @property
    def anchor(self):
        return self.job

    @property
    def doc(self):
        return self.job.Document

    def alive(self):
        return alive(self.job)

    def same(self, other):
        return isinstance(other, JobSource) and other.job == self.job

    def collect(self):
        self.groups = cam.chains(self.job)
        return [obj for objs in self.groups for obj in objs]

    def stops(self, objs):
        return cam.bounds(self.groups)

    def spans(self, objs):
        starts = cam.bounds(self.groups)
        return [(start, start + len(g)) for start, g in zip(starts, self.groups) if len(g) > 1]

    def shown(self, objs, gap):
        return {o.Name: i < gap and self.saved[o.Name] for i, o in enumerate(objs)}

    def is_off(self, obj):
        return getattr(obj, "Active", True) is False

    def off_action(self, obj):
        if not hasattr(obj, "Active"):
            return None
        return "Activate" if not obj.Active else "Deactivate"

    def toggle_off(self, objs, obj):
        top = next(g[-1] for g in self.groups if obj in g)
        cam.toggle_active(obj, top)

    def can_drop(self, objs, index, drop):
        if drop not in self.stops(objs):
            return False
        return cam.entry_order(self.job, self.groups, index, drop) is not None

    def move(self, objs, index, drop):
        cam.move_chain(self.job, self.groups, index, drop)
        return []

    def watch(self, obj, prop, names):
        if obj == self.job.Operations and prop == "Group":
            return REBUILD
        if obj.Name in names:
            if prop in ("Label", "Active"):
                return RESTYLE
            if prop == "Base":
                return REBUILD
        return None
