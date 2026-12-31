"""Dockable tool palette: one button per GDB layer (start point / line / polygon capture) + timed autosave."""
import time
from . import mfix
from qgis.PyQt.QtCore import Qt, QTimer
from qgis.PyQt.QtWidgets import (QDockWidget, QWidget, QVBoxLayout, QHBoxLayout, QPushButton, QLabel,
                                 QLineEdit, QScrollArea, QSpinBox, QCheckBox, QFrame)
from qgis.core import QgsProject, QgsVectorLayer, QgsWkbTypes, QgsLayerTree

GEOM = {0: ("Point", "●"), 1: ("Line", "╱"), 2: ("Polygon", "▱")}


class CapturePalette(QDockWidget):
    def __init__(self, iface, parent=None):
        super().__init__("GDB Capture Palette", parent)
        self.setObjectName("GdbCapturePalette")
        self.iface = iface
        self.buttons = {}            # layer id -> button
        self.order = []              # layer ids in palette order (hotkey slots 1-9)
        self.last_id = None
        self.deadline = None         # time.time() of next autosave
        self.last_save = None

        body = QWidget()
        v = QVBoxLayout(body)
        v.setContentsMargins(6, 6, 6, 6)

        self.search = QLineEdit()
        self.search.setPlaceholderText("Filter layers (e.g. road, building, pole)…")
        self.search.textChanged.connect(self.apply_filter)
        v.addWidget(self.search)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.inner = QWidget()
        self.inner_lay = QVBoxLayout(self.inner)
        self.inner_lay.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.scroll.setWidget(self.inner)
        v.addWidget(self.scroll, 1)

        self.now_label = QLabel("Not capturing")
        self.now_label.setWordWrap(True)
        self.now_label.setStyleSheet("font-weight:bold;")
        v.addWidget(self.now_label)

        row = QHBoxLayout()
        self.auto = QCheckBox("Autosave every")
        self.auto.setChecked(True)
        self.mins = QSpinBox()
        self.mins.setRange(1, 120)
        self.mins.setValue(10)
        self.mins.setSuffix(" min")
        row.addWidget(self.auto)
        row.addWidget(self.mins)
        row.addStretch()
        v.addLayout(row)
        self.status = QLabel("")
        self.status.setWordWrap(True)
        v.addWidget(self.status)

        row2 = QHBoxLayout()
        for text, fn in (("Save now", self.save_now), ("Save && stop all", self.save_and_stop)):
            b = QPushButton(text)
            b.clicked.connect(fn)
            row2.addWidget(b)
        v.addLayout(row2)
        hk = QLabel("Hotkeys: Ctrl+Alt+1…9 start layer · 0 resume last · S save · X save & stop · D palette")
        hk.setWordWrap(True)
        hk.setStyleSheet("color:#666; font-size:90%;")
        v.addWidget(hk)
        self.setWidget(body)

        self.timer = QTimer(self)
        self.timer.setInterval(1000)
        self.timer.timeout.connect(self.tick)
        self.timer.start()
        self.auto.toggled.connect(self.reset_deadline)
        self.mins.valueChanged.connect(self.reset_deadline)

        p = QgsProject.instance()
        p.layersAdded.connect(self._schedule)
        p.layersRemoved.connect(self._schedule)
        p.layerTreeRoot().visibilityChanged.connect(lambda *_: None)
        self.rebuild()

    # ---- buttons --------------------------------------------------------------------
    def _group_of(self, layer):
        node = QgsProject.instance().layerTreeRoot().findLayer(layer.id())
        par = node.parent() if node else None
        return par.name() if par is not None and par.parent() is not None else ""

    def _schedule(self, *_):
        QTimer.singleShot(200, self.rebuild)

    def rebuild(self, *_):
        for i in reversed(range(self.inner_lay.count())):
            w = self.inner_lay.takeAt(i).widget()
            if w:
                w.hide()
                w.setParent(None)
                w.deleteLater()
        self.buttons = {}
        self.order = []
        groups = {}
        for l in QgsProject.instance().mapLayers().values():
            if isinstance(l, QgsVectorLayer) and l.geometryType() in GEOM and l.providerType() == "ogr":
                groups.setdefault(self._group_of(l), []).append(l)
        for g in sorted(groups):
            if g:
                h = QLabel(g)
                h.setStyleSheet("font-weight:bold; margin-top:6px; color:#555;")
                h.setProperty("hdr", g)
                self.inner_lay.addWidget(h)
            for l in sorted(groups[g], key=lambda x: x.name().lower()):
                kind, sym = GEOM[int(l.geometryType())]
                n = len(self.order) + 1
                self.order.append(l.id())
                key = f"[{n}]  " if n <= 9 else ""
                b = QPushButton(f"{key}{sym}  Start {kind.lower()}  –  {l.name()}")
                b.setStyleSheet("text-align:left; padding:4px;")
                b.setToolTip(f"Start capturing {kind.lower()} features on {l.name()}"
                             + (f"  (Ctrl+Alt+{n})" if n <= 9 else ""))
                b.clicked.connect(lambda _=False, lid=l.id(): self.start(lid))
                b.setProperty("name", l.name().lower())
                self.inner_lay.addWidget(b)
                self.buttons[l.id()] = b
        self.apply_filter(self.search.text())

    def apply_filter(self, text):
        t = text.strip().lower()
        for b in self.buttons.values():
            b.setVisible(t in b.property("name") or t in b.text().lower())

    # ---- capture --------------------------------------------------------------------
    def start_slot(self, n):
        """Hotkey entry: n = 1..9 start nth palette layer, 0 = resume the last one used."""
        lid = self.last_id if n == 0 else (self.order[n - 1] if 0 < n <= len(self.order) else None)
        if lid is None:
            self.iface.messageBar().pushInfo("GDB Capture", "No layer in that slot." if n else "Nothing to resume yet.")
            return
        self.start(lid)

    def start(self, layer_id):
        lyr = QgsProject.instance().mapLayer(layer_id)
        if lyr is None:
            return
        self.last_id = layer_id
        from . import form_setup
        if form_setup.ensure_form(lyr):
            self.iface.messageBar().pushInfo("GDB Capture", f"Capture form set up on '{lyr.name()}' (it had none in this project).")
        self.iface.setActiveLayer(lyr)
        if not lyr.isEditable() and not lyr.startEditing():
            self.iface.messageBar().pushCritical("GDB Capture", f"Cannot edit '{lyr.name()}' (read-only or locked).")
            return
        self.iface.actionAddFeature().trigger()
        kind = GEOM[int(lyr.geometryType())][0].lower()
        self.now_label.setText(f"Capturing {kind}s on: {lyr.name()}")
        self.iface.messageBar().pushInfo("GDB Capture", f"Started {kind} capture on '{lyr.name()}'. "
                                         f"Autosave {'every %d min' % self.mins.value() if self.auto.isChecked() else 'is off'}.")
        for lid, b in self.buttons.items():
            b.setStyleSheet("text-align:left; padding:4px; background:#cfe8cf;" if lid == layer_id
                            else "text-align:left; padding:4px;")
        self.reset_deadline()

    # ---- saving ---------------------------------------------------------------------
    def _editing(self):
        return [l for l in QgsProject.instance().mapLayers().values()
                if isinstance(l, QgsVectorLayer) and l.isEditable()]

    def save_now(self, stop=False, quiet=False):
        saved, errors = [], []
        for l in self._editing():
            if l.isModified():
                mfix.fix_nan_m(l)
                if l.commitChanges(stop):
                    saved.append(l.name())
                else:
                    errors.append(f"{l.name()}: {'; '.join(l.commitErrors()[:2])}")
            elif stop:
                l.commitChanges(True)
        stamp = time.strftime("%H:%M:%S")
        if errors:
            self.iface.messageBar().pushCritical("GDB Capture – save problem", " | ".join(errors))
            self.status.setText(f"{stamp}: could not save – {errors[0][:120]}")
        elif saved:
            self.last_save = stamp
            self.iface.messageBar().pushSuccess("GDB Capture", f"Saved {len(saved)} layer(s) at {stamp}: {', '.join(saved)}")
            self.status.setText(f"Last save {stamp} ({', '.join(saved)})")
        elif not quiet:
            self.iface.messageBar().pushInfo("GDB Capture", f"Nothing new to save ({stamp}).")
        self.reset_deadline()
        return saved, errors

    def save_and_stop(self):
        self.save_now(stop=True)
        for l in QgsProject.instance().mapLayers().values():      # leave nothing highlighted / selected
            if isinstance(l, QgsVectorLayer) and l.selectedFeatureCount():
                l.removeSelection()
        self.now_label.setText("Not capturing")
        for b in self.buttons.values():
            b.setStyleSheet("text-align:left; padding:4px;")
        self.iface.actionPan().trigger()

    def reset_deadline(self, *_):
        self.deadline = time.time() + self.mins.value() * 60 if self.auto.isChecked() else None

    def tick(self):
        if not self._editing():
            self.deadline = None
            if self.last_save is None:
                self.status.setText("Autosave starts once you start capturing.")
            return
        if not self.auto.isChecked():
            self.status.setText("Autosave off.")
            return
        if self.deadline is None:
            self.reset_deadline()
        left = int(self.deadline - time.time())
        if left <= 0:
            self.save_now(quiet=True)
            return
        pending = sum(l.editBuffer().addedFeatures().__len__() + len(l.editBuffer().changedAttributeValues())
                      for l in self._editing() if l.editBuffer())
        self.status.setText(f"Next autosave in {left // 60}:{left % 60:02d} · {pending} unsaved edit(s)"
                            + (f" · last save {self.last_save}" if self.last_save else ""))
