# SPDX-License-Identifier: LGPL-2.1-or-later
# SPDX-FileCopyrightText: 2026 Billy Huddleston <billy@ivdc.com>
# SPDX-FileNotice: Part of the Evolution add-on.

"""Timeline for Part workbench models, which have no Body, no Tip and no Suppressed.

A model is a finished result plus everything it is built from, in creation order. Part operations
never change their inputs, so every step's result already exists and rolling back is visibility
alone: at gap g, show what the first g steps made that none of them used up.
"""

ATTACHMENT_PROPS = ("AttachmentSupport", "Support")


def in_body(obj):
    group = obj.getParentGeoFeatureGroup()
    return group is not None and group.isDerivedFrom("PartDesign::Body")


def is_step(obj):
    """A shape outside any Body. A Body itself counts; what is inside it is its own timeline."""
    return obj.isDerivedFrom("Part::Feature") and not in_body(obj)


def links(obj):
    return [o for o in obj.OutList if is_step(o)]


def uses(obj):
    """What obj uses up: its links, less those it is only attached to.

    A sketch mapped onto a face of a Cut doesn't use the Cut up; an Extrusion of that sketch does.
    """
    attached = set()
    for prop in ATTACHMENT_PROPS:
        if prop in obj.PropertiesList:
            attached.update(item[0].Name for item in getattr(obj, prop) or [])
    return [o for o in obj.OutList if o.Name not in attached]


def consumed(obj):
    """The steps obj uses up."""
    return [o for o in uses(obj) if is_step(o)]


def users(obj):
    return [user for user in obj.InList if is_step(user) and obj in consumed(user)]


def creation_order(doc):
    return {obj.Name: i for i, obj in enumerate(doc.Objects)}


def model_root(obj):
    """The finished result obj ends up in: follow what uses it up until nothing does.

    Something used by two models belongs to the one made last. Returns None for objects that
    aren't steps (a spreadsheet, a group). A feature inside a Body stands for its Body.
    """
    if not is_step(obj):
        if not in_body(obj):
            return None
        obj = obj.getParentGeoFeatureGroup()
    roots = {}
    seen = {obj.Name}
    stack = [obj]
    while stack:
        current = stack.pop()
        up = users(current)
        if not up:
            roots[current.Name] = current
        for user in up:
            if user.Name not in seen:
                seen.add(user.Name)
                stack.append(user)
    order = creation_order(obj.Document)
    return max(roots.values(), key=lambda o: order[o.Name])


def steps(root):
    """root and every step it is built from, in creation order."""
    found = {root.Name: root}
    stack = [root]
    while stack:
        for dep in links(stack.pop()):
            if dep.Name not in found:
                found[dep.Name] = dep
                stack.append(dep)
    order = creation_order(root.Document)
    return sorted(found.values(), key=lambda o: order[o.Name])


def visibility(objs, gap):
    """Name -> shown, for the model rolled back to gap."""
    used = set()
    for obj in objs[:gap]:
        used.update(o.Name for o in consumed(obj))
    return {obj.Name: i < gap and obj.Name not in used for i, obj in enumerate(objs)}


def gui_path(obj):
    """(top object, subname) for selecting obj the way the tree does."""
    for top, sub in obj.Parents:
        return top, sub
    return obj, ""
