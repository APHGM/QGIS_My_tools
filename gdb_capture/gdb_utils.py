"""GDAL-level helpers: no hard-coded paths or layer names, everything is read from the user's GDB."""
import os
import shutil
from osgeo import gdal, ogr

gdal.UseExceptions()

GEOM_NAMES = {ogr.wkbPoint: "Point", ogr.wkbLineString: "Line", ogr.wkbPolygon: "Polygon"}


def _geom_label(layer):
    flat = ogr.GT_Flatten(layer.GetGeomType())
    flat = {ogr.wkbMultiPoint: ogr.wkbPoint, ogr.wkbMultiLineString: ogr.wkbLineString,
            ogr.wkbMultiPolygon: ogr.wkbPolygon}.get(flat, flat)
    return GEOM_NAMES.get(flat, "No geometry")


def list_layers(path):
    """Return [{'group','name','geom','count'}] for every feature class / table in the GDB."""
    ds = gdal.OpenEx(path, gdal.OF_VECTOR)
    groups = {}
    try:
        root = ds.GetRootGroup()
        for g in (root.GetGroupNames() or []):
            for n in (root.OpenGroup(g).GetVectorLayerNames() or []):
                groups[n] = g
    except Exception:
        pass
    out = []
    for i in range(ds.GetLayerCount()):
        lyr = ds.GetLayer(i)
        name = lyr.GetName()
        out.append({"group": groups.get(name, ""), "name": name,
                    "geom": _geom_label(lyr), "count": lyr.GetFeatureCount()})
    return out


def create_empty_from_template(template, dest, layer_names, progress=None):
    """Create a new GDB at `dest` holding empty copies (fields, domains, SRS) of the chosen layers."""
    if os.path.exists(dest):
        raise FileExistsError(dest)
    src = gdal.OpenEx(template, gdal.OF_VECTOR)
    for i, name in enumerate(layer_names):
        opts = gdal.VectorTranslateOptions(
            format="OpenFileGDB", layers=[name], layerName=name,
            accessMode=None if i == 0 else "append", options=["-limit", "0"])
        gdal.VectorTranslate(dest, src, options=opts)
        if progress:
            progress(i + 1, len(layer_names))
    return dest


def create_with_hints(template, dest, layer_names, progress=None):
    from . import form_setup
    hints = form_setup.learn_defaults(template, layer_names)
    create_empty_from_template(template, dest, layer_names, progress)
    form_setup.save_hints(dest, hints)
    return dest
