import os

from qgis.PyQt.QtWidgets import (
    QAction, QMessageBox, QDialog, QVBoxLayout, QHBoxLayout,
    QLabel, QComboBox, QTableWidget, QTableWidgetItem,
    QHeaderView, QDialogButtonBox, QAbstractItemView, QSizePolicy,
    QPushButton, QApplication,
)
from qgis.PyQt.QtGui import QIcon
from qgis.core import (
    QgsDistanceArea,
    QgsProject,
    QgsUnitTypes,
    QgsVectorLayer,
    QgsWkbTypes,
)

_NO_GROUP = "(None — totals only)"


class MeasurementPlugin:
    def __init__(self, iface):
        self.iface = iface
        self.action = None

    def initGui(self):
        icon_path = os.path.join(os.path.dirname(__file__), "icon.svg")
        self.action = QAction(
            QIcon(icon_path), "Measure Active Layer", self.iface.mainWindow()
        )
        self.action.triggered.connect(self.measure_active_layer)
        self.iface.addPluginToMenu("&Layer Measurement", self.action)
        self.iface.addToolBarIcon(self.action)

    def unload(self):
        if self.action is not None:
            self.iface.removePluginMenu("&Layer Measurement", self.action)
            self.iface.removeToolBarIcon(self.action)

    def measure_active_layer(self):
        layer = self.iface.activeLayer()
        if not isinstance(layer, QgsVectorLayer) or not layer.isValid():
            QMessageBox.information(
                self.iface.mainWindow(), "No Active Layer",
                "Select a valid vector layer first."
            )
            return

        geometry_type = QgsWkbTypes.geometryType(layer.wkbType())
        if geometry_type not in (QgsWkbTypes.LineGeometry, QgsWkbTypes.PolygonGeometry):
            QMessageBox.information(
                self.iface.mainWindow(), "Unsupported Geometry",
                "The active layer must contain line or polygon features."
            )
            return

        # Try to auto-detect categorized field
        auto_field = None
        renderer = layer.renderer()
        if renderer is not None and hasattr(renderer, 'classAttribute'):
            auto_field = renderer.classAttribute() or None

        # All field names for the picker
        field_names = [f.name() for f in layer.fields()]

        picker = FieldPickerDialog(
            parent=self.iface.mainWindow(),
            layer_name=layer.name(),
            field_names=field_names,
            suggested=auto_field,
        )
        if picker.exec() != QDialog.DialogCode.Accepted:
            return

        chosen_field = picker.chosen_field()  # None means no grouping

        # --- Measurement ---
        project = QgsProject.instance()
        measure = QgsDistanceArea()
        measure.setSourceCrs(layer.crs(), project.transformContext())
        ellipsoid = project.ellipsoid()
        if ellipsoid and ellipsoid.upper() != "NONE":
            measure.setEllipsoid(ellipsoid)
        elif layer.crs().isGeographic():
            measure.setEllipsoid("WGS84")

        is_line = geometry_type == QgsWkbTypes.LineGeometry

        def geom_meters(feature):
            geom = feature.geometry()
            if geom is None or geom.isNull() or geom.isEmpty():
                return None
            if is_line:
                return measure.convertLengthMeasurement(
                    measure.measureLength(geom), QgsUnitTypes.DistanceUnit.Meters
                )
            return measure.convertAreaMeasurement(
                measure.measureArea(geom), QgsUnitTypes.AreaUnit.SquareMeters
            )

        selected_ids = set(layer.selectedFeatureIds())
        has_selection = bool(selected_ids)

        total_all = 0.0
        measured_all = 0
        feature_count = 0
        total_sel = 0.0
        measured_sel = 0
        cat_data = {}  # str(val) -> [total_m, total_count, measured_count]

        for feature in layer.getFeatures():
            feature_count += 1
            val_m = geom_meters(feature)

            if chosen_field is not None:
                raw = feature[chosen_field]
                cat_key = str(raw) if raw is not None else "(no value)"
                if cat_key not in cat_data:
                    cat_data[cat_key] = [0.0, 0, 0]
                cat_data[cat_key][1] += 1

            if val_m is None:
                continue

            total_all += val_m
            measured_all += 1

            if chosen_field is not None:
                cat_data[cat_key][0] += val_m
                cat_data[cat_key][2] += 1

            if feature.id() in selected_ids:
                total_sel += val_m
                measured_sel += 1

        dlg = MeasurementDialog(
            parent=self.iface.mainWindow(),
            layer_name=layer.name(),
            is_line=is_line,
            total_all=total_all,
            measured_all=measured_all,
            feature_count=feature_count,
            total_sel=total_sel if has_selection else None,
            measured_sel=measured_sel if has_selection else None,
            sel_count=len(selected_ids) if has_selection else None,
            cat_field=chosen_field,
            cat_data=cat_data,
        )
        dlg.exec()


class FieldPickerDialog(QDialog):
    def __init__(self, parent, layer_name, field_names, suggested):
        super().__init__(parent)
        self.setWindowTitle("Layer Measurement")
        self.setMinimumWidth(350)

        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("<b>Layer:</b> {}".format(layer_name)))
        layout.addWidget(QLabel("Group breakdown by field:"))

        self._combo = QComboBox()
        self._combo.addItem(_NO_GROUP)
        for name in field_names:
            self._combo.addItem(name)

        # Pre-select suggested field
        if suggested and suggested in field_names:
            idx = self._combo.findText(suggested)
            if idx >= 0:
                self._combo.setCurrentIndex(idx)

        layout.addWidget(self._combo)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def chosen_field(self):
        text = self._combo.currentText()
        return None if text == _NO_GROUP else text


