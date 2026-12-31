"""Click-to-edit map tool: click any feature of any GDB layer -> that layer becomes editable, the feature is
selected, the Vertex tool is activated, and edits are saved straight back to the GDB (debounced autosave)."""
from qgis.PyQt.QtCore import QTimer
from qgis.core import (QgsProject, QgsVectorLayer, QgsFeatureRequest, QgsGeometry, QgsWkbTypes, QgsPointXY,
                       QgsRectangle, Qgis, QgsSnappingConfig, QgsTolerance)
from qgis.gui import QgsMapTool

from . import qc, mfix, recycle

PICK_PX = 12
SAVE_DELAY_MS = 1500


def topo_on():
    """User's choice: do shared vertices move together (True) or does only the picked polygon change (False)."""
    from qgis.core import QgsSettings
    v = QgsSettings().value("gdb_capture/topological", True)
    return str(v).lower() not in ("false", "0")


def set_topo(on):
    from qgis.core import QgsSettings
    QgsSettings().setValue("gdb_capture/topological", bool(on))
    QgsProject.instance().setTopologicalEditing(bool(on))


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
    proj.setTopologicalEditing(topo_on())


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

    @staticmethod
    def _edge(g):
        """Outline of a geometry: ring boundary for polygons, the line itself otherwise (None for points)."""
        t = g.type()
        if t == QgsWkbTypes.GeometryType.PolygonGeometry:
            b = g.constGet().boundary()
            return QgsGeometry(b) if b else None
        if t == QgsWkbTypes.GeometryType.LineGeometry:
            return g
        return None

    @staticmethod
    def _shares_vertex(a, b, tol):
        """True if a vertex of one outline lies on the other (a real shared boundary, not just a crossing)."""
        for src, dst in ((a, b), (b, a)):
            for v in src.vertices():
                if dst.distance(QgsGeometry.fromPointXY(QgsPointXY(v.x(), v.y()))) <= tol:
                    return True
        return False

    def touching_layers(self, lyr, geom):
        """Other visible GDB layers whose polygon/line shares a boundary with `geom` (edge to edge, not merely
        lying inside it). QGIS topological editing only moves neighbours that are in edit mode, so these layers
        must be editable too."""
        tol = 5e-7 if lyr.crs().isGeographic() else 0.05
        mine = self._edge(geom)
        if mine is None:
            return []
        out = []
        box = geom.boundingBox().buffered(tol)
        for l in self._candidates():
            if l.id() == lyr.id() or l.geometryType() == QgsWkbTypes.GeometryType.PointGeometry:
                continue
            for f in l.getFeatures(QgsFeatureRequest().setFilterRect(box)):
                g = f.geometry()
                e = None if g.isNull() else self._edge(g)
                if e is not None and e.distance(mine) <= tol and self._shares_vertex(e, mine, tol):
                    out.append(l)
                    break
        return out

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
        also = []
        for nb in (self.touching_layers(lyr, feat.geometry()) if topo_on() else []):   # neighbours move with it
            if nb.isEditable() or nb.startEditing():
                self._autosave_on(nb)
                also.append(qc._lname(nb))
        enable_snapping()
        lyr.select(feat.id())
        self.iface.setActiveLayer(lyr)
        if topo_on():
            self.iface.actionVertexTool().trigger()
        else:                                                       # only this layer's geometry can be touched
            try:
                self.iface.actionVertexToolActiveLayer().trigger()
            except Exception:
                self.iface.actionVertexTool().trigger()
        msg = f"{qc._lname(lyr)} #{feat.id()} - drag its vertices; changes save to the GDB automatically"
        if not topo_on():
            msg += " - THIS POLYGON ONLY (shared vertices do not move)"
        elif also:
            msg += f"; touching layers also editable: {', '.join(also)} (shared vertices move together)"
        bar.pushMessage("Edit feature", msg + ". Press 'Edit feature (click)' (Ctrl+Alt+E) to pick another.",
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
        lyr.beforeCommitChanges.connect(lambda *_a, l=lyr: mfix.fix_nan_m(l))   # also covers the pencil's Save
        for sig in (lyr.geometryChanged, lyr.attributeValueChanged):
            sig.connect(lambda *_a, tm=t: tm.start())

    def _save(self, lyr):
        from . import instant_save
        if instant_save.RUNNING and instant_save.enabled():      # the global instant-save pass does it in one go
            return
        try:
            if lyr.isEditable() and lyr.isModified():
                mfix.fix_nan_m(lyr)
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


class DeleteFeatureTool(EditAttributesTool):
    """Click a feature (same picking as Edit attributes) -> highlighted -> confirm -> deleted and saved to the GDB."""

    def canvasReleaseEvent(self, e):
        from qgis.PyQt.QtWidgets import QMessageBox
        hit = self.pick(self.toMapCoordinates(e.pos()))
        bar = self.iface.messageBar()
        if hit is None:
            bar.pushInfo("Delete feature", "No visible GDB feature under the click.")
            return
        _, _, lyr, feat = hit
        for l in QgsProject.instance().mapLayers().values():
            if isinstance(l, QgsVectorLayer) and l.selectedFeatureCount():
                l.removeSelection()
        lyr.select(feat.id())                                     # yellow highlight while asking
        f = lyr.getFeature(feat.id())
        facts = []
        for fld in ("Class", "Sub_class", "Code", "Name", "Descr"):
            i = lyr.fields().lookupField(fld)
            if i >= 0 and f.attribute(i) not in (None, ""):
                facts.append(f"{lyr.fields().at(i).name()}: {f.attribute(i)}")
        box = QMessageBox(self.iface.mainWindow())
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle("Delete feature")
        box.setText(f"Delete this feature from {qc._lname(lyr)}?")
        box.setInformativeText(f"Feature id {feat.id()}\n" + "\n".join(facts) +
                               "\n\nIt is removed from the GDB straight away and cannot be undone.")
        box.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel)
        box.setDefaultButton(QMessageBox.StandardButton.Cancel)
        ok = box.exec() == QMessageBox.StandardButton.Yes
        if ok:
            if not lyr.isEditable() and not lyr.startEditing():
                bar.pushWarning("Delete feature", f"Could not start editing '{lyr.name()}'. "
                                                  "Is the GDB open in ArcGIS or read-only?")
                lyr.removeSelection()
                return
            saved = recycle.save_deleted(lyr, [lyr.getFeature(feat.id())], "Delete feature (click)")
            if saved is None:
                bar.pushCritical("Delete feature", "Could not write the backup of the deleted feature - nothing was deleted.")
                lyr.removeSelection()
                return
            lyr.deleteFeature(feat.id())
            if lyr.commitChanges(False):
                bar.pushSuccess("Delete feature", f"Deleted {qc._lname(lyr)} #{feat.id()} and saved to the GDB. "
                                                  f"Backup copy: {saved}")
            else:
                bar.pushCritical("Delete feature", "; ".join(lyr.commitErrors()[:2]))
                lyr.rollBack()
                lyr.startEditing()
        lyr.removeSelection()
        lyr.triggerRepaint()


