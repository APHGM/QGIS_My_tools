"""Builds a capture form for a GDB layer from the GDB itself: domains -> dropdowns/ranges,
NOT NULL -> mandatory, geometry-derived defaults, survey date, last-value reuse, photo picker."""
import json
import os
from . import lists
from collections import Counter
from osgeo import gdal, ogr
from qgis.core import (QgsEditorWidgetSetup, QgsDefaultValue, QgsFieldConstraints,
                       QgsEditFormConfig, QgsAttributeEditorContainer, QgsAttributeEditorField)

gdal.UseExceptions()
SYSTEM_PREFIX = ("shape_",)
REUSE = {"ward_no", "colony", "locality", "locality_name", "colony_name", "meta_id", "maintain", "cons_type"}


def sidecar_path(gdb):
    return gdb.rstrip("/\\") + ".capture.json"


def learn_defaults(src_gdb, layer_names, sample=5000):
    """Most common Code (and other single-valued constant) per layer, from a template that has data."""
    ds = ogr.Open(src_gdb)
    out = {}
    for n in layer_names:
        lyr = ds.GetLayerByName(n)
        d = lyr.GetLayerDefn()
        cnt = {}
        for i, f in enumerate(lyr):
            if i >= sample:
                break
            for k in ("Code", "Class"):
                if d.GetFieldIndex(k) >= 0 and f.GetField(k) not in (None, ""):
                    cnt.setdefault(k, Counter())[f.GetField(k)] += 1
        out[n] = {k: c.most_common(1)[0][0] for k, c in cnt.items()}
    return out


def save_hints(dest_gdb, hints):
    with open(sidecar_path(dest_gdb), "w", encoding="utf8") as fh:
        json.dump(hints, fh, indent=1)


def _hints_for(path, name):
    sp = sidecar_path(path)
    if os.path.exists(sp):
        try:
            with open(sp, encoding="utf8") as fh:
                return json.load(fh).get(name, {})
        except Exception:
            return {}
    return learn_defaults(path, [name]).get(name, {})


def lists_csv_path(gdb_path):
    """Chosen CSV (QGIS settings) -> '<gdb>.lists.csv' beside the GDB -> bundled attribute_lists.csv."""
    from qgis.core import QgsSettings
    chosen = QgsSettings().value("gdb_capture/lists_csv", "")
    for p in (chosen, gdb_path.rstrip("/\\") + ".lists.csv",
              os.path.join(os.path.dirname(__file__), "attribute_lists.csv")):
        if p and os.path.exists(p):
            return p
    return ""


LISTS_LAYER_NAME = "gdb_capture_lists"


def ensure_lists_layer(csv_path):
    """The lists CSV as a hidden (private) table in the project, used by the cascading dropdowns."""
    from qgis.core import QgsVectorLayer, QgsMapLayer
    proj = QgsProject.instance()
    uri = ("file:///%s?type=csv&delimiter=,&detectTypes=no&geomType=none&subsetIndex=no&watchFile=no"
           % csv_path.replace("\\", "/"))
    for l in proj.mapLayersByName(LISTS_LAYER_NAME):
        if l.source() == uri and l.isValid():
            return l
        proj.removeMapLayer(l.id())
    lyr = QgsVectorLayer(uri, LISTS_LAYER_NAME, "delimitedtext")
    if not lyr.isValid():
        return None
    lyr.setFlags(lyr.flags() | QgsMapLayer.LayerFlag.Private)
    proj.addMapLayer(lyr, False)
    return lyr


LISTS_SIG = "gdb_capture/lists_sig"


def _lists_sig(gdb_path):
    """Which lists CSV (path + modified time) a layer form was built from."""
    p = lists_csv_path(gdb_path)
    return "%s|%s" % (p, os.path.getmtime(p) if p else 0)