class MeasurementDialog(QDialog):
    def __init__(self, parent, layer_name, is_line,
                 total_all, measured_all, feature_count,
                 total_sel, measured_sel, sel_count,
                 cat_field, cat_data):
        super().__init__(parent)
        self.setWindowTitle("Layer Measurement — {}".format(layer_name))
        self.setMinimumWidth(750)
        self.is_line = is_line
        self._layer_name = layer_name
        self._cat_field = cat_field

        layout = QVBoxLayout(self)
        layout.setSpacing(10)

        layout.addWidget(QLabel("<b>Layer:</b> {}".format(layer_name)))

        # Summary table
        layout.addWidget(QLabel("<b>Summary</b>"))
        has_sel = total_sel is not None
        self._summary_rows = [("Entire Layer", total_all, measured_all, feature_count)]
        if has_sel:
            self._summary_rows.append(("Selection", total_sel, measured_sel, sel_count))
        else:
            self._summary_rows.append(("Selection", None, None, None))
        layout.addWidget(self._make_table(self._summary_rows, ["Scope", "Features"]))

        # Category breakdown
        self._cat_rows = []
        if cat_field and cat_data:
            layout.addWidget(QLabel("<b>Breakdown by field: '{}'</b>".format(cat_field)))
            def sort_key(k):
                try:
                    return (0, float(k))
                except (ValueError, TypeError):
                    return (1, str(k))
            for key in sorted(cat_data.keys(), key=sort_key):
                total_m, total_count, measured_count = cat_data[key]
                self._cat_rows.append((key, "{}/{}".format(measured_count, total_count),
                                       total_m))
            layout.addWidget(self._make_cat_table(self._cat_rows))

        # Buttons row
        btn_layout = QHBoxLayout()
        copy_btn = QPushButton("Copy to Clipboard")
        copy_btn.clicked.connect(self._copy_to_clipboard)
        btn_layout.addWidget(copy_btn)
        btn_layout.addStretch()
        close_box = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        close_box.rejected.connect(self.reject)
        btn_layout.addWidget(close_box)
        layout.addLayout(btn_layout)

    def _copy_to_clipboard(self):
        QApplication.clipboard().setText(self._build_tsv())

    def _build_tsv(self):
        unit_cols = self._unit_columns()
        unit_names = [u[0] for u in unit_cols]
        lines = []

        lines.append("Layer:\t{}".format(self._layer_name))
        lines.append("")

        # Summary
        lines.append("\t".join(["Scope", "Features"] + unit_names))
        for label, total_m, measured, count in self._summary_rows:
            if total_m is None:
                lines.append("\t".join([label, "(no selection)"] + ["—"] * len(unit_cols)))
            else:
                vals = ["{:,.4f}".format(total_m * f) for _, f in unit_cols]
                lines.append("\t".join([label, "{}/{}".format(measured, count)] + vals))

        # Category breakdown
        if self._cat_rows:
            lines.append("")
            lines.append("Breakdown by field: {}".format(self._cat_field))
            lines.append("\t".join(["Category", "Features"] + unit_names))
            for label, feat_str, total_m in self._cat_rows:
                vals = ["{:,.4f}".format(total_m * f) for _, f in unit_cols]
                lines.append("\t".join([str(label), feat_str] + vals))

        return "\n".join(lines)

    def _unit_columns(self):
        if self.is_line:
            return [("Km", 1/1000), ("Miles", 1/1609.344),
                    ("Feet", 1/0.3048), ("Meters", 1.0)]
        return [("Sq km", 1/1_000_000), ("Sq miles", 1/2_589_988.110336),
                ("Hectares", 1/10_000), ("Sq meters", 1.0)]

    def _make_table(self, rows, fixed_headers):
        unit_cols = self._unit_columns()
        headers = fixed_headers + [u[0] for u in unit_cols]
        table = QTableWidget(len(rows), len(headers))
        table.setHorizontalHeaderLabels(headers)
        table.verticalHeader().setVisible(False)
        table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        table.setAlternatingRowColors(True)
        table.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)

        for r, row in enumerate(rows):
            label, total_m, measured, count = row
            table.setItem(r, 0, QTableWidgetItem(str(label)))
            if total_m is None:
                table.setItem(r, 1, QTableWidgetItem("(no selection)"))
                for c in range(len(unit_cols)):
                    table.setItem(r, 2 + c, QTableWidgetItem("—"))
            else:
                table.setItem(r, 1, QTableWidgetItem("{}/{}".format(measured, count)))
                for c, (_, factor) in enumerate(unit_cols):
                    table.setItem(r, 2 + c,
                                  QTableWidgetItem("{:,.4f}".format(total_m * factor)))

        table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        table.horizontalHeader().setStretchLastSection(True)
        row_h = table.rowHeight(0) if table.rowCount() else 24
        table.setFixedHeight(
            table.horizontalHeader().height() + row_h * len(rows) + 4
        )
        return table

    def _make_cat_table(self, cat_rows):
        unit_cols = self._unit_columns()
        headers = ["Category", "Features"] + [u[0] for u in unit_cols]
        table = QTableWidget(len(cat_rows), len(headers))
        table.setHorizontalHeaderLabels(headers)
        table.verticalHeader().setVisible(False)
        table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        table.setAlternatingRowColors(True)
        table.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)

        for r, (label, feat_str, total_m) in enumerate(cat_rows):
            table.setItem(r, 0, QTableWidgetItem(str(label)))
            table.setItem(r, 1, QTableWidgetItem(feat_str))
            for c, (_, factor) in enumerate(unit_cols):
                table.setItem(r, 2 + c,
                              QTableWidgetItem("{:,.4f}".format(total_m * factor)))

        table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        table.horizontalHeader().setStretchLastSection(True)
        return table
