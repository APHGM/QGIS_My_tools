"""Label settings: choose what the map labels show (code, readable name, any other field), size and scale."""
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtWidgets import (QDialog, QVBoxLayout, QHBoxLayout, QLabel, QListWidget, QListWidgetItem,
                                 QPushButton, QDoubleSpinBox, QSpinBox)
from qgis.core import QgsProject, QgsVectorLayer, QgsWkbTypes

from . import qc, style


class LabelDialog(QDialog):
    def __init__(self, iface, parent=None):
        super().__init__(parent)
        self.setWindowTitle("GDB Capture - Label settings")
        self.resize(460, 560)
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel("<b>1. Layers to label</b> (GDB layers in this project)"))
        self.layers = QListWidget()
        self.layers.setMaximumHeight(150)
        lay.addWidget(self.layers)
        lay.addWidget(QLabel("<b>2. What to show</b> - ticked items appear on separate lines, in this order"))
        self.parts = QListWidget()
        lay.addWidget(self.parts)
        row = QHBoxLayout()
        up = QPushButton("Move up")
        dn = QPushButton("Move down")
        up.clicked.connect(lambda: self._move(-1))
        dn.clicked.connect(lambda: self._move(1))
        row.addWidget(up)
        row.addWidget(dn)
        row.addStretch()
        lay.addLayout(row)
        row = QHBoxLayout()
        row.addWidget(QLabel("Text size"))
        self.size = QDoubleSpinBox()
        self.size.setRange(4, 30)
        row.addWidget(self.size)
        row.addWidget(QLabel("  Show labels when zoomed in to 1:"))
        self.scale = QSpinBox()
        self.scale.setRange(100, 1000000)
        self.scale.setSingleStep(500)
        row.addWidget(self.scale)
        lay.addLayout(row)
        row = QHBoxLayout()
        ok = QPushButton("Apply")
        ok.clicked.connect(self.apply)
        cl = QPushButton("Close")
        cl.clicked.connect(self.close)
        row.addStretch()
        row.addWidget(ok)
        row.addWidget(cl)
        lay.addLayout(row)
        self.status = QLabel("")
        lay.addWidget(self.status)
        self.refresh()

    def refresh(self):
        self.layers.clear()
        fields = {}
        for l in QgsProject.instance().mapLayers().values():
            if isinstance(l, QgsVectorLayer) and l.providerType() == "ogr" and qc._gdb_of(l) \
                    and l.geometryType() != QgsWkbTypes.GeometryType.NullGeometry:
                it = QListWidgetItem(l.name())
                it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                it.setCheckState(Qt.CheckState.Checked)
                it.setData(Qt.ItemDataRole.UserRole, l.id())
                self.layers.addItem(it)
                for f in l.fields():
                    fields.setdefault(f.name().lower(), f.name())
        cur, size, scale = style.label_prefs()
        low = [c.lower() for c in cur]
        self.parts.clear()
        entries = [(style.NAME_TOKEN, "Name (readable text from the lists CSV)")]
        entries += [(n, n) for k, n in sorted(fields.items()) if k not in ("shape_length", "shape_area")]
        order = {k: i for i, k in enumerate(low)}
        entries.sort(key=lambda e: order.get(e[0].lower(), 999))
        for tok, text in entries:
            it = QListWidgetItem(text)
            it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            it.setCheckState(Qt.CheckState.Checked if tok.lower() in order else Qt.CheckState.Unchecked)
            it.setData(Qt.ItemDataRole.UserRole, tok)
            self.parts.addItem(it)
        self.size.setValue(size)
        self.scale.setValue(int(scale))

    def _move(self, d):
        r = self.parts.currentRow()
        if r < 0 or not 0 <= r + d < self.parts.count():
            return
        it = self.parts.takeItem(r)
        self.parts.insertItem(r + d, it)
        self.parts.setCurrentRow(r + d)

    def apply(self):
        parts = [self.parts.item(i).data(Qt.ItemDataRole.UserRole) for i in range(self.parts.count())
                 if self.parts.item(i).checkState() == Qt.CheckState.Checked]
        if not parts:
            self.status.setText("Tick at least one item to show.")
            return
        style.save_label_prefs(parts, self.size.value(), self.scale.value())
        n = 0
        for i in range(self.layers.count()):
            it = self.layers.item(i)
            if it.checkState() != Qt.CheckState.Checked:
                continue
            l = QgsProject.instance().mapLayer(it.data(Qt.ItemDataRole.UserRole))
            if l is not None and style.set_labels(l, qc._lname(l), qc._gdb_of(l), parts, self.size.value(),
                                                  self.scale.value()):
                n += 1
        self.status.setText("Labels updated on %d layer(s). Save the project to keep them." % n)
