"""Automated QC of captured GDB layers: schema, attribute lists, mandatory fields, geometry.
Pure checks (no GUI). run_qc() returns a list of issue dicts; write_report() saves CSV + GeoPackage."""
import csv
import os
import re
from collections import defaultdict
from osgeo import ogr
from qgis.core import (QgsGeometry, QgsFeatureRequest, QgsSpatialIndex, QgsPointXY, NULL, QgsVectorLayer,
                       QgsField, QgsFields, QgsFeature, QgsWkbTypes, QgsVectorFileWriter, QgsProject,
                       QgsCoordinateTransformContext, Qgis)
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
    ("bld_cut", "Each building sits inside ONE land-use polygon (cut the land use at buildings that straddle a boundary)"),
    ("bld_class", "Building Class matches the land-use Class it sits in"),
    ("lu_review", "Vacant land that contains buildings, is small, or is mostly surrounded by Residential (review list)"),
]
OVERLAP_LAYERS = {"buildingfootprint", "ulu_poly"}
DEFAULTS = {"expected_crs": "EPSG:32643", "min_area": 1.0, "min_length": 0.1,
            "overlap_tol": 0.05, "cut_tol": 1.0, "vac_small": 600.0, "point_tol": 0.05, "max_per_check": 500}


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


def _locate_internal(g, what):
    """QGIS's internal validator reports the position of a segment intersection only roughly (often metres away
    from the geometry). Re-compute it from the two named segments so the marker sits exactly on the problem."""
    m = re.search(r"segments (\d+) and (\d+) of line (\d+)", what or "")
    if not m:
        return None
    a, b, n = (int(x) for x in m.groups())
    try:
        t = g.type()
        if t == QgsWkbTypes.GeometryType.PolygonGeometry:
            parts = g.asMultiPolygon() if g.isMultipart() else [g.asPolygon()]
            rings = [r for poly in parts for r in poly]
        else:
            rings = g.asMultiPolyline() if g.isMultipart() else [g.asPolyline()]
        r = rings[n]
        sa = QgsGeometry.fromPolylineXY([r[a], r[a + 1]])
        sb = QgsGeometry.fromPolylineXY([r[b], r[(b + 1) % len(r)]])
        x = sa.intersection(sb)
        if x is not None and not x.isEmpty():
            return x.centroid().asPoint()
        line = sa.shortestLine(sb)
        return line.interpolate(line.length() / 2).asPoint()
    except Exception:
        return None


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


def _norm_label(s):
    """Compare class names across layers: case, dots, spaces and a trailing plural s are ignored."""
    s = " ".join(str(s or "").lower().replace(".", " ").split())
    return s[:-1] if s.endswith("s") else s


def _building_vs_landuse(layers, selected, o, csv_path, add):
    """Building footprints vs land use. bld_cut: a building must lie inside ONE land-use polygon, so the land use
    has to be cut at the building when it straddles a boundary. bld_class: the building Class must equal the Class
    of the land use it sits in (spec: buildings take the class of the land use they fall in)."""
    from . import lists as lists_mod
    bf = next((l for l in layers if _lname(l).lower() == "buildingfootprint"), None)
    lu = next((l for l in layers if _lname(l).lower() == "ulu_poly"), None)
    if bf is None or lu is None:
        return
    gdb = _gdb_of(bf) or _gdb_of(lu)
    csv_lists = lists_mod.load_csv(csv_path or (form_setup.lists_csv_path(gdb) if gdb else None))

    def label_map(layer_name):
        return {c: _norm_label(l) for c, l in (lists_mod.lookup(csv_lists, layer_name, "class") or [])}

    def field(lyr, name):
        return next((f.name() for f in lyr.fields() if f.name().lower() == name), None)

    bcls, bsub, ucls, usub = field(bf, "class"), field(bf, "sub_class"), field(lu, "class"), field(lu, "sub_class")
    blab, ulab = label_map("BuildingFootprint"), label_map("ULU_POLY")
    idx, geoms, attrs = QgsSpatialIndex(), {}, {}
    for ft in lu.getFeatures():
        g = ft.geometry()
        if g is None or g.isNull() or g.isEmpty():
            continue
        f = QgsFeature(ft.id())
        f.setGeometry(g)
        idx.addFeature(f)
        geoms[ft.id()] = g
        attrs[ft.id()] = (ft[ucls] if ucls else None, ft[usub] if usub else None)

    def cls_name(v, m):
        return "" if _blank(v) else m.get(str(v).strip(), _norm_label(v))

    for ft in bf.getFeatures():
        g = ft.geometry()
        if g is None or g.isNull() or g.isEmpty() or not g.isGeosValid():
            continue
        area, where = g.area(), _where(g)
        parts = []
        for oid in idx.intersects(g.boundingBox()):
            if g.intersects(geoms[oid]):
                a = g.intersection(geoms[oid]).area()
                if a > 0:
                    parts.append((a, oid))
        parts.sort(reverse=True)
        inside = sum(a for a, _ in parts)
        bsc = ft[bsub] if bsub else ""
        if "bld_cut" in selected:
            big = [p for p in parts if p[0] > o["cut_tol"]]
            if not parts:
                add(bf, ft.id(), "bld_cut", "", f"Building ({bsc}) is not inside any land-use polygon", where)
            elif len(big) >= 2:
                add(bf, ft.id(), "bld_cut", "",
                    f"Building ({bsc}) straddles {len(big)} land-use polygons ("
                    + ", ".join(f"{a:.0f} sq m in feature {i}" for a, i in big[:4])
                    + ") - cut the land use at the building", where)
            elif area - inside > o["cut_tol"]:
                add(bf, ft.id(), "bld_cut", "",
                    f"{area - inside:.1f} sq m of the building ({bsc}) lies outside the land-use polygon", where)
        if "bld_class" in selected and parts and bcls and ucls:
            bc = cls_name(ft[bcls], blab)
            uid = parts[0][1]
            uc = cls_name(attrs[uid][0], ulab)
            if bc and uc and bc != uc:
                add(bf, ft.id(), "bld_class", bcls,
                    f"Building class {ft[bcls]} ({bc}; {bsc}) but land use feature {uid} is {attrs[uid][0]} ({uc}; "
                    f"{attrs[uid][1]}) - fix the building or the land use", where)


