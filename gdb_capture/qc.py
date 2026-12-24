"""Automated QC of captured GDB layers: schema, attribute lists, mandatory fields, geometry.
Pure checks (no GUI). run_qc() returns a list of issue dicts; write_report() saves CSV + GeoPackage."""
import csv
import os
from collections import defaultdict
from osgeo import ogr
from qgis.core import (QgsGeometry, QgsFeatureRequest, QgsSpatialIndex, QgsPointXY, NULL, QgsVectorLayer,
                       QgsField, QgsFields, QgsFeature, QgsWkbTypes, QgsVectorFileWriter, QgsProject,
                       QgsCoordinateTransformContext)
from qgis.PyQt.QtCore import QMetaType

from . import form_setup

CHECKS = [
    ("crs", "Coordinate system is the expected one"),
    ("schema", "Layers, fields, types match the reference GDB"),
    ("lists", "Values exist in the dropdown lists (CSV), Sub_Class belongs to its Class"),
    ("code", "Code equals Sub_Class"),
    ("mandatory", "Mandatory (NOT NULL) fields are filled"),
    ("geometry", "Geometry is present, valid and not tiny/zero-length"),
    ("duplicates", "No duplicate geometries / points"),
    ("overlaps", "Building and land-use polygons do not overlap"),
]
OVERLAP_LAYERS = {"buildingfootprint", "ulu_poly"}
DEFAULTS = {"expected_crs": "EPSG:32643", "min_area": 1.0, "min_length": 0.1,
            "overlap_tol": 0.05, "point_tol": 0.05, "max_per_check": 500}


def _lname(layer):
    """GDB layer name from the source, so renamed layers (e.g. "Dehagam - Road_CLine") are still recognised."""
    for part in layer.source().split("|")[1:]:
        if part.lower().startswith("layername="):
            return part.split("=", 1)[1]
    return layer.name()


def _blank(v):
    return v is None or v == NULL or (isinstance(v, str) and not v.strip())


def _gdb_of(layer):
    src = layer.source().split("|")[0]
    return src if src.lower().endswith(".gdb") else None


def _load_rows(csv_path):
    """-> lists {(layer,field): set(codes)}, parents {(layer,field): (parent_field, {parent_code: set(codes)})}"""
    lists, parents = defaultdict(set), {}
    if not csv_path or not os.path.exists(csv_path):
        return lists, parents
    with open(csv_path, newline="", encoding="utf-8-sig") as fh:
        for r in csv.DictReader(fh):
            if not r.get("layer") or not r.get("field") or r.get("code") is None:
                continue
            k = (r["layer"].strip().lower(), r["field"].strip().lower())
            code = r["code"].strip()
            lists[k].add(code)
            pf, pc = (r.get("parent_field") or "").strip(), (r.get("parent_code") or "").strip()
            if pf and pc:
                parents.setdefault(k, (pf.lower(), defaultdict(set)))[1][pc].add(code)
    return lists, parents


def _lookup(d, layer, field):
    return d.get((layer.lower(), field.lower())) or d.get(("*", field.lower()))


def _where(geom):
    if geom is None or geom.isNull():
        return None
    p = geom.pointOnSurface() if geom.type() != QgsWkbTypes.GeometryType.PointGeometry else geom
    if p is None or p.isNull():
        p = geom.centroid()
    return p.asPoint() if not p.isNull() else None


def _schema_issues(layer, ref_path):
    """Compare field names/types/widths of `layer` with the same layer in the reference GDB."""
    out = []
    ds = ogr.Open(ref_path)
    rl = ds.GetLayerByName(_lname(layer)) if ds else None
    if rl is None:
        return [("Layer not in reference GDB", "")]
    rd = rl.GetLayerDefn()
    ref = {rd.GetFieldDefn(i).GetName().lower(): rd.GetFieldDefn(i) for i in range(rd.GetFieldCount())}
    have = {f.name().lower(): f for f in layer.fields()}
    for n, fd in ref.items():
        if n not in have:
            out.append((f"Missing field {fd.GetName()}", fd.GetName()))
            continue
        f = have[n]
        rt = fd.GetTypeName().lower()
        if f.typeName().lower().split("(")[0] != rt.split("(")[0] and not (
                rt.startswith(("string", "text")) and f.typeName().lower().startswith(("str", "text", "varchar"))):
            out.append((f"Field {fd.GetName()} type is {f.typeName()}, expected {fd.GetTypeName()}", fd.GetName()))
        elif rt.startswith(("string", "text")) and fd.GetWidth() and f.length() and f.length() != fd.GetWidth():
            out.append((f"Field {fd.GetName()} width is {f.length()}, expected {fd.GetWidth()}", fd.GetName()))
    for n, f in have.items():
        if n not in ref and n not in ("objectid", "shape_length", "shape_area", "shape"):
            out.append((f"Extra field {f.name()} not in reference", f.name()))
    return out


