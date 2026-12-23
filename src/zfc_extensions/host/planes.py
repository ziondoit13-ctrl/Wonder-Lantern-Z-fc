"""Validation shared by the in-place NV16 and NV12 host references."""


def writable_planes(y, uv, width, height, ys, cs, fmt):
    """Check the active extents before either plane is changed, including aliased views."""
    if (fmt not in (1, 2) or width <= 0 or height <= 0 or width % 2 or height % fmt
            or min(ys, cs) < width or y is uv):
        return False
    views = []
    for plane, rows, stride in ((y, height, ys), (uv, height // fmt, cs)):
        size = (rows - 1) * stride + width
        if len(plane) < size:
            return False
        if isinstance(plane, list):
            continue
        try:
            view = memoryview(plane)
        except TypeError:
            return False
        if view.readonly or view.format != 'B' or view.ndim != 1 or not view.c_contiguous:
            return False
        views.append(view[:size])
    if len(views) == 2:
        import numpy as np
        if np.shares_memory(np.asarray(views[0]), np.asarray(views[1])):
            return False
    return True
