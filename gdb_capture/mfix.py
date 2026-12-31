"""GDAL's OpenFileGDB writer cannot re-write a measured (M) geometry whose M value is NaN ("Cannot encode M value"),
so any attribute or geometry edit on such a feature fails to save. Before a commit, set NaN M values to 0 on the
features that were edited."""
import math
from qgis.core import QgsWkbTypes, QgsGeometry, QgsPoint, QgsVertexId


def _fix_geometry(g):
    """-> new QgsGeometry with NaN M replaced by 0, or None if nothing to change."""
    if g.isNull() or not QgsWkbTypes.hasM(g.wkbType()):
        return None
    abs_g = g.constGet().clone()
    changed = False
    for idx, v in enumerate(list(abs_g.vertices())):
        if math.isnan(v.m()):
            vid = QgsVertexId()
            abs_g.vertexIdFromVertexNr(idx, vid) if hasattr(abs_g, "vertexIdFromVertexNr") else None
            p = QgsPoint(v.x(), v.y(), v.z() if QgsWkbTypes.hasZ(g.wkbType()) else float("nan"), 0.0)
            if abs_g.moveVertex(vid, p):
                changed = True
    return QgsGeometry(abs_g) if changed else None


def fix_nan_m(layer):
    """Repair NaN M on every feature changed in the layer's edit buffer. Returns how many features were fixed."""
    if not layer.isEditable() or not QgsWkbTypes.hasM(layer.wkbType()):
        return 0
    buf = layer.editBuffer()
    if buf is None:
        return 0
    fids = set(buf.changedAttributeValues().keys()) | set(buf.changedGeometries().keys())
    n = 0
    for fid in fids:
        if fid < 0:                                   # newly added features are written as they are
            continue
        f = layer.getFeature(fid)
        fixed = _fix_geometry(f.geometry()) if f.isValid() else None
        if fixed is not None and layer.changeGeometry(fid, fixed):
            n += 1
    return n
