"""Click-to-edit map tool: click any feature of any GDB layer -> that layer becomes editable, the feature is
selected, the Vertex tool is activated, and edits are saved straight back to the GDB (debounced autosave)."""
from qgis.PyQt.QtCore import QTimer
from qgis.core import (QgsProject, QgsVectorLayer, QgsFeatureRequest, QgsGeometry, QgsWkbTypes, QgsPointXY,
                       QgsRectangle, Qgis, QgsSnappingConfig, QgsTolerance)
from qgis.gui import QgsMapTool

from . import qc

PICK_PX = 12
SAVE_DELAY_MS = 1500


def enable_snapping():
    proj = QgsProject.instance()
    cfg = proj.snappingConfig()
    cfg.setEnabled(True)
    try:
        cfg.setMode(QgsSnappingConfig.SnappingMode.AllLayers)
        cfg.setTypeFlag(QgsSnappingConfig.SnappingTypes(QgsSnappingConfig.SnappingType.Vertex |
                                                        QgsSnappingConfig.SnappingType.Segment))
        cfg.setUnits(QgsTolerance.UnitType.Pixels)
    except Exception:
        try:
            cfg.setMode(Qgis.SnappingMode.AllLayers)
            cfg.setTypeFlag(Qgis.SnappingType.Vertex | Qgis.SnappingType.Segment)
            cfg.setUnits(Qgis.MapToolUnit.Pixels)
        except Exception:
            pass
    cfg.setTolerance(12)
    proj.setSnappingConfig(cfg)
    proj.setTopologicalEditing(True)


class EditFeatureTool(QgsMapTool):
    def __init__(self, iface):
        super().__init__(iface.mapCanvas())
        self.iface = iface
        self.timers = {}                      # layer id -> debounce timer
        from qgis.PyQt.QtCore import Qt
        self.setCursor(Qt.CursorShape.CrossCursor)

    # ---- picking ------------------------------------------------------------------------------
    def _candidates(self):
        root = QgsProject.instance().layerTreeRoot()
        for l in QgsProject.instance().mapLayers().values():
            if isinstance(l, QgsVectorLayer) and l.providerType() == "ogr" and qc._gdb_of(l) \
                    and l.geometryType() != QgsWkbTypes.GeometryType.NullGeometry:
                n = root.findLayer(l.id())
                if n is not None and n.isVisible():
                    yield l

    def pick(self, pt):
        tol = self.canvas().mapUnitsPerPixel() * PICK_PX
        best = None                                           # (distance, geometry rank, layer, feature)
        for l in self._candidates():
            p = self.toLayerCoordinates(l, pt)
            rect = QgsRectangle(p.x() - tol, p.y() - tol, p.x() + tol, p.y() + tol)
            for f in l.getFeatures(QgsFeatureRequest().setFilterRect(rect)):
                g = f.geometry()
                if g.isNull():
                    continue
                if g.type() == QgsWkbTypes.GeometryType.PolygonGeometry:
                    b = g.constGet().boundary()
                    d = QgsGeometry(b).distance(QgsGeometry.fromPointXY(p)) if b else g.distance(QgsGeometry.fromPointXY(p))
                    rank = 2
                else:
                    d = g.distance(QgsGeometry.fromPointXY(p))
                    rank = 0 if g.type() == QgsWkbTypes.GeometryType.PointGeometry else 1
                if d <= tol and (best is None or (d, rank) < (best[0], best[1])):
                    best = (d, rank, l, f)
        return best

    def canvasReleaseEvent(self, e):
        pt = self.toMapCoordinates(e.pos())
        hit = self.pick(pt)
        bar = self.iface.messageBar()
        if hit is None:
            bar.pushInfo("Edit feature", "No visible GDB feature under the click - click on its edge/line/point.")
            return
        _, _, lyr, feat = hit
        for l in QgsProject.instance().mapLayers().values():          # only the picked feature stays selected
            if isinstance(l, QgsVectorLayer) and l.selectedFeatureCount():
                l.removeSelection()
        if not lyr.isEditable() and not lyr.startEditing():
            bar.pushWarning("Edit feature", f"Could not start editing '{lyr.name()}'. "
                                            "Is the GDB open in ArcGIS or read-only?")
            return
        self._autosave_on(lyr)
        enable_snapping()
        lyr.select(feat.id())
        self.iface.setActiveLayer(lyr)
        self.iface.actionVertexTool().trigger()
        bar.pushMessage("Edit feature", f"{qc._lname(lyr)} #{feat.id()} - drag its vertices; changes save to the GDB "
                                        "automatically. Press 'Edit feature (click)' (Ctrl+Alt+E) to pick another.",
                        level=Qgis.MessageLevel.Info, duration=6)

    # ---- autosave to GDB ----------------------------------------------------------------------
    def _autosave_on(self, lyr):
        if lyr.id() in self.timers:
            return
        t = QTimer()
        t.setSingleShot(True)
        t.setInterval(SAVE_DELAY_MS)
        t.timeout.connect(lambda l=lyr: self._save(l))
        self.timers[lyr.id()] = t
        for sig in (lyr.geometryChanged, lyr.attributeValueChanged):
            sig.connect(lambda *_a, tm=t: tm.start())

    def _save(self, lyr):
        try:
            if lyr.isEditable() and lyr.isModified():
                if lyr.commitChanges(False):
                    self.iface.statusBarIface().showMessage(f"Saved {lyr.name()} to GDB", 3000)
                else:
                    self.iface.messageBar().pushCritical(
                        "Edit feature - save problem", f"{lyr.name()}: {'; '.join(lyr.commitErrors()[:2])}")
        except RuntimeError:
            pass                                                       # layer removed meanwhile


class EditAttributesTool(EditFeatureTool):
    """Click inside a polygon (or on a line / point) of any GDB layer -> its capture form (dropdowns, mandatory
    fields) opens for editing; OK saves to the GDB automatically."""

    def pick(self, pt):
        tol = self.canvas().mapUnitsPerPixel() * PICK_PX
        best = None                                   # (rank, size, layer, feature): points/lines first, then smallest polygon
        for l in self._candidates():
            p = self.toLayerCoordinates(l, pt)
            pg = QgsGeometry.fromPointXY(p)
            rect = QgsRectangle(p.x() - tol, p.y() - tol, p.x() + tol, p.y() + tol)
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
                    if d > tol:
                        continue
                    key = (0 if g.type() == QgsWkbTypes.GeometryType.PointGeometry else 1, d)
                if best is None or key < best[:2]:
                    best = key + (l, f)
        return None if best is None else (best[1], best[0], best[2], best[3])

    def canvasReleaseEvent(self, e):
        hit = self.pick(self.toMapCoordinates(e.pos()))
        bar = self.iface.messageBar()
        if hit is None:
            bar.pushInfo("Edit attributes", "No visible GDB feature under the click.")
            return
        _, _, lyr, feat = hit
        if not lyr.isEditable() and not lyr.startEditing():
            bar.pushWarning("Edit attributes", f"Could not start editing '{lyr.name()}'. "
                                               "Is the GDB open in ArcGIS or read-only?")
            return
        from . import form_setup
        try:
            form_setup.ensure_form(lyr)
        except Exception:
            pass
        self._autosave_on(lyr)
        for l in QgsProject.instance().mapLayers().values():
            if isinstance(l, QgsVectorLayer) and l.selectedFeatureCount():
                l.removeSelection()
        lyr.select(feat.id())
        self.iface.setActiveLayer(lyr)
        self.iface.openFeatureForm(lyr, lyr.getFeature(feat.id()), True)
        lyr.removeSelection()
