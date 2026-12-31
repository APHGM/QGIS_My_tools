"""Standard style for GDB capture / QC layers: categorized by Sub_Class (else Class), hollow polygons so the
raster shows through, line styles and marker shapes that differ per class, and Code labels."""
import colorsys
from qgis.PyQt.QtGui import QColor, QFont
from qgis.core import (QgsCategorizedSymbolRenderer, QgsRendererCategory, QgsFillSymbol, QgsLineSymbol,
                       QgsMarkerSymbol, QgsSingleSymbolRenderer, QgsPalLayerSettings, QgsTextFormat,
                       QgsTextBufferSettings, QgsVectorLayerSimpleLabeling, QgsWkbTypes, QgsUnitTypes)

from . import lists, form_setup

MAX_CSV_CATEGORIES = 60
LINE_STYLES = ["solid", "dash", "dot", "dash dot"]
MARKERS = ["circle", "square", "triangle", "diamond", "cross", "star", "pentagon", "cross2"]


def _colour(i, n):
    """Distinct, bright colours (golden-ratio hues) that stay visible on aerial imagery."""
    h = (i * 0.61803398875) % 1.0
    r, g, b = colorsys.hsv_to_rgb(h, 0.95, 1.0 if i % 2 else 0.85)
    return QColor(int(r * 255), int(g * 255), int(b * 255))


def _symbol(geom_type, i, col):
    if geom_type == QgsWkbTypes.GeometryType.PolygonGeometry:       # hollow: no fill, coloured outline
        return QgsFillSymbol.createSimple({"style": "no", "outline_color": col.name(),
                                           "outline_width": "0.6", "outline_style": "solid"})
    if geom_type == QgsWkbTypes.GeometryType.LineGeometry:          # colour + a different dash pattern per class
        return QgsLineSymbol.createSimple({"line_color": col.name(), "line_width": "0.8",
                                           "line_style": LINE_STYLES[i % len(LINE_STYLES)]})
    return QgsMarkerSymbol.createSimple({"name": MARKERS[i % len(MARKERS)], "color": col.name(),
                                         "outline_color": "#000000", "outline_width": "0.3", "size": "3.2"})


def _field(layer, *names):
    low = {f.name().lower(): f.name() for f in layer.fields()}
    return next((low[n] for n in names if n in low), None)


NAME_TOKEN = "@name"          # label part meaning "readable name from the lists CSV"
DEFAULT_PARTS = ["Code", NAME_TOKEN]


def label_prefs():
    """User's label choices (Label settings dialog): (parts, font size, show at scale 1:N or closer)."""
    from qgis.core import QgsSettings
    st = QgsSettings()
    raw = st.value("gdb_capture/label_parts", ",".join(DEFAULT_PARTS))
    parts = [p for p in str(raw).split(",") if p.strip()]
    return (parts, float(st.value("gdb_capture/label_size", 8)), float(st.value("gdb_capture/label_scale", 3000)))


def save_label_prefs(parts, size, scale):
    from qgis.core import QgsSettings
    st = QgsSettings()
    st.setValue("gdb_capture/label_parts", ",".join(parts))
    st.setValue("gdb_capture/label_size", size)
    st.setValue("gdb_capture/label_scale", scale)


def _name_expression(layer, lab, name, gdb_path):
    """map_get(map(code, readable name, ...), code) from the lists CSV, or None if the CSV has no names."""
    if not gdb_path or not lab:
        return None
    try:
        csv_lists = lists.load_csv(form_setup.lists_csv_path(gdb_path))
    except Exception:
        return None
    ent = None
    for f in (lab, "Code", "Sub_Class", "Class"):
        ent = lists.lookup(csv_lists, name, f) if csv_lists else None
        if ent:
            break
    if not ent:
        return None
    q = lambda t: "'" + str(t).replace("'", "''") + "'"
    pairs = ", ".join("%s, %s" % (q(c), q(l)) for c, l in ent if l and l != c)
    if not pairs:
        return None
    return "map_get(map(%s), to_string(%s))" % (pairs, '"%s"' % lab.replace('"', '""'))


