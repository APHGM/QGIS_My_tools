import os
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtGui import QAction, QIcon
from qgis.PyQt.QtWidgets import (QDialog, QVBoxLayout, QHBoxLayout, QLineEdit, QPushButton, QLabel,
                                 QTreeWidget, QTreeWidgetItem, QFileDialog, QMessageBox,
                                 QApplication, QStyle)
from qgis.gui import QgsMapLayerComboBox, QgsFieldComboBox
from qgis.core import QgsMapLayerProxyModel, QgsProject, QgsVectorLayer, QgsWkbTypes, QgsMapLayerType, Qgis
from . import gdb_utils, form_setup
from . import help as help_mod

MENU = "&GDB Capture Tools"


class GdbDialog(QDialog):
    def __init__(self, iface, parent=None):
        super().__init__(parent)
        self.iface = iface
        self.setWindowTitle(f"GDB Capture Tools v{help_mod.version()}")
        self.resize(640, 520)
        lay = QVBoxLayout(self)
        row = QHBoxLayout()
        self.path = QLineEdit()
        self.path.setPlaceholderText("Choose a File Geodatabase (.gdb folder)")
        b = QPushButton("Browse…")
        b.clicked.connect(self.browse)
        row.addWidget(self.path)
        row.addWidget(b)
        lay.addLayout(row)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["Layer", "Geometry", "Features"])
        self.tree.setColumnWidth(0, 330)
        lay.addWidget(self.tree)
        sel = QHBoxLayout()
        for text, fn in (("Select all", lambda: self.set_all(True)),
                         ("Select none", lambda: self.set_all(False)),
                         ("Hide empty", self.hide_empty)):
            btn = QPushButton(text)
            btn.clicked.connect(fn)
            sel.addWidget(btn)
        sel.addStretch()
        lay.addLayout(sel)
        lrow = QHBoxLayout()
        b1 = QPushButton("Export dropdown lists (CSV)…")
        b1.setToolTip("Write every coded list found in this GDB to a CSV you can edit in Excel")
        b1.clicked.connect(self.export_lists)
        b2 = QPushButton("Use lists CSV…")
        b2.setToolTip("Choose the CSV whose lists become dropdowns when layers are loaded")
        b2.clicked.connect(self.choose_lists)
        self.lists_lbl = QLabel("")
        lrow.addWidget(b1)
        lrow.addWidget(b2)
        lrow.addWidget(self.lists_lbl, 1)
        lay.addLayout(lrow)
        self._show_lists()
        wrow = QHBoxLayout()
        wrow.addWidget(QLabel("Ward lookup:"))
        self.ward_layer = QgsMapLayerComboBox()
        self.ward_layer.setFilters(QgsMapLayerProxyModel.Filter.PolygonLayer)
        self.ward_layer.setAllowEmptyLayer(True)
        self.ward_field = QgsFieldComboBox()
        self.ward_layer.layerChanged.connect(self.ward_field.setLayer)
        ap = QPushButton("Apply")
        ap.setToolTip("Fill every *Ward* field automatically from this polygon layer when capturing")
        ap.clicked.connect(self.apply_ward)
        wrow.addWidget(self.ward_layer, 2)
        wrow.addWidget(self.ward_field, 1)
        wrow.addWidget(ap)
        lay.addLayout(wrow)
        lid, fld = form_setup.ward_setting()
        lyr = QgsProject.instance().mapLayer(lid) if lid else None
        if lyr is not None:
            self.ward_layer.setLayer(lyr)
            self.ward_field.setField(fld)
        self.info = QLabel("")
        lay.addWidget(self.info)
        act = QHBoxLayout()
        self.load_btn = QPushButton("Load selected layers")
        self.load_btn.clicked.connect(self.load_layers)
        self.new_btn = QPushButton("Create new empty GDB from selected layers…")
        self.new_btn.clicked.connect(self.create_gdb)
        act.addWidget(self.load_btn)
        act.addWidget(self.new_btn)
        hb = QPushButton("Help")
        hb.clicked.connect(lambda: help_mod.open_help("open"))
        act.addWidget(hb)
        lay.addLayout(act)

    def _show_lists(self):
        from qgis.core import QgsSettings
        p = QgsSettings().value("gdb_capture/lists_csv", "")
        self.lists_lbl.setText(os.path.basename(p) if p else "bundled lists")
        self.lists_lbl.setToolTip(p)

    def export_lists(self):
        from . import lists
        p = self.path.text().strip()
        if not p:
            QMessageBox.information(self, "GDB Capture Tools", "Choose a GDB first.")
            return
        dest, _ = QFileDialog.getSaveFileName(self, "Save dropdown lists", p.rstrip("/\\") + ".lists.csv", "CSV (*.csv)")
        if not dest:
            return
        try:
            n = lists.export_from_gdb(p, dest)
        except Exception as e:
            QMessageBox.critical(self, "GDB Capture Tools", f"Export failed:\n{e}")
            return
        self.info.setText(f"Wrote {n} list entries to {dest}. Edit in Excel, then 'Use lists CSV…' (reload layers to apply).")

    def choose_lists(self):
        from qgis.core import QgsSettings
        p, _ = QFileDialog.getOpenFileName(self, "Dropdown lists CSV", "", "CSV (*.csv)")
        if p:
            QgsSettings().setValue("gdb_capture/lists_csv", p)
            self._show_lists()
            self.info.setText("Lists CSV set. Load (or reload) layers to apply it.")

    def apply_ward(self):
        lyr = self.ward_layer.currentLayer()
        fld = self.ward_field.currentField()
        if lyr is None or not fld:
            form_setup.save_ward_setting("", "")
            self.info.setText("Ward lookup cleared (re-load layers to remove existing defaults).")
            return
        form_setup.save_ward_setting(lyr.id(), fld)
        n = form_setup.apply_ward_lookup_all()
        self.info.setText(f"Ward lookup on: {lyr.name()}.{fld} -> {n} ward field(s) will auto-fill.")

    def browse(self):
        p = QFileDialog.getExistingDirectory(self, "Select File Geodatabase (.gdb folder)")
        if p:
            self.path.setText(p)
            self.populate(p)

    def populate(self, p):
        self.tree.clear()
        try:
            layers = gdb_utils.list_layers(p)
        except Exception as e:
            QMessageBox.warning(self, "GDB Capture Tools", f"Cannot open this as a geodatabase:\n{e}")
            return
        groups = {}
        for l in layers:
            parent = groups.get(l["group"])
            if parent is None:
                parent = QTreeWidgetItem(self.tree, [l["group"] or "(ungrouped)"])
                parent.setFlags(parent.flags() | Qt.ItemFlag.ItemIsAutoTristate | Qt.ItemFlag.ItemIsUserCheckable)
                parent.setExpanded(True)
                groups[l["group"]] = parent
            it = QTreeWidgetItem(parent, [l["name"], l["geom"], str(l["count"])])
            it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            it.setCheckState(0, Qt.CheckState.Checked)
            it.setData(0, Qt.ItemDataRole.UserRole, (l["group"], l["name"], l["count"]))
        self.info.setText(f"{len(layers)} layers found.")

    def _items(self):
        for gi in range(self.tree.topLevelItemCount()):
            g = self.tree.topLevelItem(gi)
            for ci in range(g.childCount()):
                yield g.child(ci)

    def set_all(self, on):
        for it in self._items():
            it.setCheckState(0, Qt.CheckState.Checked if on else Qt.CheckState.Unchecked)

    def hide_empty(self):
        for it in self._items():
            if it.data(0, Qt.ItemDataRole.UserRole)[2] == 0:
                it.setCheckState(0, Qt.CheckState.Unchecked)

    def _checked(self):
        return [it.data(0, Qt.ItemDataRole.UserRole) for it in self._items()
                if it.checkState(0) == Qt.CheckState.Checked]

    def load_layers(self):
        p = self.path.text().strip()
        picked = self._checked()
        if not p or not picked:
            QMessageBox.information(self, "GDB Capture Tools", "Choose a GDB and tick at least one layer.")
            return
        add_layers_from_gdb(p, picked, os.path.basename(p))
        self.info.setText(f"Loaded {len(picked)} layers.")

    def create_gdb(self):
        p = self.path.text().strip()
        picked = self._checked()
        if not p or not picked:
            QMessageBox.information(self, "GDB Capture Tools", "Choose a template GDB and tick the layers to copy.")
            return
        dest, _ = QFileDialog.getSaveFileName(self, "New geodatabase (name it ending in .gdb)", "", "File Geodatabase (*.gdb)")
        if not dest:
            return
        if not dest.lower().endswith(".gdb"):
            dest += ".gdb"
        try:
            QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
            gdb_utils.create_with_hints(p, dest, [x[1] for x in picked])
        except Exception as e:
            QMessageBox.critical(self, "GDB Capture Tools", f"Could not create the GDB:\n{e}")
            return
        finally:
            QApplication.restoreOverrideCursor()
        groups = {x[1]: x[0] for x in picked}
        add_layers_from_gdb(dest, [(groups[n], n, 0) for n in groups], os.path.basename(dest))
        self.info.setText(f"Created {dest} and loaded it, ready for capture.")


