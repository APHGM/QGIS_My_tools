import os
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtWidgets import (QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QListWidget,
                                 QListWidgetItem, QCheckBox, QLineEdit, QFileDialog, QTableWidget,
                                 QTableWidgetItem, QApplication, QDoubleSpinBox, QFormLayout, QMessageBox)
from qgis.core import QgsProject, QgsVectorLayer, QgsWkbTypes, QgsMapLayerType, Qgis
from . import qc, form_setup
from . import help as help_mod


class QcDialog(QDialog):
    def __init__(self, iface, parent=None):
        super().__init__(parent)
        self.iface = iface
        self.setWindowTitle(f"GDB Capture - Run QC (v{help_mod.version()})")
        self.resize(720, 640)
        lay = QVBoxLayout(self)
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
        self.status = QLabel("")
        lay.addWidget(self.status)
        self.table = QTableWidget()
        lay.addWidget(self.table, 3)
        self.refresh()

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
        self.run.setEnabled(False)
        try:
            issues = qc.run_qc(
                layers, sel, ref, None,
                {"expected_crs": self.crs.text().strip(), "min_area": self.minarea.value(),
                 "overlap_tol": self.otol.value()},
                progress=lambda n, t, name: (self.status.setText(f"Checking {name} ({n + 1}/{t})…"),
                                             QApplication.processEvents()))
        finally:
            self.run.setEnabled(True)
        self.show_results(issues, layers, sel)

    def show_results(self, issues, layers, sel):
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
                QgsProject.instance().addMapLayer(vl)
        self.status.setText(
            (f"{n} issue(s) found. " if n else "No issues found. ") + f"Report: {csvp}" +
            (f"  |  map layer: {gpkg}" if gpkg else ""))
        self.iface.messageBar().pushMessage("GDB Capture QC", f"{n} issue(s). Report saved to {csvp}",
                                            level=Qgis.MessageLevel.Warning if n else Qgis.MessageLevel.Success, duration=10)