def run_qc(layers, selected, reference_gdb=None, csv_path=None, opts=None, progress=None):
    """layers: [QgsVectorLayer]; selected: set of check ids. Returns issue dicts:
    layer, fid, check, field, detail, point(QgsPointXY|None), crs(QgsCoordinateReferenceSystem)."""
    o = dict(DEFAULTS, **(opts or {}))
    cap = int(o["max_per_check"])
    issues = []
    counts = defaultdict(int)

    def add(lyr, fid, check, field, detail, point):
        key = (lyr.name(), check)
        counts[key] += 1
        if counts[key] == cap + 1:
            issues.append(dict(layer=lyr.name(), fid=None, check=check, field="",
                               detail=f"more than {cap} issues of this kind - list truncated", point=None, crs=lyr.crs()))
        if counts[key] <= cap:
            issues.append(dict(layer=lyr.name(), fid=fid, check=check, field=field, detail=detail,
                               point=point, crs=lyr.crs()))

    for n, lyr in enumerate(layers):
        if progress:
            progress(n, len(layers), lyr.name())
        real = _lname(lyr)
        low = real.lower()
        fields = list(lyr.fields())
        gdb = _gdb_of(lyr)
        lists, parents = _load_rows(csv_path or (form_setup.lists_csv_path(gdb) if gdb else None))
        fidx = {f.name().lower(): i for i, f in enumerate(fields)}
        sub = next((f.name() for f in fields if f.name().lower() == "sub_class"), None)
        codef = next((f.name() for f in fields if f.name().lower() == "code"), None)
        has_code_list = any(k[0] == low and k[1] == "sub_class" for k in lists)

        if "crs" in selected and lyr.crs().authid() != o["expected_crs"]:
            add(lyr, None, "crs", "", f"CRS is {lyr.crs().authid() or 'undefined'}, expected {o['expected_crs']}", None)
        if "schema" in selected and reference_gdb:
            for msg, fld in _schema_issues(lyr, reference_gdb):
                add(lyr, None, "schema", fld, msg, None)

        # mandatory: from GDB NOT NULL (same source of truth as the capture form)
        notnull = set()
        if "mandatory" in selected and gdb:
            ds = ogr.Open(gdb)
            ol = ds.GetLayerByName(real) if ds else None
            if ol is not None:
                d = ol.GetLayerDefn()
                for i in range(d.GetFieldCount()):
                    fd = d.GetFieldDefn(i)
                    if not fd.IsNullable() and fd.GetName().lower() not in ("objectid",) and \
                            not fd.GetName().lower().startswith("shape"):
                        notnull.add(fd.GetName())

        polys = lyr.geometryType() == QgsWkbTypes.GeometryType.PolygonGeometry
        lines = lyr.geometryType() == QgsWkbTypes.GeometryType.LineGeometry
        points = lyr.geometryType() == QgsWkbTypes.GeometryType.PointGeometry
        seen, pts = {}, {}
        feats = []
        for ft in lyr.getFeatures():
            g = ft.geometry()
            fid = ft.id()
            where = _where(g)
            if "geometry" in selected:
                if g is None or g.isNull() or g.isEmpty():
                    add(lyr, fid, "geometry", "", "Missing or empty geometry", None)
                else:
                    errs = g.validateGeometry()
                    if errs:
                        e = errs[0]
                        add(lyr, fid, "geometry", "", f"Invalid geometry: {e.what()}",
                            e.where() if e.hasWhere() else where)
                    if polys and not errs and g.area() < o["min_area"]:
                        add(lyr, fid, "geometry", "", f"Very small polygon ({g.area():.2f} sq m)", where)
                    if lines and g.length() < o["min_length"]:
                        add(lyr, fid, "geometry", "", f"Zero/very short line ({g.length():.3f} m)", where)
            if "duplicates" in selected and g is not None and not g.isNull():
                if points:
                    p = g.asPoint()
                    k = (round(p.x() / o["point_tol"]), round(p.y() / o["point_tol"]))
                    if k in pts:
                        add(lyr, fid, "duplicates", "", f"Point duplicates feature {pts[k]}", where)
                    else:
                        pts[k] = fid
                else:
                    k = g.asWkb().data()
                    if k in seen:
                        add(lyr, fid, "duplicates", "", f"Same geometry as feature {seen[k]}", where)
                    else:
                        seen[k] = fid
            if "mandatory" in selected:
                for fname in notnull:
                    if _blank(ft[fname]):
                        add(lyr, fid, "mandatory", fname, f"{fname} is empty (mandatory)", where)
            if "code" in selected and sub and codef:
                s, c = ft[sub], ft[codef]
                if not _blank(s) and not _blank(c) and str(s).strip() != str(c).strip():
                    add(lyr, fid, "code", codef, f"Code {c} does not equal Sub_Class {s}", where)
            if "lists" in selected and lists:
                for f in fields:
                    codes = _lookup(lists, real, f.name())
                    if not codes:
                        continue
                    v = ft[f.name()]
                    if _blank(v):
                        continue
                    sv = str(v).strip()
                    par = _lookup(parents, real, f.name())
                    if par and par[0] in fidx:
                        pv = ft[par[0]]
                        if _blank(pv):
                            add(lyr, fid, "lists", f.name(), f"{f.name()} = {sv} but {par[0]} is empty", where)
                        elif sv not in par[1].get(str(pv).strip(), set()):
                            add(lyr, fid, "lists", f.name(),
                                f"{f.name()} = {sv} is not a sub-class of {par[0]} = {pv}", where)
                    elif sv not in codes:
                        add(lyr, fid, "lists", f.name(), f"{f.name()} = {sv} is not in the list", where)
            if polys and "overlaps" in selected and low in OVERLAP_LAYERS and g is not None and not g.isNull():
                feats.append((fid, g))

        if feats:
            idx = QgsSpatialIndex()
            geoms = {}
            from qgis.core import QgsFeature as _F
            for fid, g in feats:
                f = _F(fid)
                f.setGeometry(g)
                idx.addFeature(f)
                geoms[fid] = g
            for fid, g in feats:
                for oid in idx.intersects(g.boundingBox()):
                    if oid <= fid:
                        continue
                    og = geoms[oid]
                    if g.intersects(og):
                        a = g.intersection(og).area()
                        if a > o["overlap_tol"]:
                            add(lyr, fid, "overlaps", "", f"Overlaps feature {oid} by {a:.2f} sq m",
                                _where(g.intersection(og)))
    return issues


