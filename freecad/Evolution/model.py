# SPDX-License-Identifier: LGPL-2.1-or-later
# SPDX-FileCopyrightText: 2026 Billy Huddleston <billy@ivdc.com>
# SPDX-FileNotice: Part of the Evolution add-on.

"""Timeline model: a PartDesign Body's features in order, with the Tip as the marker.

Nothing here needs the GUI, so the tests run it headless.
"""

from . import part

TIP_MOVE = "Move tip"
FEATURE_MOVE = "Move a feature inside body"
SUPPRESS = "Toggle suppress"

MARKER = "EvolutionMarker"
MARKER_DOC = "Name of the item just before the timeline marker, when the Tip alone can't place it"
START = "-"


def is_base_feature(obj):
    """The FeatureBase a Body makes for its BaseFeature; it always stays first."""
    return obj.isDerivedFrom("PartDesign::FeatureBase")


def can_be_tip(obj):
    """Only PartDesign features hold a Body's Tip (see PartDesign_MoveTip)."""
    return obj.isDerivedFrom("PartDesign::Feature")


def items(body):
    """The Body's Group in order, without the features a MultiTransform owns."""
    owned = set()
    for obj in body.Group:
        if obj.isDerivedFrom("PartDesign::MultiTransform"):
            owned.update(o.Name for o in obj.Transformations)
    return [obj for obj in body.Group if obj.Name not in owned]


def tip_index(body, objs):
    """Position of the Tip in objs, or -1 when the Body has no Tip."""
    tip = body.Tip
    if tip is None:
        return -1
    for i, obj in enumerate(objs):
        if obj == tip:
            return i
    return -1


def is_sketch(obj):
    return obj.isDerivedFrom("Part::Part2DObject")


def sketch_visibility(objs, gap):
    """Sketch name -> shown at gap: made before the marker and not used up by a feature yet.

    PartDesign hides a sketch once a feature uses it, so without this, stepping onto a sketch
    shows no change at all.
    """
    used = set()
    for obj in objs[:gap]:
        used.update(o.Name for o in part.uses(obj))
    return {
        obj.Name: i < gap and obj.Name not in used for i, obj in enumerate(objs) if is_sketch(obj)
    }


def tip_flags(objs):
    return [can_be_tip(obj) for obj in objs]


def marker_slots(flags):
    """Indexes the Tip can be at: -1 (no Tip) and every Tip holder.

    flags holds can_be_tip() for each item, in order.
    """
    return [-1] + [i for i, flag in enumerate(flags) if flag]


def marker_gap(flags, tip):
    """Default marker gap for a Tip at index tip: just before the next Tip holder.

    Gap g sits before item g; len(flags) is after the last item. Items before the gap are in the
    model. Body.addObject puts a new feature in this same gap.
    """
    after = range(tip + 1, len(flags))
    return next((i for i in after if flags[i]), len(flags))


def slot_for_gap(flags, gap):
    """The Tip for a marker in gap: the last Tip holder left of it."""
    return max(s for s in marker_slots(flags) if s < gap)


def tip_for_slot(objs, slot):
    return None if slot < 0 else objs[slot]


def stored_gap(body, objs):
    """The gap kept in the Body's marker property, or None when it is missing or stale.

    It is stale when the Tip moved without the timeline (undo aside), e.g. PartDesign_MoveTip or a
    new feature: then the Tip is no longer the last solid before the stored gap.
    """
    if MARKER not in body.PropertiesList:
        return None
    name = getattr(body, MARKER)
    names = [obj.Name for obj in objs]
    if name == START:
        gap = 0
    elif name in names:
        gap = names.index(name) + 1
    else:
        return None
    if slot_for_gap(tip_flags(objs), gap) != tip_index(body, objs):
        return None
    return gap


def current_gap(body, objs):
    gap = stored_gap(body, objs)
    if gap is None:
        gap = marker_gap(tip_flags(objs), tip_index(body, objs))
    return gap


def gui_path(body, obj):
    """(top object, subname) for selecting obj the way the tree does."""
    parents = body.Parents
    if parents:
        top, sub = parents[0]
        return top, f"{sub}{obj.Name}."
    return body, f"{obj.Name}."


def show_feature(body, feature):
    """Show only feature, as PartDesign_MoveTip does for the Tip; with None, hide every feature."""
    if feature is not None:
        feature.Visibility = True
        return
    for obj in body.Group:
        if obj.isDerivedFrom("PartDesign::Feature") and obj.Visibility:
            obj.Visibility = False


def show_tip(body):
    show_feature(body, body.Tip)


def preview_gap(body, objs, gap):
    """Show the Body as it would be at gap by visibility alone: no Tip change, no recompute.

    Each feature's own shape is already the solid up to it, so showing it is the rollback.
    """
    show_feature(body, tip_for_slot(objs, slot_for_gap(tip_flags(objs), gap)))


