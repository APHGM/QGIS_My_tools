"""Alt + left click on the map makes the layer of the feature under the cursor the ACTIVE layer and selects it in
the Layers panel (like Alt+click in MicroStation). Works whatever map tool is active; the click is swallowed so the
tool does not act on it."""
from qgis.PyQt.QtCore import QObject, QEvent, Qt
from qgis.core import (QgsProject, QgsVectorLayer, QgsFeatureRequest, QgsGeometry, QgsRectangle, QgsWkbTypes,
                       QgsSettings, QgsLayerTree)

PICK_PX = 10
KEY = "gdb_capture/alt_pick"


def enabled():
    return str(QgsSettings().value(KEY, True)).lower() not in ("false", "0")


def set_enabled(on):
    QgsSettings().setValue(KEY, bool(on))


def pick(canvas, map_pt):
    """-> (layer, feature) of the best visible vector feature at the point: points and lines within 10 px first
    (nearest), otherwise the smallest polygon that contains the point."""
    root = QgsProject.instance().layerTreeRoot()
    tol = canvas.mapUnitsPerPixel() * PICK_PX
    best = None
    for l in QgsProject.instance().mapLayers().values():
        if not isinstance(l, QgsVectorLayer) or l.geometryType() == QgsWkbTypes.GeometryType.NullGeometry:
            continue
        node = root.findLayer(l.id())
        if node is None or not node.isVisible():
            continue
        p = canvas.mapSettings().mapToLayerCoordinates(l, map_pt)
        pg = QgsGeometry.fromPointXY(p)
        t = tol  # tolerance in map units ~ layer units for projected CRS
        rect = QgsRectangle(p.x() - t, p.y() - t, p.x() + t, p.y() + t)
        for f in l.getFeatures(QgsFeatureRequest().setFilterRect(rect)):
            g = f.geometry()
            if g.isNull():
                continue
            if g.type() == QgsWkbTypes.GeometryType.PolygonGeometry:
                if not g.contains(pg):
                    continue
                key = (2, g.area())
            else:
                d = g.distance(pg)
                if d > t:
                    continue
                key = (0 if g.type() == QgsWkbTypes.GeometryType.PointGeometry else 1, d)
            if best is None or key < best[0]:
                best = (key, l, f)
    return None if best is None else (best[1], best[2])


class AltPick(QObject):
    def __init__(self, iface):
        super().__init__()
        self.iface = iface
        self.canvas = iface.mapCanvas()
        self.canvas.viewport().installEventFilter(self)

    def remove(self):
        try:
            self.canvas.viewport().removeEventFilter(self)
        except RuntimeError:
            pass

    def eventFilter(self, obj, ev):
        t = ev.type()
        if t not in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonRelease):
            return False
        if ev.button() != Qt.MouseButton.LeftButton or not (ev.modifiers() & Qt.KeyboardModifier.AltModifier) \
                or not enabled():
            return False
        if t == QEvent.Type.MouseButtonRelease:
            pos = ev.position().toPoint()
            self.activate_at(self.canvas.getCoordinateTransform().toMapCoordinates(pos.x(), pos.y()))
        return True                                              # swallow press + release

    def activate_at(self, map_pt):
        hit = pick(self.canvas, map_pt)
        bar = self.iface.messageBar()
        if hit is None:
            self.iface.statusBarIface().showMessage("Alt+click: no visible feature under the cursor", 3000)
            return
        lyr, feat = hit
        self.iface.setActiveLayer(lyr)
        view = self.iface.layerTreeView()
        if view is not None:
            node = QgsProject.instance().layerTreeRoot().findLayer(lyr.id())
            p = node.parent() if node else None
            while p is not None:                                   # open the groups so the layer is visible
                p.setExpanded(True)
                p = p.parent()
            view.setCurrentLayer(lyr)
        try:
            self.canvas.flashGeometries([self._to_canvas(lyr, feat.geometry())], self.canvas.mapSettings().destinationCrs())
        except Exception:
            pass
        self.iface.statusBarIface().showMessage(f"Active layer: {lyr.name()}  (feature {feat.id()})", 5000)

    def _to_canvas(self, lyr, geom):
        from qgis.core import QgsCoordinateTransform
        g = QgsGeometry(geom)
        g.transform(QgsCoordinateTransform(lyr.crs(), self.canvas.mapSettings().destinationCrs(), QgsProject.instance()))
        return g