def add_layers_from_gdb(path, picked, root_name):
    """Add layers to the project in a group tree mirroring the GDB's own groups."""
    root = QgsProject.instance().layerTreeRoot().addGroup(root_name)
    subs = {}
    for grp, name, _count in picked:
        lyr = QgsVectorLayer(f"{path}|layername={name}", name, "ogr")
        if not lyr.isValid():
            continue
        form_setup.configure_layer(lyr, path, name)
        from . import style
        style.apply_style(lyr, path, name)
        QgsProject.instance().addMapLayer(lyr, False)
        parent = root
        if grp:
            parent = subs.get(grp) or subs.setdefault(grp, root.addGroup(grp))
        parent.addLayer(lyr)


class GdbCapturePlugin:
    def __init__(self, iface):
        self.iface = iface
        self.actions = []
        self.dlg = None

    ICONS = {"Open / Create GDB": "open_gdb", "Capture Palette": "palette", "Start Capture": "start_capture",
             "Save && Stop Capture": "save_stop", "Run QC": "qc", "Set up loaded GDB layers": "setup",
             "Apply standard style": "style", "Edit feature (click)": "edit_feature",
             "Edit attributes (click)": "edit_attr", "Delete feature (click)": "delete",
             "Shared vertices move together": "topo", "Label settings": "labels", "Help / User guide": "help",
             "About / Version": "about"}

    def _add(self, text, icon, slot, tip):
        f = os.path.join(os.path.dirname(__file__), "icons", self.ICONS.get(text, "") + ".svg")
        if text in self.ICONS and os.path.exists(f):
            icon = QIcon(f)                       # informative custom icon; the standard one is the fallback
        a = QAction(icon, text, self.iface.mainWindow())
        a.setToolTip(tip)
        a.triggered.connect(slot)
        self.iface.addToolBarIcon(a)
        self.iface.addPluginToMenu(MENU, a)
        self.actions.append(a)
        return a

    def initGui(self):
        st = self.iface.mainWindow().style()
        self._add("Open / Create GDB", st.standardIcon(QStyle.StandardPixmap.SP_DirOpenIcon),
                  self.open_dialog, "Open a GDB as layers, or create a new empty GDB from its schema")
        from .palette import CapturePalette
        self.palette = CapturePalette(self.iface, self.iface.mainWindow())
        self.iface.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, self.palette)
        pa = self._add("Capture Palette", st.standardIcon(QStyle.StandardPixmap.SP_FileDialogListView),
                       lambda: self.palette.setVisible(not self.palette.isVisible()),
                       "Show/hide the capture tool palette (one-click start for point/line/polygon layers, autosave)")
        self._add("Start Capture", st.standardIcon(QStyle.StandardPixmap.SP_FileDialogNewFolder),
                  self.start_capture, "Start capturing features on the selected layer (point, line or polygon)")
        self._add("Save && Stop Capture", st.standardIcon(QStyle.StandardPixmap.SP_DialogSaveButton),
                  self.stop_capture, "Save and stop editing on ALL layers being edited, then return to Pan (Ctrl+Alt+X)")
        self._add("Run QC", st.standardIcon(QStyle.StandardPixmap.SP_DialogApplyButton),
                  self.open_qc, "Check loaded GDB layers: CRS, schema, dropdown values, mandatory fields, geometry")
        self._add("Set up loaded GDB layers", st.standardIcon(QStyle.StandardPixmap.SP_BrowserReload),
                  self.setup_loaded, "Apply the capture forms (dropdowns, defaults, mandatory fields) to GDB layers "
                                     "already in the project, e.g. dragged in from the Browser")
        self._add("Apply standard style", st.standardIcon(QStyle.StandardPixmap.SP_DesktopIcon),
                  lambda: self.setup_loaded(forms=False),
                  "Standard QC style on loaded GDB layers: colour by Sub_Class, hollow polygons, line styles, "
                  "point symbols, Code labels")
        self._add("Edit feature (click)", st.standardIcon(QStyle.StandardPixmap.SP_FileDialogContentsView),
                  self.edit_feature, "Click any feature of any GDB layer to edit its vertices; "
                                     "its layer is made editable and edits are saved to the GDB automatically (Ctrl+Alt+E)")
        self._add("Edit attributes (click)", st.standardIcon(QStyle.StandardPixmap.SP_FileDialogInfoView),
                  self.edit_attributes, "Click a polygon, line or point of any GDB layer to open its attribute "
                                        "form (dropdowns) - OK saves to the GDB automatically (Ctrl+Alt+A)")
        self._add("Delete feature (click)", st.standardIcon(QStyle.StandardPixmap.SP_TrashIcon),
                  self.delete_feature, "Click a feature of any GDB layer, confirm, and it is deleted from the "
                                       "GDB (Ctrl+Alt+K)")
        ta = self._add("Shared vertices move together", st.standardIcon(QStyle.StandardPixmap.SP_BrowserStop),
                       self.toggle_topo, "ON: moving a shared vertex moves every snapped polygon (boundaries stay "
                                         "joined). OFF: only the polygon you picked changes - use this to fix a "
                                         "duplicate vertex or geometry error in one polygon (Ctrl+Alt+T)")
        ta.setCheckable(True)
        from .edit_tool import topo_on
        ta.setChecked(topo_on())
        self.topo_action = ta
        self._add("Label settings", st.standardIcon(QStyle.StandardPixmap.SP_FileDialogDetailedView),
                  self.open_labels, "Choose what the map labels show: code, readable name, any other field")
        self._add("Help / User guide", st.standardIcon(QStyle.StandardPixmap.SP_DialogHelpButton),
                  lambda: help_mod.open_help(), "Open the GDB Capture Tools user guide")
        self._add("About / Version", st.standardIcon(QStyle.StandardPixmap.SP_MessageBoxInformation),
                  lambda: help_mod.about(self.iface.mainWindow()), "Show the plugin version")
        from . import alt_pick
        self.altpick = alt_pick.AltPick(self.iface)
        self.alt_action = QAction("Alt + click on the map makes that feature's layer active", self.iface.mainWindow())
        self.alt_action.setCheckable(True)
        self.alt_action.setChecked(alt_pick.enabled())
        self.alt_action.toggled.connect(alt_pick.set_enabled)
        self.iface.addPluginToMenu(MENU, self.alt_action)
        self.actions.append(self.alt_action)
        from . import instant_save
        self.instant = instant_save.InstantSave(self.iface)
        self.instant.start()
        self.instant_action = QAction("Instant save (edits go to the GDB ~1.5 s after each change)",
                                      self.iface.mainWindow())
        self.instant_action.setCheckable(True)
        self.instant_action.setChecked(instant_save.enabled())
        self.instant_action.toggled.connect(instant_save.set_enabled)
        self.iface.addPluginToMenu(MENU, self.instant_action)
        self.actions.append(self.instant_action)
        self._register_hotkeys()

    def setup_loaded(self, forms=True):
        from . import qc, style
        n = 0
        for l in QgsProject.instance().mapLayers().values():
            if isinstance(l, QgsVectorLayer) and l.providerType() == "ogr" and qc._gdb_of(l) \
                    and l.geometryType() != QgsWkbTypes.GeometryType.NullGeometry:
                if forms:
                    form_setup.configure_layer(l, qc._gdb_of(l), qc._lname(l))
                style.apply_style(l, qc._gdb_of(l), qc._lname(l))
                n += 1
        what = "Capture forms and style" if forms else "Standard style"
        self.iface.messageBar().pushMessage(
            "GDB Capture", f"{what} applied to {n} layer(s). Save the project to keep them.",
            level=Qgis.MessageLevel.Success, duration=8)

    def edit_feature(self):
        """Activate the click-to-edit tool (pick a feature on the map; layer + vertex tool + autosave follow)."""
        from .edit_tool import EditFeatureTool, enable_snapping
        if getattr(self, "edit_tool", None) is None:
            self.edit_tool = EditFeatureTool(self.iface)
        enable_snapping()
        self.iface.mapCanvas().setMapTool(self.edit_tool)
        self.iface.messageBar().pushInfo("Edit feature", "Click the feature you want to correct (on its edge, line or point).")

    def edit_attributes(self):
        from .edit_tool import EditAttributesTool
        if getattr(self, "attr_tool", None) is None:
            self.attr_tool = EditAttributesTool(self.iface)
        self.iface.mapCanvas().setMapTool(self.attr_tool)
        self.iface.messageBar().pushInfo("Edit attributes", "Click inside the polygon (or on the line / point) to edit its attributes.")

    def delete_feature(self):
        from .edit_tool import DeleteFeatureTool
        if getattr(self, "del_tool", None) is None:
            self.del_tool = DeleteFeatureTool(self.iface)
        self.iface.mapCanvas().setMapTool(self.del_tool)
        self.iface.messageBar().pushInfo("Delete feature", "Click the feature to delete (you will be asked to confirm).")

    def toggle_topo(self, *_):
        from .edit_tool import topo_on, set_topo
        on = not topo_on()
        set_topo(on)
        self.topo_action.setChecked(on)
        self.iface.messageBar().pushInfo(
            "GDB Capture", "Shared vertices MOVE TOGETHER (all snapped polygons follow)." if on else
            "Shared vertices OFF: only the polygon you pick changes. Click it with Edit feature (click) again.")

    def open_labels(self):
        from .label_dialog import LabelDialog
        if getattr(self, "lbldlg", None) is None:
            self.lbldlg = LabelDialog(self.iface, self.iface.mainWindow())
        self.lbldlg.refresh()
        self.lbldlg.show()
        self.lbldlg.raise_()

    def open_qc(self):
        from .qc_dialog import QcDialog
        if getattr(self, "qcdlg", None) is None:
            self.qcdlg = QcDialog(self.iface, self.iface.mainWindow())
        self.qcdlg.show()
        self.qcdlg.raise_()

    def _hotkey(self, text, keys, slot):
        a = QAction(text, self.iface.mainWindow())
        a.triggered.connect(lambda _=False: slot())
        self.iface.mainWindow().addAction(a)
        # registered actions show up (and can be rebound) under Settings > Keyboard Shortcuts
        self.iface.registerMainWindowAction(a, keys)
        self.hotkeys.append(a)

    def _register_hotkeys(self):
        self.hotkeys = []
        p = self.palette
        for n in range(1, 10):
            self._hotkey(f"GDB Capture: start palette layer {n}", f"Ctrl+Alt+{n}", lambda n=n: p.start_slot(n))
        self._hotkey("GDB Capture: resume last layer", "Ctrl+Alt+0", lambda: p.start_slot(0))
        self._hotkey("GDB Capture: edit feature (click)", "Ctrl+Alt+E", self.edit_feature)
        self._hotkey("GDB Capture: edit attributes (click)", "Ctrl+Alt+A", self.edit_attributes)
        self._hotkey("GDB Capture: delete feature (click)", "Ctrl+Alt+K", self.delete_feature)
        self._hotkey("GDB Capture: shared vertices on/off", "Ctrl+Alt+T", self.toggle_topo)
        self._hotkey("GDB Capture: save now", "Ctrl+Alt+S", lambda: p.save_now())
        self._hotkey("GDB Capture: save and stop all", "Ctrl+Alt+X", lambda: p.save_and_stop())
        self._hotkey("GDB Capture: show/hide palette", "Ctrl+Alt+D",
                     lambda: p.setVisible(not p.isVisible()))

    def unload(self):
        if getattr(self, "altpick", None):
            self.altpick.remove()
            self.altpick = None
        if getattr(self, "instant", None):
            self.instant.stop()
            self.instant = None
        for a in getattr(self, "hotkeys", []):
            self.iface.unregisterMainWindowAction(a)
            self.iface.mainWindow().removeAction(a)
        self.hotkeys = []
        if getattr(self, "palette", None):
            self.palette.timer.stop()
            self.iface.removeDockWidget(self.palette)
            self.palette.deleteLater()
            self.palette = None
        for a in self.actions:
            self.iface.removeToolBarIcon(a)
            self.iface.removePluginMenu(MENU, a)
        self.actions = []

    def open_dialog(self):
        if self.dlg is None:
            self.dlg = GdbDialog(self.iface, self.iface.mainWindow())
        self.dlg.show()
        self.dlg.raise_()

    def _layer(self):
        lyr = self.iface.activeLayer()
        if lyr is None or lyr.type() != QgsMapLayerType.VectorLayer:
            self.iface.messageBar().pushWarning("GDB Capture", "Select a vector layer in the Layers panel first.")
            return None
        if lyr.geometryType() == QgsWkbTypes.GeometryType.NullGeometry:
            self.iface.messageBar().pushWarning("GDB Capture", "This is a table without geometry; use the attribute table.")
            return None
        return lyr

    def start_capture(self):
        lyr = self._layer()
        if lyr is None:
            return
        if not lyr.isEditable() and not lyr.startEditing():
            self.iface.messageBar().pushCritical("GDB Capture", f"Cannot edit {lyr.name()}. Is the GDB read-only or locked?")
            return
        if form_setup.ensure_form(lyr):
            self.iface.messageBar().pushInfo("GDB Capture", f"Capture form set up on '{lyr.name()}' (it had none in this project).")
        self.iface.setActiveLayer(lyr)
        # QGIS's Add Feature tool follows the layer's geometry type (point/line/polygon).
        self.iface.actionAddFeature().trigger()
        kind = {0: "point", 1: "line", 2: "polygon"}.get(int(lyr.geometryType()), "feature")
        self.iface.messageBar().pushInfo("GDB Capture", f"Capturing {kind}s on '{lyr.name()}'. Click on the map to digitise.")

    def stop_capture(self):
        """Save and stop editing on EVERY layer being edited (capture or click-edit), clear selections, back to Pan."""
        self.palette.save_and_stop()          # also clears selections