def _landuse_review(layers, o, csv_path, add):
    """Land-use polygons a reviewer will question (the client's 'Move to Residential/Government/Private Vacant'
    comments): Vacant land that contains buildings, is small, or is mostly surrounded by Residential."""
    from . import lists as lists_mod
    lu = next((l for l in layers if _lname(l).lower() == "ulu_poly"), None)
    if lu is None:
        return
    bf = next((l for l in layers if _lname(l).lower() == "buildingfootprint"), None)
    gdb = _gdb_of(lu)
    csv_lists = lists_mod.load_csv(csv_path or (form_setup.lists_csv_path(gdb) if gdb else None))
    lab = {c: _norm_label(l) for c, l in (lists_mod.lookup(csv_lists, "ULU_POLY", "class") or [])}
    cf = next((f.name() for f in lu.fields() if f.name().lower() == "class"), None)
    sf = next((f.name() for f in lu.fields() if f.name().lower() == "sub_class"), None)
    if cf is None:
        return

    def kind(v):
        s = lab.get(str(v).strip(), _norm_label(v)) if not _blank(v) else ""
        return "vacant" if "vacant" in s else "residential" if "residential" in s else s

    polys = {}
    idx = QgsSpatialIndex()
    for ft in lu.getFeatures():
        g = ft.geometry()
        if g is None or g.isNull() or g.isEmpty():
            continue
        f = QgsFeature(ft.id())
        f.setGeometry(g)
        idx.addFeature(f)
        polys[ft.id()] = (kind(ft[cf]), g, ft[sf] if sf else "")
    bidx, bgeoms = QgsSpatialIndex(), {}
    if bf is not None:
        for ft in bf.getFeatures():
            g = ft.geometry()
            if g is None or g.isNull() or g.isEmpty():
                continue
            f = QgsFeature(ft.id())
            f.setGeometry(g)
            bidx.addFeature(f)
            bgeoms[ft.id()] = g
    for fid, (k, g, sub) in polys.items():
        if k != "vacant":
            continue
        why = []
        nb = sum(1 for bid in bidx.intersects(g.boundingBox())
                 if g.intersects(bgeoms[bid]) and g.intersection(bgeoms[bid]).area() > o["cut_tol"])
        if nb:
            why.append(f"contains {nb} building(s)")
        if g.area() < o["vac_small"]:
            why.append(f"small ({g.area():.0f} sq m)")
        edge = g.convertToType(QgsWkbTypes.GeometryType.LineGeometry)
        if edge is not None and not edge.isNull() and edge.length() > 0:
            shared = 0.0
            for nid in idx.intersects(g.buffer(0.5, 4).boundingBox()):
                if nid != fid and polys[nid][0] == "residential":
                    shared += edge.intersection(polys[nid][1].buffer(0.3, 4)).length()
            if shared / edge.length() > 0.5:
                why.append(f"{100 * shared / edge.length():.0f}% of its edge touches Residential")
        if why:
            add(lu, fid, "lu_review", cf,
                f"Vacant land ({sub}) " + ", ".join(why) + " - check: Residential Area/Colony, Government Asset "
                "or genuine Private Vacant?", _where(g))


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
                    errs = g.validateGeometry(Qgis.GeometryValidationEngine.Geos)    # exact error position
                    if errs:
                        e = errs[0]
                        add(lyr, fid, "geometry", "", f"Invalid geometry: {e.what()}",
                            e.where() if e.hasWhere() else where)
                    else:                                                           # QGIS's stricter internal checks
                        errs = g.validateGeometry(Qgis.GeometryValidationEngine.QgisInternal)
                        if errs:
                            e = errs[0]
                            pt = _locate_internal(g, e.what()) or (e.where() if e.hasWhere() else where)
                            add(lyr, fid, "geometry", "", f"Invalid geometry: {e.what()}", pt)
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
    if "lu_review" in selected:
        _landuse_review(layers, o, csv_path, add)
    if selected & {"bld_cut", "bld_class"}:
        _building_vs_landuse(layers, selected, o, csv_path, add)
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