def set_labels(layer, name=None, gdb_path=None, parts=None, size=None, scale=None):
    """Label the layer with the chosen parts, one per line: field names and/or '@name' (readable name)."""
    p0, s0, sc0 = label_prefs()
    parts, size, scale = parts or p0, size or s0, scale or sc0
    name = name or layer.name()
    lab = _field(layer, "code", "sub_class", "class")
    exprs = []
    for part in parts:
        if part == NAME_TOKEN:
            e = _name_expression(layer, lab, name, gdb_path)
        else:
            f = _field(layer, part.lower())
            e = 'to_string("%s")' % f.replace('"', '""') if f else None
        if e:
            exprs.append(e)
    if not exprs:
        layer.setLabelsEnabled(False)
        layer.triggerRepaint()
        return False
    s = QgsPalLayerSettings()
    s.fieldName = "array_to_string(array_filter(array(%s), @element IS NOT NULL AND @element <> ''), char(10))" \
        % ", ".join(exprs)
    s.isExpression = True
    tf = QgsTextFormat()
    tf.setFont(QFont("Arial", 8))
    tf.setSize(size)
    tf.setColor(QColor("#ffffff"))
    buf = QgsTextBufferSettings()
    buf.setEnabled(True)
    buf.setSize(1.0)
    buf.setColor(QColor("#000000"))
    tf.setBuffer(buf)
    s.setFormat(tf)
    s.scaleVisibility = True
    s.minimumScale = scale          # labels appear when zoomed in to 1:scale or closer
    s.maximumScale = 1
    if layer.geometryType() == QgsWkbTypes.GeometryType.LineGeometry:
        s.placement = QgsPalLayerSettings.Placement.Line
    layer.setLabeling(QgsVectorLayerSimpleLabeling(s))
    layer.setLabelsEnabled(True)
    layer.triggerRepaint()
    return True


def apply_style(layer, gdb_path=None, real_name=None):
    """Categorized renderer + labels on `layer`. Returns a short description of what was applied."""
    gt = layer.geometryType()
    field = _field(layer, "sub_class", "class", "code")
    name = real_name or layer.name()
    labels = {}
    if field and gdb_path:
        csv_lists = lists.load_csv(form_setup.lists_csv_path(gdb_path))
        ent = lists.lookup(csv_lists, name, field) if csv_lists else None
        if ent and len(ent) <= MAX_CSV_CATEGORIES:
            labels = {code: lab for code, lab in ent}
        elif ent:
            labels = {code: lab for code, lab in ent}          # names for legend only; values come from the data
            ent = None
        used = [v for v in layer.uniqueValues(layer.fields().indexOf(field)) if v not in (None, "")]
        values = list(dict.fromkeys(
            ([c for c, _ in ent] if ent else []) + sorted(str(v) for v in used)))
    elif field:
        values = sorted(str(v) for v in layer.uniqueValues(layer.fields().indexOf(field)) if v not in (None, ""))
    else:
        values = []

    if values:
        cats = []
        for i, v in enumerate(values):
            cats.append(QgsRendererCategory(v, _symbol(gt, i, _colour(i, len(values))),
                                            f"{v}  {labels[v]}" if v in labels else v))
        cats.append(QgsRendererCategory("", _symbol(gt, len(values), QColor("#ff00ff")), "other / not set"))
        layer.setRenderer(QgsCategorizedSymbolRenderer(field, cats))
        desc = f"categorized by {field} ({len(values)} classes)"
    else:
        layer.setRenderer(QgsSingleSymbolRenderer(_symbol(gt, 0, QColor("#00e5ff"))))
        desc = "single symbol (no classes yet)"

    set_labels(layer, name, gdb_path)
    layer.setOpacity(1.0)
    layer.triggerRepaint()
    return desc


def style_qc_layer(layer):
    """QC_Errors points: one bright marker shape/colour per check type, labelled with the check."""
    checks = sorted(set(f["check"] for f in layer.getFeatures()))
    cats = []
    for i, c in enumerate(checks):
        sym = QgsMarkerSymbol.createSimple({"name": MARKERS[i % len(MARKERS)], "color": _colour(i, len(checks)).name(),
                                            "outline_color": "#ffffff", "outline_width": "0.5", "size": "5"})
        cats.append(QgsRendererCategory(c, sym, c))
    layer.setRenderer(QgsCategorizedSymbolRenderer("check", cats))
    s = QgsPalLayerSettings()
    s.fieldName = "detail"
    tf = QgsTextFormat()
    tf.setSize(8)
    tf.setColor(QColor("#ffff00"))
    buf = QgsTextBufferSettings()
    buf.setEnabled(True)
    buf.setSize(1.0)
    buf.setColor(QColor("#000000"))
    tf.setBuffer(buf)
    s.setFormat(tf)
    s.scaleVisibility = True
    s.minimumScale = 1500
    s.maximumScale = 1
    layer.setLabeling(QgsVectorLayerSimpleLabeling(s))
    layer.setLabelsEnabled(True)
    layer.triggerRepaint()