def configure_layer(layer, gdb_path, name):
    ds = gdal.OpenEx(gdb_path, gdal.OF_VECTOR)
    ogr_lyr = ds.GetLayerByName(name)
    defn = ogr_lyr.GetLayerDefn()
    hints = _hints_for(gdb_path, name)
    csv_path = lists_csv_path(gdb_path)
    csv_lists = lists.load_csv(csv_path)
    parents = lists.load_parents(csv_path)
    lists_layer = ensure_lists_layer(csv_path) if parents else None
    is_line = layer.geometryType() == 1
    is_poly = layer.geometryType() == 2
    cfg = layer.editFormConfig()
    visible = []

    for idx, fld in enumerate(layer.fields()):
        fname, low = fld.name(), fld.name().lower()
        if low == "objectid" or low.startswith(SYSTEM_PREFIX):
            layer.setEditorWidgetSetup(idx, QgsEditorWidgetSetup("Hidden", {}))
            continue
        visible.append(idx)
        i = defn.GetFieldIndex(fname)
        fd = defn.GetFieldDefn(i) if i >= 0 else None
        dom = ds.GetFieldDomain(fd.GetDomainName()) if fd is not None and fd.GetDomainName() else None

        # dropdown / range from GDB domain
        if dom is not None and dom.GetDomainType() == ogr.OFDT_CODED:
            vals = [{(desc if desc else code): code} for code, desc in dom.GetEnumeration().items()]
            layer.setEditorWidgetSetup(idx, QgsEditorWidgetSetup("ValueMap", {"map": vals}))
        elif dom is not None and dom.GetDomainType() == ogr.OFDT_RANGE:
            lo, hi = dom.GetMinAsDouble()[0], dom.GetMaxAsDouble()[0]
            layer.setEditorWidgetSetup(idx, QgsEditorWidgetSetup(
                "Range", {"Min": lo, "Max": hi, "Step": 1, "Style": "SpinBox", "AllowNull": True}))
        elif low == "photo":
            layer.setEditorWidgetSetup(idx, QgsEditorWidgetSetup("ExternalResource", {
                "DocumentViewer": 1, "FileWidget": True, "FileWidgetButton": True, "RelativeStorage": 0}))
        elif fld.typeName().lower().startswith("date"):
            layer.setEditorWidgetSetup(idx, QgsEditorWidgetSetup("DateTime", {
                "display_format": "yyyy-MM-dd", "field_format": "yyyy-MM-dd HH:mm:ss",
                "calendar_popup": True, "allow_null": True}))
        elif "add_info" in low or "descr" in low:
            layer.setEditorWidgetSetup(idx, QgsEditorWidgetSetup("TextEdit", {"IsMultiline": True}))

        # CSV lists (edited in Excel) override GDB domains and fill the gaps
        ent = lists.lookup(csv_lists, name, fname) if csv_lists else None
        if ent:
            pf = parents.get((name.lower(), low))
            pfield = next((f.name() for f in layer.fields() if pf and f.name().lower() == pf.lower()), None)
            if pfield and lists_layer is not None:   # cascade: only entries of the chosen parent Class
                flt = ("lower(\"layer\") = '%s' AND lower(\"field\") = '%s' AND \"parent_code\" = "
                       "to_string(current_value('%s'))" % (name.lower().replace("'", "''"), low, pfield))
                layer.setEditorWidgetSetup(idx, QgsEditorWidgetSetup("ValueRelation", {
                    "Layer": lists_layer.id(), "LayerName": lists_layer.name(), "LayerSource": lists_layer.source(),
                    "LayerProviderName": "delimitedtext", "Key": "code", "Value": "label",
                    "FilterExpression": flt, "AllowNull": True, "OrderByValue": False,
                    "AllowMulti": False, "UseCompleter": False, "NofColumns": 1}))
            else:
                layer.setEditorWidgetSetup(idx, QgsEditorWidgetSetup(
                    "ValueMap", {"map": [{lab: code} for code, lab in ent]}))
            if len(ent) == 1:   # only one valid value: pre-fill it
                layer.setDefaultValueDefinition(idx, QgsDefaultValue("'%s'" % ent[0][0].replace("'", "''"), False))
            if low == "code" and any(k == (name.lower(), "sub_class") for k in csv_lists):
                sc = next(f.name() for f in layer.fields() if f.name().lower() == "sub_class")
                layer.setDefaultValueDefinition(idx, QgsDefaultValue('"%s"' % sc, True))
                # soft safeguard (Code stays editable): warn when Code and Sub_Class disagree
                layer.setConstraintExpression(
                    idx, '"%s" IS NOT NULL AND "%s" = "%s"' % (fname, fname, sc),
                    "Code must equal Sub_Class - pick Sub_Class first; Code follows it")
                layer.setFieldConstraint(idx, QgsFieldConstraints.Constraint.ConstraintExpression,
                                         QgsFieldConstraints.ConstraintStrength.ConstraintStrengthSoft)

        # defaults
        if low in ("svy_date", "survey_date"):
            layer.setDefaultValueDefinition(idx, QgsDefaultValue("now()", False))
        elif low == "area" and is_poly:
            layer.setDefaultValueDefinition(idx, QgsDefaultValue("round($area,2)", True))
        elif low == "length_kms" and is_line:
            layer.setDefaultValueDefinition(idx, QgsDefaultValue("round($length/1000,4)", True))
        elif low == "length" and is_line:
            layer.setDefaultValueDefinition(idx, QgsDefaultValue("round($length,2)", True))
        elif fname in hints and not layer.defaultValueDefinition(idx).isValid():
            v = hints[fname]
            expr = "'%s'" % str(v).replace("'", "''") if isinstance(v, str) else str(v)
            layer.setDefaultValueDefinition(idx, QgsDefaultValue(expr, False))

        # mandatory fields
        if fd is not None and not fd.IsNullable():
            layer.setFieldConstraint(idx, QgsFieldConstraints.Constraint.ConstraintNotNull,
                                     QgsFieldConstraints.ConstraintStrength.ConstraintStrengthHard)
        if low in REUSE:
            cfg.setReuseLastValue(idx, True)

    # clean layout: mandatory fields first, then the rest, then geometry-derived/photo
    # set the layout FIRST: it detaches cfg from the layer's shared copy; grabbing the root container
    # before that would fill the layer's old copy and leave cfg (and the form) empty
    cfg.setLayout(QgsEditFormConfig.EditorLayout.TabLayout)
    root = cfg.invisibleRootContainer()
    root.clear()
    req = QgsAttributeEditorContainer("Required", root)
    opt = QgsAttributeEditorContainer("Details", root)
    names = [layer.fields()[i].name().lower() for i in visible]
    if "code" in names and "sub_class" in names:      # Class, Sub_Class, then Code
        ci = visible.pop(names.index("code"))
        visible.insert([layer.fields()[i].name().lower() for i in visible].index("sub_class") + 1, ci)
    for idx in visible:
        f = layer.fields()[idx]
        target = req if layer.fieldConstraints(idx) & QgsFieldConstraints.Constraint.ConstraintNotNull else opt
        target.addChildElement(QgsAttributeEditorField(f.name(), idx, target))
    for c in (req, opt):
        if c.children():
            root.addChildElement(c)
    cfg.setSuppress(QgsEditFormConfig.FeatureFormSuppress.SuppressOff)   # always pop the form up
    layer.setEditFormConfig(cfg)
    layer.setCustomProperty(LISTS_SIG, _lists_sig(gdb_path))
    apply_ward_lookup(layer)
    layer.setDisplayExpression(next((f.name() for f in layer.fields() if f.name().lower() in
                                     ("rd_name", "name", "code")), layer.fields()[0].name()))
    return layer


