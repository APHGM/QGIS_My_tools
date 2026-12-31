import os
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtWidgets import (QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QListWidget,
                                 QListWidgetItem, QCheckBox, QLineEdit, QFileDialog, QTableWidget,
                                 QTableWidgetItem, QApplication, QDoubleSpinBox, QFormLayout, QMessageBox,
                                 QComboBox, QAbstractItemView, QWidget)
from qgis.core import (QgsProject, QgsVectorLayer, QgsWkbTypes, QgsMapLayerType, Qgis, QgsCoordinateTransform,
                       QgsGeometry, QgsPointXY)
from . import qc, form_setup, recycle
from . import help as help_mod


class QcDialog(QDialog):
    def __init__(self, iface, parent=None):
        super().__init__(parent)
        self.iface = iface
        self.setWindowTitle(f"GDB Capture - Run QC (v{help_mod.version()})")
        self.resize(720, 640)
        outer = QVBoxLayout(self)
        self.setup = QWidget()                      # everything needed to START a run; hidden after a run
        lay = QVBoxLayout(self.setup)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(QLabel("<b>1. Layers to check</b> (GDB layers loaded in this project)"))
        self.layers = QListWidget()
        lay.addWidget(self.layers, 2)
        r = QHBoxLayout()
        for t, v in (("All", True), ("None", False)):
            b = QPushButton(t)
            b.clicked.connect(lambda _=False, v=v: self._tick(v))
            r.addWidget(b)
        r.addStretch()
        lay.addLayout(r)
        lay.addWidget(QLabel("<b>2. Checks</b>"))
        self.checks = {}
        for cid, text in qc.CHECKS:
            cb = QCheckBox(text)
            cb.setChecked(True)
            self.checks[cid] = cb
            lay.addWidget(cb)
        form = QFormLayout()
        self.crs = QLineEdit(qc.DEFAULTS["expected_crs"])
        form.addRow("Expected CRS", self.crs)
        rr = QHBoxLayout()
        self.ref = QLineEdit()
        self.ref.setPlaceholderText("optional: reference .gdb with the correct schema")
        b = QPushButton("Browse…")
        b.clicked.connect(self._browse_ref)
        rr.addWidget(self.ref)
        rr.addWidget(b)
        form.addRow("Reference GDB", rr)
        self.minarea = QDoubleSpinBox()
        self.minarea.setRange(0, 1000)
        self.minarea.setValue(qc.DEFAULTS["min_area"])
        self.minarea.setSuffix(" sq m")
        form.addRow("Smallest polygon allowed", self.minarea)
        self.otol = QDoubleSpinBox()
        self.otol.setDecimals(3)
        self.otol.setRange(0, 100)
        self.otol.setValue(qc.DEFAULTS["overlap_tol"])
        self.otol.setSuffix(" sq m")
        form.addRow("Overlap tolerance", self.otol)
        lay.addLayout(form)
        self.run = QPushButton("Run QC")
        self.run.clicked.connect(self.go)
        lay.addWidget(self.run)
        hb = QPushButton("Help - what each check means")
        hb.clicked.connect(lambda: help_mod.open_help("qc"))
        lay.addWidget(hb)
        outer.addWidget(self.setup)
        bar = QHBoxLayout()
        self.toggle = QPushButton("▲ Hide settings")
        self.toggle.clicked.connect(lambda: self.set_setup_visible(not self.setup.isVisible()))
        self.rerun = QPushButton("Run QC again")
        self.rerun.clicked.connect(self.go)
        bar.addWidget(self.toggle)
        bar.addWidget(self.rerun)
        bar.addStretch()
        outer.addLayout(bar)
        lay = outer
        self.status = QLabel("")
        lay.addWidget(self.status)
        self.table = QTableWidget()
        lay.addWidget(self.table, 2)
        # ---- issue list: zoom / mark fixed / re-check ----
        lay.addWidget(QLabel("<b>3. Issues</b> - click a row to zoom to it; fix it on the map; "
                             "then <i>Mark fixed</i> (or <i>Re-check</i> to let QC confirm)"))
        row = QHBoxLayout()
        self.filter = QComboBox()
        self.filter.addItem("All checks", None)
        self.filter.currentIndexChanged.connect(self.render_issues)
        row.addWidget(self.filter)
        self.autozoom = QCheckBox("Zoom when I click a row")
        self.autozoom.setChecked(True)
        row.addWidget(self.autozoom)
        row.addStretch()
        for text, slot in (("◀ Prev", lambda: self.step(-1)), ("Next ▶", lambda: self.step(1)),
                           ("Zoom", self.zoom_selected), ("Set location…", self.set_location),
                           ("Delete feature", self.delete_selected), ("Mark fixed", self.mark_fixed),
                           ("Re-check", self.recheck)):
            b = QPushButton(text)
            b.clicked.connect(lambda _=False, f=slot: f())
            row.addWidget(b)
        lay.addLayout(row)
        self.itable = QTableWidget()
        self.itable.setColumnCount(5)
        self.itable.setHorizontalHeaderLabels(["Layer", "ID", "Check", "Field", "Detail"])
        self.itable.horizontalHeader().setStretchLastSection(True)
        self.itable.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.itable.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.itable.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.itable.itemSelectionChanged.connect(self._row_changed)
        lay.addWidget(self.itable, 3)
        self.issues, self.run_layers, self.run_sel, self.run_opts, self.run_ref = [], [], set(), {}, None
        self.shown = []
        self.qc_layer = None
        self.refresh()

    def set_setup_visible(self, vis):
        self.setup.setVisible(vis)
        self.toggle.setText("▲ Hide settings" if vis else "▼ Show settings (layers, checks, options)")

    def _tick(self, v):
        for i in range(self.layers.count()):
            self.layers.item(i).setCheckState(Qt.CheckState.Checked if v else Qt.CheckState.Unchecked)

    def _browse_ref(self):
        d = QFileDialog.getExistingDirectory(self, "Reference File Geodatabase (.gdb folder)")
        if d:
            self.ref.setText(d)

    def refresh(self):
        self.layers.clear()
        for l in QgsProject.instance().mapLayers().values():
            if isinstance(l, QgsVectorLayer) and l.providerType() == "ogr" and qc._gdb_of(l) \
                    and l.geometryType() != QgsWkbTypes.GeometryType.NullGeometry:
                it = QListWidgetItem(f"{l.name()}   ({l.featureCount()} features)")
                it.setData(Qt.ItemDataRole.UserRole, l.id())
                it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                it.setCheckState(Qt.CheckState.Checked if l.featureCount() else Qt.CheckState.Unchecked)
                self.layers.addItem(it)

    def showEvent(self, e):
        self.refresh()
        super().showEvent(e)

    def go(self):
        ids = [self.layers.item(i).data(Qt.ItemDataRole.UserRole) for i in range(self.layers.count())
               if self.layers.item(i).checkState() == Qt.CheckState.Checked]
        layers = [QgsProject.instance().mapLayer(i) for i in ids]
        sel = {c for c, cb in self.checks.items() if cb.isChecked()}
        if not layers or not sel:
            QMessageBox.information(self, "QC", "Tick at least one layer and one check.")
            return
        ref = self.ref.text().strip() or None
        if "schema" in sel and not ref:
            sel.discard("schema")
        self.reset_results()                          # new run: old table, issue list and QC_Errors layer go first
        self.run.setEnabled(False)
        self.run_opts = {"expected_crs": self.crs.text().strip(), "min_area": self.minarea.value(),
                         "overlap_tol": self.otol.value()}
        self.run_ref = ref
        try:
            issues = qc.run_qc(
                layers, sel, ref, None, self.run_opts,
                progress=lambda n, t, name: (self.status.setText(f"Checking {name} ({n + 1}/{t})…"),
                                             QApplication.processEvents()))
        finally:
            self.run.setEnabled(True)
        self.show_results(issues, layers, sel)

    def reset_results(self):
        """Empty the summary table and the issue list, drop the highlight and remove earlier QC_Errors layers."""
        self._clear_marker()
        self.issues, self.shown = [], []
        self.table.clear()
        self.table.setRowCount(0)
        self.table.setColumnCount(0)
        self.itable.setRowCount(0)
        self.filter.blockSignals(True)
        self.filter.clear()
        self.filter.addItem("All checks", None)
        self.filter.blockSignals(False)
        for l in QgsProject.instance().mapLayers().values():
            if isinstance(l, QgsVectorLayer) and l.selectedFeatureCount():
                l.removeSelection()
        self.remove_qc_layers()
        self.status.setText("Running QC…")
        QApplication.processEvents()

    def remove_qc_layers(self):
        old = []
        for l in QgsProject.instance().mapLayers().values():
            if isinstance(l, QgsVectorLayer) and l.providerType() == "memory" and (
                    l.customProperty("gdb_capture/qc_layer") or
                    (l.name() == "QC_Errors" and l.fields().indexOf("check") >= 0 and l.fields().indexOf("feature_id") >= 0)):
                old.append(l.id())
        if old:
            QgsProject.instance().removeMapLayers(old)
        self.qc_layer = None

    def show_results(self, issues, layers, sel):
        self.issues, self.run_layers, self.run_sel = list(issues), list(layers), set(sel)
        self.render_summary()
        self.filter.blockSignals(True)
        self.filter.clear()
        self.filter.addItem("All checks", None)
        for c, _ in qc.CHECKS:
            if c in sel:
                self.filter.addItem(c, c)
        self.filter.blockSignals(False)
        self.render_issues()
        self._after_report(issues, layers)
        self.set_setup_visible(False)               # after a run show only the results and the issue list

    def _located(self):
        return [i for i in self.issues if not (i["fid"] is None and i["detail"].startswith("more than"))]

    def render_summary(self):
        layers, sel, issues = self.run_layers, self.run_sel, self.issues
        summ = qc.summary(issues, layers, sorted(sel, key=[c for c, _ in qc.CHECKS].index))
        cols = [c for c, _ in qc.CHECKS if c in sel]
        self.table.clear()
        self.table.setRowCount(len(layers))
        self.table.setColumnCount(len(cols) + 1)
        self.table.setHorizontalHeaderLabels(cols + ["total"])
        self.table.setVerticalHeaderLabels([l.name() for l in layers])
        for r, l in enumerate(layers):
            tot = 0
            for c, k in enumerate(cols):
                n = summ[l.name()][k]
                tot += n
                it = QTableWidgetItem(str(n) if n else "OK")
                if n:
                    it.setBackground(Qt.GlobalColor.darkRed)
                self.table.setItem(r, c, it)
            self.table.setItem(r, len(cols), QTableWidgetItem(str(tot)))

    def _after_report(self, issues, layers):
        n = sum(1 for i in issues if not i["detail"].startswith("more than"))
        gdb = qc._gdb_of(layers[0])
        base = os.path.join(os.path.dirname(gdb), os.path.splitext(os.path.basename(gdb))[0] + "_QC_" +
                            __import__("datetime").datetime.now().strftime("%Y%m%d_%H%M"))
        try:
            csvp, gpkg = qc.write_report(issues, base)
        except OSError as e:
            csvp, gpkg = None, None
            self.status.setText(f"Could not write report: {e}")
            return
        if n:
            vl = qc.to_layer(issues)
            if vl.featureCount():
                from . import style
                style.style_qc_layer(vl)
                vl.setCustomProperty("gdb_capture/qc_layer", True)
                QgsProject.instance().addMapLayer(vl)
                self.qc_layer = vl
        self.status.setText(
            (f"{n} issue(s) found. " if n else "No issues found. ") + f"Report: {csvp}" +
            (f"  |  map layer: {gpkg}" if gpkg else ""))
        self.iface.messageBar().pushMessage("GDB Capture QC", f"{n} issue(s). Report saved to {csvp}",
                                            level=Qgis.MessageLevel.Warning if n else Qgis.MessageLevel.Success, duration=10)

    # ---- issue list -----------------------------------------------------------------------------------------
    def render_issues(self):
        want = self.filter.currentData()
        self.shown = [i for i in self._located() if want is None or i["check"] == want]
        t = self.itable
        t.blockSignals(True)
        t.setRowCount(len(self.shown))
        for r, i in enumerate(self.shown):
            for c, v in enumerate((i["layer"], "" if i["fid"] is None else i["fid"], i["check"], i["field"],
                                   i["detail"])):
                t.setItem(r, c, QTableWidgetItem(str(v)))
        t.blockSignals(False)
        t.resizeColumnsToContents()
        t.horizontalHeader().setStretchLastSection(True)

    def _rows(self):
        return sorted({ix.row() for ix in self.itable.selectedIndexes()})

    def _row_changed(self):
        if self.autozoom.isChecked() and len(self._rows()) == 1:
            self.zoom_selected()

    def step(self, d):
        n = self.itable.rowCount()
        if not n:
            return
        rows = self._rows()
        r = (rows[0] + d) % n if rows else 0
        self.itable.selectRow(r)
        self.itable.scrollToItem(self.itable.item(r, 0))
        if not self.autozoom.isChecked():
            self.zoom_selected()

    def _gdb_layer(self, name):
        for l in QgsProject.instance().mapLayersByName(name):
            if isinstance(l, QgsVectorLayer):
                return l
        return None

    def zoom_selected(self):
        rows = self._rows()
        if not rows:
            return
        i = self.shown[rows[0]]
        canvas = self.iface.mapCanvas()
        dest = canvas.mapSettings().destinationCrs()
        lyr = self._gdb_layer(i["layer"])
        for l in QgsProject.instance().mapLayers().values():          # leave only this feature highlighted
            if isinstance(l, QgsVectorLayer) and l.selectedFeatureCount():
                l.removeSelection()
        geom = None
        if lyr is not None and i["fid"] is not None:
            f = lyr.getFeature(int(i["fid"]))
            if f.isValid() and not f.geometry().isNull():
                lyr.select(f.id())
                geom = QgsGeometry(f.geometry())
                geom.transform(QgsCoordinateTransform(lyr.crs(), dest, QgsProject.instance()))
        small = geom is not None and max(geom.boundingBox().width(), geom.boundingBox().height()) < 80
        exact = i["point"] is not None and i["detail"].startswith("Invalid geometry")   # error at a spot: go to it
        self._clear_marker()
        if i["point"] is not None:
            from qgis.gui import QgsVertexMarker
            mc = QgsCoordinateTransform(i["crs"], dest, QgsProject.instance()).transform(QgsPointXY(i["point"]))
            self._marker = QgsVertexMarker(canvas)
            self._marker.setCenter(mc)
            self._marker.setIconType(QgsVertexMarker.IconType.ICON_CIRCLE)
            self._marker.setColor(Qt.GlobalColor.red)
            self._marker.setIconSize(26)
            self._marker.setPenWidth(4)
        if exact:
            canvas.setCenter(mc)
            canvas.zoomScale(120)
        elif geom is not None and (small or i["point"] is None):
            rect = geom.boundingBox()
            rect.scale(2.5)                                           # some context around the feature
            canvas.setExtent(rect)
            if canvas.scale() < 100:
                canvas.zoomScale(100)
        elif i["point"] is not None:                                   # big feature: go to the problem spot itself
            c = QgsCoordinateTransform(i["crs"], dest, QgsProject.instance()).transform(QgsPointXY(i["point"]))
            canvas.setCenter(c)
            canvas.zoomScale(400)
        canvas.refresh()
        try:
            if i["point"] is not None:
                c = QgsCoordinateTransform(i["crs"], dest, QgsProject.instance()).transform(QgsPointXY(i["point"]))
                canvas.flashGeometries([QgsGeometry.fromPointXY(c)], dest)
            elif geom is not None:
                canvas.flashGeometries([geom], dest)
        except Exception:
            pass

    def _clear_marker(self):
        m = getattr(self, "_marker", None)
        if m is not None:
            try:
                self.iface.mapCanvas().scene().removeItem(m)
            except Exception:
                pass
        self._marker = None

    def closeEvent(self, e):
        self._clear_marker()
        super().closeEvent(e)

    def _drop(self, items):
        """Remove issues from the list and from the QC_Errors map layer."""
        gone = {id(i) for i in items}
        self.issues = [i for i in self.issues if id(i) not in gone]
        vl = self.qc_layer
        try:
            if vl is not None and vl.isValid():
                keys = {(i["layer"], i["fid"], i["check"], i["field"], i["detail"]) for i in items}
                ids = [f.id() for f in vl.getFeatures()
                       if (f["layer"], f["feature_id"], f["check"], f["field"], f["detail"]) in keys]
                if ids:
                    vl.dataProvider().deleteFeatures(ids)
                    vl.triggerRepaint()
        except RuntimeError:
            self.qc_layer = None
        self.render_summary()
        self.render_issues()
        self.status.setText(f"{len(self._located())} issue(s) left.")

    def mark_fixed(self):
        rows = self._rows()
        if not rows:
            return
        first = rows[0]
        self._drop([self.shown[r] for r in rows])
        n = self.itable.rowCount()
        if n:
            self.itable.selectRow(min(first, n - 1))                 # straight on to the next issue
        else:
            for l in QgsProject.instance().mapLayers().values():
                if isinstance(l, QgsVectorLayer) and l.selectedFeatureCount():
                    l.removeSelection()
            self._clear_marker()
            self.status.setText("All issues cleared.")

    def recheck(self):
        """Re-run the selected rows' checks on the layers from the last run and drop the ones that are now fine."""
        rows = self._rows() or list(range(len(self.shown)))
        checks = {self.shown[r]["check"] for r in rows}
        layers = [l for l in self.run_layers if l is not None and l.isValid()]
        if not checks or not layers:
            return
        self.status.setText("Re-checking…")
        QApplication.processEvents()
        now = qc.run_qc(layers, checks, self.run_ref, None, self.run_opts)
        key = lambda i: (i["layer"], i["fid"], i["check"], i["field"])
        still = {key(i) for i in now}
        fixed = [i for i in self._located() if i["check"] in checks and key(i) not in still]
        if fixed:
            self._drop(fixed)
        self.status.setText(f"Re-check done: {len(fixed)} fixed and removed, "
                            f"{len(self._located())} issue(s) left.")

    # ---- fixes that need no click on the feature (it may have no geometry to click on) ---------------------
    def delete_selected(self):
        """Delete the features behind the selected issues from the GDB (after confirmation)."""
        rows = self._rows()
        items = [self.shown[r] for r in rows if self.shown[r]["fid"] is not None]
        if not items:
            return
        per = {}
        for i in items:
            per.setdefault(i["layer"], set()).add(int(i["fid"]))
        txt = "\n".join(f"{n}: {len(f)} feature(s)  (ids {', '.join(map(str, sorted(f)[:8]))}{'...' if len(f) > 8 else ''})"
                        for n, f in per.items())
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle("Delete features")
        box.setText("Delete these features from the GDB?")
        box.setInformativeText(txt + "\n\nThey are removed straight away and cannot be undone.")
        box.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel)
        box.setDefaultButton(QMessageBox.StandardButton.Cancel)
        if box.exec() != QMessageBox.StandardButton.Yes:
            return
        from . import mfix
        gone_keys, backups = set(), set()
        for name, fids in per.items():
            lyr = self._gdb_layer(name)
            if lyr is None or (not lyr.isEditable() and not lyr.startEditing()):
                self.status.setText(f"Could not edit {name} (GDB open in ArcGIS or read-only?).")
                continue
            backup = recycle.save_deleted(lyr, [f for f in (lyr.getFeature(x) for x in fids) if f.isValid()],
                                          "QC issue list")
            if backup is None:
                self.status.setText(f"{name}: could not write the backup of the deleted features - nothing deleted.")
                continue
            backups.add(backup)
            lyr.deleteFeatures(list(fids))
            if lyr.commitChanges(False):
                gone_keys |= {(name, f) for f in fids}
            else:
                self.status.setText(f"{name}: {'; '.join(lyr.commitErrors()[:2])}")
                lyr.rollBack()
                lyr.startEditing()
        done = [i for i in self.issues if (i["layer"], i["fid"]) in gone_keys]
        if done:
            self._drop(done)
            self.status.setText(f"Deleted {len(gone_keys) and sum(len(v) for v in per.values())} feature(s); "
                                f"{len(self._located())} issue(s) left. Backup copy: {', '.join(sorted(backups))}")

    def set_location(self):
        """Give a point feature that has no geometry a location: click on the map."""
        rows = self._rows()
        if len(rows) != 1:
            self.status.setText("Select ONE issue (a point feature with missing geometry), then Set location.")
            return
        i = self.shown[rows[0]]
        lyr = self._gdb_layer(i["layer"])
        if lyr is None or i["fid"] is None or lyr.geometryType() != QgsWkbTypes.GeometryType.PointGeometry:
            self.status.setText("Set location works for point layers only.")
            return
        from .edit_tool import SetLocationTool
        self._loc_tool = SetLocationTool(self.iface, lyr, int(i["fid"]), lambda: self._location_done(i))
        self.iface.mapCanvas().setMapTool(self._loc_tool)
        self.status.setText(f"Click the map where {i['layer']} #{i['fid']} is located (Esc to cancel).")

    def _location_done(self, issue):
        self._drop([issue])
        self.status.setText(f"Location set and saved. {len(self._located())} issue(s) left.")