def summary(issues, layers, selected):
    """-> {layer: {check: count}} including zeros so a clean run is visible."""
    out = {l.name(): {c: 0 for c in selected} for l in layers}
    for i in issues:
        if i["fid"] is None and i["detail"].startswith("more than"):
            continue
        out[i["layer"]][i["check"]] += 1
    return out


def to_layer(issues):
    """Memory point layer of the located issues (added to the project)."""
    crs = next((i["crs"] for i in issues if i["crs"].isValid()), None)
    uri = "Point?crs=%s" % (crs.authid() if crs else "EPSG:32643")
    vl = QgsVectorLayer(uri, "QC_Errors", "memory")
    pr = vl.dataProvider()
    pr.addAttributes([QgsField("layer", QMetaType.Type.QString), QgsField("feature_id", QMetaType.Type.LongLong),
                      QgsField("check", QMetaType.Type.QString), QgsField("field", QMetaType.Type.QString),
                      QgsField("detail", QMetaType.Type.QString)])
    vl.updateFields()
    fs = []
    for i in issues:
        if i["point"] is None or i["fid"] is None:
            continue
        f = QgsFeature(vl.fields())
        f.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(i["point"])))
        f.setAttributes([i["layer"], i["fid"], i["check"], i["field"], i["detail"]])
        fs.append(f)
    pr.addFeatures(fs)
    vl.updateExtents()
    return vl


def write_report(issues, base):
    """<base>.csv with every issue and <base>.gpkg with the located ones. Returns the two paths."""
    csv_path = base + ".csv"
    with open(csv_path, "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.writer(fh)
        w.writerow(["layer", "feature_id", "check", "field", "detail", "x", "y"])
        for i in issues:
            p = i["point"]
            w.writerow([i["layer"], "" if i["fid"] is None else i["fid"], i["check"], i["field"], i["detail"],
                        "" if p is None else round(p.x(), 3), "" if p is None else round(p.y(), 3)])
    gpkg = None
    vl = to_layer(issues)
    if vl.featureCount():
        opt = QgsVectorFileWriter.SaveVectorOptions()
        opt.driverName, opt.layerName = "GPKG", "QC_Errors"
        gpkg = base + ".gpkg"
        res = QgsVectorFileWriter.writeAsVectorFormatV3(vl, gpkg, QgsCoordinateTransformContext(), opt)
        if res[0] != QgsVectorFileWriter.WriterError.NoError:
            gpkg = None
    return csv_path, gpkg
