# SPDX-License-Identifier: LGPL-2.1-or-later
# SPDX-FileCopyrightText: 2026 Billy Huddleston <billy@ivdc.com>
# SPDX-FileNotice: Part of the Evolution add-on.

"""Timeline for a CAM Job: its operations in order, each dressup chain kept together.

Nothing here imports CAM until a selection is known to be in a Job, so sessions without CAM
never load it.
"""

JOB_MODULE = "Path.Main.Job"
OP_MOVE = "Move operation"
ACTIVE_TOGGLE = "Toggle operation active"


def proxy_module(obj):
    return getattr(getattr(obj, "Proxy", None), "__module__", "") or ""


def is_job(obj):
    return proxy_module(obj) == JOB_MODULE


def is_dressup(obj):
    """Same test as Path.Base.Util.baseOp: a Path.Dressup proxy with a Base."""
    return proxy_module(obj).startswith("Path.Dressup") and getattr(obj, "Base", None) is not None


def find_job(obj):
    """The Job obj belongs to, or None. CAM is imported only for objects under a Path object."""
    if is_job(obj):
        return obj
    if not obj.TypeId.startswith("Path::") and not any(
        o.TypeId.startswith("Path::") for o in obj.InListRecursive
    ):
        return None
    try:
        from PathScripts.PathUtils import findParentJob
    except ImportError:
        return None
    return findParentJob(obj)


def chain(entry):
    """[base op, first dressup, ..., entry] for one entry of the Job's operation list."""
    objs = [entry]
    while is_dressup(objs[-1]):
        objs.append(objs[-1].Base)
    return objs[::-1]


def chains(job):
    """The Job's entries as chains, in order. An entry that is another's base is left out."""
    entries = list(job.Operations.Group)
    result = [chain(entry) for entry in entries]
    inner = {obj.Name for objs in result for obj in objs[:-1]}
    return [objs for objs in result if objs[-1].Name not in inner]


def bounds(groups):
    """Gap index at the start of each chain, plus the end: the only places the marker stops."""
    stops = [0]
    for objs in groups:
        stops.append(stops[-1] + len(objs))
    return stops


def entry_order(job, groups, index, drop):
    """The Job's new entry list with the chain holding item index moved to gap drop.

    drop must be a chain boundary from bounds(); returns None when nothing would change.
    """
    stops = bounds(groups)
    which = max(i for i, start in enumerate(stops[:-1]) if start <= index)
    target = stops.index(drop)
    if target in (which, which + 1):
        return None
    tops = [objs[-1] for objs in groups]
    moving = tops[which]
    # work on the Job's own list, so anything else it holds (a base a dressup left behind) stays
    order = [o for o in job.Operations.Group if o != moving]
    if target == len(groups):
        at = order.index(tops[-1]) + 1
    else:
        at = order.index(tops[target])
    order.insert(at, moving)
    return order


def move_chain(job, groups, index, drop):
    order = entry_order(job, groups, index, drop)
    if order is None:
        return False
    doc = job.Document
    doc.openTransaction(OP_MOVE)
    try:
        job.Operations.Group = order
    except Exception:
        doc.abortTransaction()
        raise
    doc.commitTransaction()
    return True


def toggle_active(obj, top):
    """Flip an op's Active and recompute its chain up to top, the dressup the Job lists."""
    doc = obj.Document
    doc.openTransaction(ACTIVE_TOGGLE)
    try:
        obj.Active = not obj.Active
        doc.recompute([top])
    except Exception:
        doc.abortTransaction()
        raise
    doc.commitTransaction()