def set_gap(body, objs, gap, transaction=True):
    """Move the marker to gap: set the Tip to the last solid before it and recompute.

    The Tip alone can only put the marker before the next solid. Anywhere else (just past a sketch)
    is kept in a hidden string property on the Body, which is removed again once the marker is
    back where the Tip puts it. With transaction, the move is one undo step.
    """
    if gap == current_gap(body, objs):
        return False
    flags = tip_flags(objs)
    slot = slot_for_gap(flags, gap)
    tip = tip_for_slot(objs, slot)
    doc = body.Document
    if transaction:
        doc.openTransaction(TIP_MOVE)
    try:
        if body.Tip != tip:
            body.Tip = tip
        show_tip(body)
        if gap == marker_gap(flags, slot):
            if MARKER in body.PropertiesList:
                body.removeProperty(MARKER)
        else:
            if MARKER not in body.PropertiesList:
                body.addProperty(
                    "App::PropertyString", MARKER, "Evolution", MARKER_DOC, hidden=True
                )
            setattr(body, MARKER, objs[gap - 1].Name if gap > 0 else START)
        doc.recompute([body])
    except Exception:
        if transaction:
            doc.abortTransaction()
        raise
    if transaction:
        doc.commitTransaction()
    return True


def toggle_suppressed(body, obj):
    doc = obj.Document
    doc.openTransaction(SUPPRESS)
    try:
        obj.Suppressed = not obj.Suppressed
        doc.recompute([body])
    except Exception:
        doc.abortTransaction()
        raise
    doc.commitTransaction()


def linked(value):
    """The objects in a link property's value: an object, (object, subs), or lists of those."""
    if isinstance(value, (list, tuple)):
        return [obj for item in value for obj in linked(item)]
    return [value] if hasattr(value, "OutList") else []


def direct_uses(obj):
    """What obj links to, less its BaseFeature: Body relinks that on every move by itself.

    The base still counts when another link names it too, e.g. a Fillet's Base edges.
    """
    base = getattr(obj, "BaseFeature", None)
    uses = [dep for dep in obj.OutList if dep != base]
    if base is not None:
        for name in obj.PropertiesList:
            if name in ("BaseFeature", "_Body"):
                continue
            if not obj.getTypeIdOfProperty(name).startswith("App::PropertyLink"):
                continue
            if base in linked(getattr(obj, name)):
                uses.append(base)
                break
    return uses


def reach(obj):
    """Everything obj depends on; empty if the graph is already broken."""
    try:
        return obj.OutListRecursive
    except Exception:
        return []


def order_violations(order):
    """(item, dependency) name pairs where an item comes before something it uses.

    Links through objects outside the Body (a binder's source, say) are followed to the end.
    """
    position = {obj.Name: i for i, obj in enumerate(order)}
    found = set()
    for here, obj in enumerate(order):
        for dep in direct_uses(obj):
            for used in [dep] if dep.Name in position else reach(dep):
                if position.get(used.Name, -1) > here:
                    found.add((obj.Name, used.Name))
    return found


def moved_order(group, feature, target):
    """group with feature taken out and put back just after target (None = the start)."""
    order = [obj for obj in group if obj != feature]
    at = 0 if target is None else order.index(target) + 1
    return order[:at] + [feature] + order[at:]


def can_move(objs, index, drop):
    """Whether moving objs[index] to the gap before objs[drop] changes anything and is allowed.

    drop runs from 0 (before the first item) to len(objs) (after the last).
    """
    if drop in (index, index + 1):
        return False
    if is_base_feature(objs[index]):
        return False
    return not (drop == 0 and objs and is_base_feature(objs[0]))


def moved_tip(body, feature, target):
    """The Tip for a move, or None to leave it: dropped right after the Tip, the feature joins
    the model and becomes the Tip, as PartDesign_MoveFeatureInTree offers. (The Tip itself
    moved earlier needs nothing: taking it out of the Body hands the Tip to the solid before it.)
    """
    tip = body.Tip
    if tip is not None and target == tip and can_be_tip(feature):
        return feature
    return None


def failing(body):
    return {obj.Name for obj in body.Group if "Invalid" in obj.State}


def move_feature(body, feature, target):
    """Move feature to just after target (None = the start), as PartDesign_MoveFeatureInTree does.

    The new order is checked before anything changes: a feature can't come before something it
    uses, so neither can be moved past the other. A move that passes but leaves a feature failing
    to recompute (a Chamfer whose edges came from the moved Pocket) is undone too. Returns why it
    was refused, one line per problem, empty on success.
    """
    doc = body.Document
    group = body.Group
    broken = order_violations(moved_order(group, feature, target)) - order_violations(group)
    if broken:
        pairs = sorted((doc.getObject(a).Label, doc.getObject(b).Label) for a, b in broken)
        return [f"{a} uses {b}" for a, b in pairs]
    failed_before = failing(body)
    tip = moved_tip(body, feature, target)
    doc.openTransaction(FEATURE_MOVE)
    try:
        body.removeObject(feature)
        body.insertObject(feature, target, True)
        if tip is not None and body.Tip != tip:
            body.Tip = tip
            if MARKER in body.PropertiesList:
                body.removeProperty(MARKER)
            show_tip(body)
        try:
            body.OutListRecursive
        except Exception:
            raise ValueError("the move made a circular dependency") from None
        doc.recompute([body])
        newly = failing(body) - failed_before
    except Exception:
        doc.abortTransaction()
        raise
    if newly:
        doc.abortTransaction()
        doc.recompute([body])
        labels = sorted(doc.getObject(name).Label for name in newly)
        return [f"{label} would fail to recompute" for label in labels]
    doc.commitTransaction()
    return []