class SetLocationTool(QgsMapTool):
    """One click: sets the location of a point feature that has no geometry (M/Z filled with 0) and saves it."""

    def __init__(self, iface, layer, fid, done):
        super().__init__(iface.mapCanvas())
        from qgis.PyQt.QtCore import Qt
        self.iface, self.layer, self.fid, self.done = iface, layer, fid, done
        self.setCursor(Qt.CursorShape.CrossCursor)

    def canvasReleaseEvent(self, e):
        from qgis.core import QgsPoint
        p = self.toLayerCoordinates(self.layer, self.toMapCoordinates(e.pos()))
        wt = self.layer.wkbType()
        geom = QgsGeometry(QgsPoint(p.x(), p.y(), 0.0 if QgsWkbTypes.hasZ(wt) else float("nan"),
                                    0.0 if QgsWkbTypes.hasM(wt) else float("nan")))
        lyr = self.layer
        if not lyr.isEditable() and not lyr.startEditing():
            self.iface.messageBar().pushWarning("Set location", f"Could not start editing '{lyr.name()}'.")
            return
        lyr.changeGeometry(self.fid, geom)
        mfix.fix_nan_m(lyr)
        if lyr.commitChanges(False):
            self.iface.messageBar().pushSuccess("Set location", f"{qc._lname(lyr)} #{self.fid} placed and saved.")
            self.canvas().unsetMapTool(self)
            self.done()
        else:
            self.iface.messageBar().pushCritical("Set location", "; ".join(lyr.commitErrors()[:2]))
            lyr.rollBack()
            lyr.startEditing()

    def keyPressEvent(self, e):
        from qgis.PyQt.QtCore import Qt
        if e.key() == Qt.Key.Key_Escape:
            self.canvas().unsetMapTool(self)