def ensure_form(layer):
    """Make sure a GDB layer has the capture form and its pop-up on before digitising.
    Forms live in the QGIS project, not in the GDB, so a layer opened on another PC / in another
    project (e.g. dragged in from the Browser) has none. Returns True if it had to be set up."""
    from qgis.core import QgsVectorLayer
    if not isinstance(layer, QgsVectorLayer) or layer.providerType() != "ogr":
        return False
    gdb = layer.source().split("|")[0]
    if not gdb.lower().endswith(".gdb"):
        return False
    cfg = layer.editFormConfig()
    ours = cfg.layout() == QgsEditFormConfig.EditorLayout.TabLayout and \
        any(c.name() in ("Required", "Details") for c in cfg.invisibleRootContainer().children())
    suppressed = cfg.suppress() == QgsEditFormConfig.FeatureFormSuppress.SuppressOn
    stale = layer.customProperty(LISTS_SIG, "") != _lists_sig(gdb)   # lists CSV changed since the form was built
    if ours and not suppressed and not stale:
        return False
    if not ours or stale:
        from . import qc
        configure_layer(layer, gdb, qc._lname(layer))
    else:
        cfg.setSuppress(QgsEditFormConfig.FeatureFormSuppress.SuppressOff)
        layer.setEditFormConfig(cfg)
    return True


# ---- ward lookup -------------------------------------------------------------------------
from qgis.core import QgsProject

_SCOPE, _KL, _KF = "gdbcapture", "ward_layer_id", "ward_field"


def ward_setting():
    p = QgsProject.instance()
    return p.readEntry(_SCOPE, _KL, "")[0], p.readEntry(_SCOPE, _KF, "")[0]


def save_ward_setting(layer_id, field):
    p = QgsProject.instance()
    p.writeEntry(_SCOPE, _KL, layer_id or "")
    p.writeEntry(_SCOPE, _KF, field or "")


def apply_ward_lookup(layer):
    """Default every '*ward*' field of `layer` from the chosen ward polygon layer at capture time."""
    lid, fld = ward_setting()
    ward = QgsProject.instance().mapLayer(lid) if lid else None
    if ward is None or fld not in ward.fields().names() or layer.id() == lid:
        return 0
    expr = ("aggregate(layer:='%s', aggregate:='min', expression:=\"%s\", "
            "filter:=intersects($geometry, point_on_surface(geometry(@parent))))" % (lid, fld))
    n = 0
    for idx, f in enumerate(layer.fields()):
        if "ward" in f.name().lower() and f.typeName().lower().startswith(("str", "text", "varchar")):
            layer.setDefaultValueDefinition(idx, QgsDefaultValue(expr, False))
            n += 1
    return n


def apply_ward_lookup_all():
    from qgis.core import QgsVectorLayer
    return sum(apply_ward_lookup(l) for l in QgsProject.instance().mapLayers().values()
               if isinstance(l, QgsVectorLayer))
