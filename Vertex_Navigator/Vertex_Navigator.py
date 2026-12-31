# Enhanced QGIS Console Script - Vertex Points Generation with Navigation
# This script processes the active layer and provides navigation through generated points

from qgis.core import (QgsProject, QgsVectorLayer, QgsFeature, QgsGeometry,
                       QgsPointXY, QgsField, QgsFields, QgsWkbTypes, QgsRectangle)
from qgis.PyQt.QtCore import QVariant, Qt
from qgis.PyQt.QtWidgets import (QDockWidget, QWidget, QVBoxLayout, QHBoxLayout, QPushButton,
                                  QLabel, QTextEdit, QProgressBar, QMessageBox,
                                  QSpinBox, QCheckBox, QApplication, QAction)
from qgis.PyQt.QtGui import QFont, QIcon
import os


class VertexGeneratorDock(QDockWidget):
    def __init__(self, iface):
        super().__init__("Vertex Points Generator & Navigator")
        self.iface = iface
        # Allow docking to any area
        self.setAllowedAreas(Qt.AllDockWidgetAreas)
        self.setFloating(True)  # Start as floating

        # Enable features for better floating behavior
        self.setFeatures(QDockWidget.DockWidgetMovable |
                         QDockWidget.DockWidgetFloatable |
                         QDockWidget.DockWidgetClosable)

        # Initialize variables
        self.generated_points = []
        self.points_layer = None
        self.current_point_index = -1
        self.current_zoom_level = None
        self.visited_points = set()
        self.highlight_band = None
        self.highlight_timer = None

        # Create a container widget for layout
        self.container = QWidget()
        self.setWidget(self.container)

        # Now build UI on container
        layout = QVBoxLayout(self.container)

        # Title
        title = QLabel("Vertex Points Generator & Navigator")
        title.setFont(QFont("Arial", 14, QFont.Bold))
        title.setAlignment(Qt.AlignCenter)
        title.setStyleSheet("color: #2E86AB; margin: 10px;")
        layout.addWidget(title)

        # Generation Section
        gen_frame = QLabel("🔧 Point Generation")
        gen_frame.setFont(QFont("Arial", 12, QFont.Bold))
        gen_frame.setStyleSheet(
            "background-color: #E8F4FD; padding: 5px; border-radius: 3px;")
        layout.addWidget(gen_frame)

        # Generate button
        self.btn_generate = QPushButton("🔧 Generate Vertex Points")
        self.btn_generate.setStyleSheet("""
            QPushButton {
                background-color: #4CAF50;
                color: white;
                border: none;
                padding: 10px;
                border-radius: 5px;
                font-weight: bold;
            }
            QPushButton:hover {
                background-color: #45a049;
            }
        """)
        self.btn_generate.clicked.connect(self.generate_points)
        layout.addWidget(self.btn_generate)

        # Progress bar
        self.progress_bar = QProgressBar()
        self.progress_bar.setVisible(False)
        layout.addWidget(self.progress_bar)

        # Navigation Section
        nav_frame = QLabel("🧭 Point Navigation")
        nav_frame.setFont(QFont("Arial", 12, QFont.Bold))
        nav_frame.setStyleSheet(
            "background-color: #FFF2E8; padding: 5px; border-radius: 3px;")
        layout.addWidget(nav_frame)

        # Point counter and navigation
        nav_layout = QHBoxLayout()

        self.lbl_current = QLabel("Point: 0 / 0")
        self.lbl_current.setFont(QFont("Arial", 10, QFont.Bold))
        nav_layout.addWidget(self.lbl_current)

        nav_layout.addStretch()

        # Navigation buttons
        self.btn_first = QPushButton("⏮️ First")
        self.btn_prev = QPushButton("⬅️ Previous")
        self.btn_next = QPushButton("➡️ Next")
        self.btn_last = QPushButton("⏭️ Last")

        # Style navigation buttons
        nav_style = """
            QPushButton {
                background-color: #2196F3;
                color: white;
                border: none;
                padding: 8px 12px;
                border-radius: 3px;
                font-weight: bold;
            }
            QPushButton:hover {
                background-color: #1976D2;
            }
            QPushButton:disabled {
                background-color: #CCCCCC;
                color: #666666;
            }
        """

        for btn in [self.btn_first, self.btn_prev, self.btn_next, self.btn_last]:
            btn.setStyleSheet(nav_style)
            btn.setEnabled(False)
            nav_layout.addWidget(btn)

        # Connect navigation buttons
        self.btn_first.clicked.connect(lambda: self.go_to_point(0))
        self.btn_prev.clicked.connect(self.go_to_previous)
        self.btn_next.clicked.connect(self.go_to_next)
        self.btn_last.clicked.connect(
            lambda: self.go_to_point(len(self.generated_points) - 1))

        layout.addLayout(nav_layout)

        # Point jump and utility buttons
        jump_layout = QHBoxLayout()
        jump_layout.addWidget(QLabel("Go to point:"))
        self.spin_point = QSpinBox()
        self.spin_point.setMinimum(1)
        self.spin_point.setEnabled(False)
        self.spin_point.valueChanged.connect(lambda v: self.go_to_point(v - 1))
        jump_layout.addWidget(self.spin_point)

        self.btn_zoom_current = QPushButton("🔍 Zoom to Current")
        self.btn_zoom_current.setEnabled(False)
        self.btn_zoom_current.clicked.connect(self.zoom_to_current_point)
        jump_layout.addWidget(self.btn_zoom_current)

        # Add Clear Highlights button
        self.btn_clear_highlights = QPushButton("🧹 Clear Highlights")
        self.btn_clear_highlights.setStyleSheet("""
            QPushButton {
                background-color: #FF9800;
                color: white;
                border: none;
                padding: 8px 12px;
                border-radius: 3px;
                font-weight: bold;
            }
            QPushButton:hover {
                background-color: #F57C00;
            }
        """)
        self.btn_clear_highlights.clicked.connect(self.clear_highlights)
        jump_layout.addWidget(self.btn_clear_highlights)

        # Add Check for Edits button
        self.btn_check_edits = QPushButton("🔍 Check for Edits")
        self.btn_check_edits.setStyleSheet("""
            QPushButton {
                background-color: #9C27B0;
                color: white;
                border: none;
                padding: 8px 12px;
                border-radius: 3px;
                font-weight: bold;
            }
            QPushButton:hover {
                background-color: #7B1FA2;
            }
        """)
        self.btn_check_edits.clicked.connect(self.check_for_edited_points)
        jump_layout.addWidget(self.btn_check_edits)

        jump_layout.addStretch()
        layout.addLayout(jump_layout)

        # Options
        options_layout = QHBoxLayout()
        self.check_auto_zoom = QCheckBox("Auto-zoom to points")
        self.check_auto_zoom.setChecked(True)
        options_layout.addWidget(self.check_auto_zoom)

        self.check_select_point = QCheckBox("Select point when navigating")
        self.check_select_point.setChecked(True)
        options_layout.addWidget(self.check_select_point)

        layout.addLayout(options_layout)

        # Log area
        layout.addWidget(QLabel("📋 Log:"))
        self.log_text = QTextEdit()
        self.log_text.setMaximumHeight(100)
        self.log_text.setStyleSheet(
            "background-color: #F5F5F5; border: 1px solid #CCCCCC;")
        layout.addWidget(self.log_text)

        # Control buttons
        control_layout = QHBoxLayout()

        # Minimize button
        self.btn_minimize = QPushButton("🗕 Minimize")
        self.btn_minimize.setStyleSheet("""
            QPushButton {
                background-color: #FFC107;
                color: black;
                border: none;
                padding: 8px;
                border-radius: 3px;
                font-weight: bold;
            }
            QPushButton:hover {
                background-color: #FFB300;
            }
        """)
        self.btn_minimize.clicked.connect(self.showMinimized)
        control_layout.addWidget(self.btn_minimize)

        # Hide button
        self.btn_hide = QPushButton("👁️ Hide")
        self.btn_hide.setStyleSheet("""
            QPushButton {
                background-color: #9E9E9E;
                color: white;
                border: none;
                padding: 8px;
                border-radius: 3px;
                font-weight: bold;
            }
            QPushButton:hover {
                background-color: #757575;
            }
        """)
        self.btn_hide.clicked.connect(self.hide)
        control_layout.addWidget(self.btn_hide)

        # Close button
        self.btn_close = QPushButton("❌ Close")
        self.btn_close.setStyleSheet("""
            QPushButton {
                background-color: #F44336;
                color: white;
                border: none;
                padding: 8px;
                border-radius: 3px;
                font-weight: bold;
            }
            QPushButton:hover {
                background-color: #D32F2F;
            }
        """)
        self.btn_close.clicked.connect(self.close)
        control_layout.addWidget(self.btn_close)

        layout.addLayout(control_layout)
        self.setLayout(layout)

    def center_on_screen(self):
        """Center the dialog on the primary screen"""
        # Get primary screen geometry
        primary_screen = QApplication.primaryScreen()
        screen_geometry = primary_screen.geometry()

        # Calculate center position
        x = (screen_geometry.width() - self.width()) // 2
        y = (screen_geometry.height() - self.height()) // 2

        # Move dialog to center of primary screen
        self.move(x, y)

    def moveEvent(self, event):
        """Override move event - allow free movement across all monitors"""
        # Remove the screen bounds constraint to allow movement to secondary monitors
        # Just call the parent move event without any restrictions
        super().moveEvent(event)

    def log_message(self, message):
        """Add message to log"""
        self.log_text.append(message)
        self.log_text.verticalScrollBar().setValue(
            self.log_text.verticalScrollBar().maximum())

    def get_unique_vertices(self, vertices, tolerance=0.001, keep_endpoints=True):
        """Remove duplicate vertices but always keep start and end points"""
        if len(vertices) <= 2:
            return vertices, list(range(len(vertices)))

        unique_vertices = []
        unique_indices = []

        for i, vertex in enumerate(vertices):
            is_duplicate = False

            # Always keep first and last vertex (endpoints)
            if keep_endpoints and (i == 0 or i == len(vertices) - 1):
                unique_vertices.append(vertex)
                unique_indices.append(i)
                continue

            # Check for duplicates among already added vertices
            for existing_vertex in unique_vertices:
                if (abs(vertex.x() - existing_vertex.x()) < tolerance and
                        abs(vertex.y() - existing_vertex.y()) < tolerance):
                    is_duplicate = True
                    break

            if not is_duplicate:
                unique_vertices.append(vertex)
                unique_indices.append(i)

        return unique_vertices, unique_indices

    def generate_points(self):
        """Generate points at vertices of the active line layer"""
        try:
            self.log_text.clear()
            self.clear_highlights()  # Clear any existing highlights
            self.log_message("🚀 Starting vertex points generation...")

            # Get active layer
            input_layer = self.iface.activeLayer()

            if not input_layer:
                QMessageBox.warning(
                    self, "Warning", "No active layer found! Please select a line layer.")
                return

            if not input_layer.isValid():
                QMessageBox.warning(
                    self, "Warning", "Active layer is not valid!")
                return

            if input_layer.geometryType() != QgsWkbTypes.LineGeometry:
                QMessageBox.warning(
                    self, "Warning", "Active layer is not a line layer!")
                return

            self.log_message(f"✅ Processing layer: {input_layer.name()}")
            self.log_message(f"📊 Feature count: {input_layer.featureCount()}")

            # Setup progress
            self.progress_bar.setVisible(True)
            self.progress_bar.setRange(0, input_layer.featureCount())

            # Clear previous results
            self.generated_points = []

            # Global vertices tracking
            global_vertices = set()

            # Create output layer
            layer_name = f"{input_layer.name()}_vertices"
            crs = input_layer.crs().authid()
            uri = f"Point?crs={crs}"

            self.points_layer = QgsVectorLayer(uri, layer_name, "memory")

            # Define fields
            fields = QgsFields()
            fields.append(QgsField("point_id", QVariant.Int))
            fields.append(QgsField("line_fid", QVariant.Int))
            fields.append(QgsField("vertex_id", QVariant.Int))
            fields.append(QgsField("x_coord", QVariant.Double))
            fields.append(QgsField("y_coord", QVariant.Double))
            # For tracking visited status
            fields.append(QgsField("status", QVariant.String))
            fields.append(QgsField("orig_x", QVariant.Double))  # Original X
            fields.append(QgsField("orig_y", QVariant.Double))  # Original Y

            # Add original fields
            for field in input_layer.fields():
                if field.name() not in ['point_id', 'line_fid', 'vertex_id', 'x_coord', 'y_coord', 'status', 'orig_x', 'orig_y']:
                    fields.append(field)

            self.points_layer.dataProvider().addAttributes(fields)
            self.points_layer.updateFields()
            self.points_layer.startEditing()

            # Process features
            total_points = 0

            for feature_num, feature in enumerate(input_layer.getFeatures()):
                geometry = feature.geometry()

                if geometry.isMultipart():
                    for part_num, part in enumerate(geometry.parts()):
                        all_vertices = list(part.vertices())
                        unique_vertices, unique_indices = self.get_unique_vertices(
                            all_vertices)
                        for vertex_id, vertex in enumerate(unique_vertices):
                            coord_key = (round(vertex.x(), 6),
                                         round(vertex.y(), 6))
                            if coord_key not in global_vertices:
                                global_vertices.add(coord_key)
                                original_vertex_id = unique_indices[vertex_id]
                                point_feature = self.create_point_feature(
                                    vertex, feature, original_vertex_id, total_points + 1)
                                self.points_layer.addFeature(point_feature)
                                self.generated_points.append(point_feature)
                                total_points += 1
                else:
                    all_vertices = list(geometry.constGet().vertices())
                    unique_vertices, unique_indices = self.get_unique_vertices(
                        all_vertices)
                    for vertex_id, vertex in enumerate(unique_vertices):
                        coord_key = (round(vertex.x(), 6),
                                     round(vertex.y(), 6))
                        if coord_key not in global_vertices:
                            global_vertices.add(coord_key)
                            original_vertex_id = unique_indices[vertex_id]
                            point_feature = self.create_point_feature(
                                vertex, feature, original_vertex_id, total_points + 1)
                            self.points_layer.addFeature(point_feature)
                            self.generated_points.append(point_feature)
                            total_points += 1

                self.progress_bar.setValue(feature_num + 1)

                if (feature_num + 1) % 10 == 0:
                    self.log_message(
                        f"⏳ Processed {feature_num + 1} features...")

            # Finalize
            self.points_layer.commitChanges()
            QgsProject.instance().addMapLayer(self.points_layer)

            self.progress_bar.setVisible(False)

            # Enable navigation
            self.setup_navigation()

            # Auto-zoom to first point
            if self.generated_points:
                first_point = self.generated_points[0]
                point_geom = first_point.geometry()
                if point_geom and not point_geom.isEmpty():
                    self.zoom_to_point(point_geom.asPoint(),
                                       remember_zoom=True)
                    self.log_message("🔍 Auto-zoomed to first point")

            self.log_message(
                f"✅ SUCCESS! Generated {total_points} vertex points")
            self.log_message(f"🗺️ Output layer: '{layer_name}' added to map")
            self.log_message("🧭 Use navigation buttons to explore points")

        except Exception as e:
            self.log_message(f"❌ Error: {str(e)}")
            QMessageBox.critical(
                self, "Error", f"An error occurred:\n{str(e)}")
            self.progress_bar.setVisible(False)

    def create_point_feature(self, vertex, original_feature, vertex_id, point_id):
        """Create a point feature from a vertex"""
        point_feature = QgsFeature(self.points_layer.fields())

        # Set geometry
        point_geom = QgsGeometry.fromPointXY(
            QgsPointXY(vertex.x(), vertex.y()))
        point_feature.setGeometry(point_geom)

        # Set new attributes
        point_feature.setAttribute('point_id', point_id)
        point_feature.setAttribute('line_fid', original_feature.id())
        point_feature.setAttribute('vertex_id', vertex_id)
        point_feature.setAttribute('x_coord', vertex.x())
        point_feature.setAttribute('y_coord', vertex.y())
        point_feature.setAttribute('status', 'unvisited')  # Initial status
        # Store original coordinates for edit detection
        point_feature.setAttribute('orig_x', vertex.x())
        point_feature.setAttribute('orig_y', vertex.y())

        # Copy original attributes
        for field in original_feature.fields():
            field_name = field.name()
            if field_name in point_feature.fields().names():
                if field_name not in ['point_id', 'line_fid', 'vertex_id', 'x_coord', 'y_coord', 'status', 'orig_x', 'orig_y']:
                    point_feature.setAttribute(
                        field_name, original_feature.attribute(field_name))

        return point_feature

    def setup_navigation(self):
        """Setup navigation controls after points are generated"""
        if not self.generated_points:
            return

        # Enable navigation controls
        for btn in [self.btn_first, self.btn_prev, self.btn_next, self.btn_last, self.btn_zoom_current]:
            btn.setEnabled(True)

        self.spin_point.setEnabled(True)
        self.spin_point.setMaximum(len(self.generated_points))
        self.spin_point.setValue(1)

        # Setup first point
        self.current_point_index = 0
        self.update_navigation_state()

        # Set first point as current
        if self.generated_points:
            current_point = self.generated_points[0]
            current_point_id = current_point.attribute('point_id')
            for feat in self.points_layer.getFeatures():
                if feat.attribute('point_id') == current_point_id:
                    self.points_layer.startEditing()
                    self.points_layer.changeAttributeValue(feat.id(),
                                                           self.points_layer.fields().indexOf('status'), 'current')
                    self.points_layer.commitChanges()
                    break

            # Update colors
            self.update_point_colors()

            # Log first point
            point_id = current_point.attribute('point_id')
            line_id = current_point.attribute('line_fid')
            vertex_id = current_point.attribute('vertex_id')
            self.log_message(
                f"🎯 Starting at Point 1: ID={point_id}, Line={line_id}, Vertex={vertex_id}")

    def update_navigation_state(self):
        """Update navigation button states and labels"""
        if not self.generated_points:
            return

        total = len(self.generated_points)
        current = self.current_point_index + 1

        self.lbl_current.setText(f"Point: {current} / {total}")

        # Update button states
        self.btn_first.setEnabled(self.current_point_index > 0)
        self.btn_prev.setEnabled(self.current_point_index > 0)
        self.btn_next.setEnabled(self.current_point_index < total - 1)
        self.btn_last.setEnabled(self.current_point_index < total - 1)

    def go_to_point(self, index):
        """Navigate to specific point"""
        if not self.generated_points or index < 0 or index >= len(self.generated_points):
            return

        # Mark previous point as visited
        if hasattr(self, 'current_point_index') and self.current_point_index >= 0:
            prev_point_id = self.generated_points[self.current_point_index].attribute(
                'point_id')
            self.visited_points.add(prev_point_id)

            # Update previous point status in layer
            for feat in self.points_layer.getFeatures():
                if feat.attribute('point_id') == prev_point_id:
                    self.points_layer.startEditing()
                    self.points_layer.changeAttributeValue(feat.id(),
                                                           self.points_layer.fields().indexOf('status'), 'visited')
                    self.points_layer.commitChanges()
                    break

        self.current_point_index = index
        current_point = self.generated_points[index]

        # Update current point status in layer
        current_point_id = current_point.attribute('point_id')
        for feat in self.points_layer.getFeatures():
            if feat.attribute('point_id') == current_point_id:
                self.points_layer.startEditing()
                self.points_layer.changeAttributeValue(feat.id(),
                                                       self.points_layer.fields().indexOf('status'), 'current')
                self.points_layer.commitChanges()
                break

        # Check for edited points automatically
        self.check_for_edited_points()

        # Update colors
        self.update_point_colors()

        # Update spin box without triggering signal
        self.spin_point.blockSignals(True)
        self.spin_point.setValue(index + 1)
        self.spin_point.blockSignals(False)

        # Get point geometry
        point_geom = current_point.geometry()
        if point_geom and not point_geom.isEmpty():
            point = point_geom.asPoint()

            # Clear any existing selection
            if self.points_layer:
                self.points_layer.selectByIds([])

            # Zoom to point (will maintain zoom level after first time)
            if self.check_auto_zoom.isChecked():
                self.zoom_to_point(point, remember_zoom=False)

            # Log navigation
            point_id = current_point.attribute('point_id')
            line_id = current_point.attribute('line_fid')
            vertex_id = current_point.attribute('vertex_id')
            visited_status = "✅ VISITED" if point_id in self.visited_points else "🎯 NEW"
            self.log_message(
                f"🗺️ Point {index + 1}: ID={point_id}, Line={line_id}, Vertex={vertex_id} - {visited_status}")

        self.update_navigation_state()

    def zoom_to_point(self, point, remember_zoom=True):
        """Zoom map to specific point while maintaining zoom level"""
        canvas = self.iface.mapCanvas()

        if self.current_zoom_level is None or remember_zoom:
            # First time or user wants to set new zoom level
            buffer = 2  # Smaller buffer for closer zoom
            rect = QgsRectangle(
                point.x() - buffer, point.y() - buffer,
                point.x() + buffer, point.y() + buffer
            )
            canvas.setExtent(rect)
            # Remember this zoom level
            self.current_zoom_level = canvas.scale()
        else:
            # Maintain current zoom level, just center on point
            current_extent = canvas.extent()
            width = current_extent.width()
            height = current_extent.height()

            # Center on point with same zoom level
            new_rect = QgsRectangle(
                point.x() - width/2, point.y() - height/2,
                point.x() + width/2, point.y() + height/2
            )
            canvas.setExtent(new_rect)

        canvas.refresh()

        # Flash/highlight the point
        self.highlight_current_point(point)

    def highlight_current_point(self, point):
        """Highlight current point with a flash effect"""
        from qgis.gui import QgsRubberBand
        from qgis.core import QgsWkbTypes
        from qgis.PyQt.QtCore import QTimer
        from qgis.PyQt.QtGui import QColor

        # Clear any existing highlight first
        self.clear_highlights()

        # Create rubber band for highlighting
        canvas = self.iface.mapCanvas()
        self.highlight_band = QgsRubberBand(canvas, QgsWkbTypes.PointGeometry)
        # Yellow with transparency
        self.highlight_band.setColor(QColor(255, 255, 0, 200))
        self.highlight_band.setWidth(3)
        self.highlight_band.setIcon(QgsRubberBand.ICON_CIRCLE)
        self.highlight_band.setIconSize(25)

        # Add point to rubber band
        self.highlight_band.addPoint(point)

        # Store timer reference to prevent garbage collection
        self.highlight_timer = QTimer()
        self.highlight_timer.setSingleShot(True)
        self.highlight_timer.timeout.connect(self.clear_highlights)
        self.highlight_timer.start(3000)  # Remove after 3 seconds

    def clear_highlights(self):
        """Clear all highlight rubber bands"""
        if hasattr(self, 'highlight_band') and self.highlight_band:
            self.highlight_band.reset()
            self.highlight_band = None

        if hasattr(self, 'highlight_timer') and self.highlight_timer:
            self.highlight_timer.stop()
            self.highlight_timer = None

        # Refresh canvas to ensure removal
        self.iface.mapCanvas().refresh()

    def update_point_colors(self):
        """Update point colors based on visited/edited status"""
        if not self.points_layer:
            return

        from qgis.core import QgsRendererCategory, QgsCategorizedSymbolRenderer, QgsMarkerSymbol

        categories = []

        # Unvisited points (blue)
        unvisited_symbol = QgsMarkerSymbol.createSimple({
            'name': 'circle',
            'color': '#2196F3',  # Blue
            'size': '4',
            'outline_color': 'white',
            'outline_width': '0.5'
        })
        categories.append(QgsRendererCategory(
            'unvisited', unvisited_symbol, 'Unvisited'))

        # Visited points (green)
        visited_symbol = QgsMarkerSymbol.createSimple({
            'name': 'circle',
            'color': '#4CAF50',  # Green
            'size': '4',
            'outline_color': 'white',
            'outline_width': '0.5'
        })
        categories.append(QgsRendererCategory(
            'visited', visited_symbol, 'Visited'))

        # Edited points (orange)
        edited_symbol = QgsMarkerSymbol.createSimple({
            'name': 'circle',
            'color': '#FF9800',  # Orange
            'size': '5',
            'outline_color': 'red',
            'outline_width': '1'
        })
        categories.append(QgsRendererCategory(
            'edited', edited_symbol, 'Edited'))

        # Current point (red)
        current_symbol = QgsMarkerSymbol.createSimple({
            'name': 'circle',
            'color': '#F44336',  # Red
            'size': '6',
            'outline_color': 'yellow',
            'outline_width': '1'
        })
        categories.append(QgsRendererCategory(
            'current', current_symbol, 'Current'))

        renderer = QgsCategorizedSymbolRenderer('status', categories)
        self.points_layer.setRenderer(renderer)
        self.points_layer.triggerRepaint()

    def check_for_edited_points(self):
        """Check if any points have been edited (coordinates changed)"""
        if not self.points_layer:
            return
            
        self.points_layer.startEditing()
        edited_count = 0
        total_checked = 0
        
        for feature in self.points_layer.getFeatures():
            total_checked += 1
            current_geom = feature.geometry()
            if current_geom and not current_geom.isEmpty():
                current_point = current_geom.asPoint()
                orig_x = feature.attribute('orig_x')
                orig_y = feature.attribute('orig_y')
                current_status = feature.attribute('status')
                
                # Skip points without original coordinates
                if orig_x is None or orig_y is None:
                    continue
                
                # Check if coordinates changed (with small tolerance for floating point)
                tolerance = 0.0001
                x_diff = abs(current_point.x() - orig_x)
                y_diff = abs(current_point.y() - orig_y)
                
                if x_diff > tolerance or y_diff > tolerance:
                    # Only change to 'edited' if it's not currently 'current'
                    if current_status != 'current':
                        self.points_layer.changeAttributeValue(feature.id(), 
                            self.points_layer.fields().indexOf('status'), 'edited')
                        edited_count += 1
        
        self.points_layer.commitChanges()
        self.update_point_colors()
        
        # Log the result
        if edited_count > 0:
            self.log_message(f"🔍 Found {edited_count} edited points - updated colors")
        else:
            self.log_message("🔍 No edited points found")

    def zoom_to_current_point(self):
        """Zoom to the current point and allow user to set new zoom level"""
        if self.generated_points and 0 <= self.current_point_index < len(self.generated_points):
            current_point = self.generated_points[self.current_point_index]
            point_geom = current_point.geometry()
            if point_geom and not point_geom.isEmpty():
                # Allow user to set new zoom level
                self.zoom_to_point(point_geom.asPoint(), remember_zoom=True)
                self.log_message(
                    "🔍 Zoom level updated - next navigation will use this zoom level")

    def go_to_next(self):
        """Go to next point"""
        if self.current_point_index < len(self.generated_points) - 1:
            self.go_to_point(self.current_point_index + 1)

    def go_to_previous(self):
        """Go to previous point"""
        if self.current_point_index > 0:
            self.go_to_point(self.current_point_index - 1)

    def closeEvent(self, event):
        """Handle dialog closing - hide instead of close, clean up highlights"""
        self.clear_highlights()
        self.hide()  # Hide instead of closing
        event.ignore()  # Ignore the close event


class VertexNavigatorPlugin:
    def __init__(self, iface):
        self.iface = iface
        self.action = None
        self.dock = None

    def initGui(self):
        icon_path = os.path.join(os.path.dirname(__file__), 'icon.png')
        self.action = QAction(
            QIcon(icon_path), "Vertex Navigator", self.iface.mainWindow())
        self.action.triggered.connect(self.run)
        self.iface.addPluginToMenu("&Vertex Navigator", self.action)
        self.iface.addToolBarIcon(self.action)

    def unload(self):
        self.iface.removePluginMenu("&Vertex Navigator", self.action)
        self.iface.removeToolBarIcon(self.action)
        if self.dock:
            self.iface.removeDockWidget(self.dock)

    def run(self):
        if not self.dock:
            self.dock = VertexGeneratorDock(self.iface)
            # Set initial position but don't constrain it
            self.dock.resize(400, 600)  # Set a reasonable size
            self.iface.addDockWidget(Qt.RightDockWidgetArea, self.dock)

        # Make it floating and movable to any monitor
        self.dock.setFloating(True)
        self.dock.show()
        self.dock.raise_()
        self.dock.activateWindow()


# Function to launch the dialog (for direct script usage in QGIS console)
def launch_vertex_generator():
    """Launch the vertex generator dialog"""
    global vertex_dialog

    # Check if iface is available (running in QGIS)
    try:
        # Check if dialog already exists
        if 'vertex_dialog' in globals() and vertex_dialog is not None:
            # Show existing dialog
            vertex_dialog.show()
            vertex_dialog.raise_()  # Bring to front
            vertex_dialog.activateWindow()  # Make it active
        else:
            # Create new dialog - only if iface is available
            vertex_dialog = VertexGeneratorDock(iface)
            vertex_dialog.show()

        return vertex_dialog
    except NameError:
        # iface not available - this is normal during plugin loading
        print("Note: launch_vertex_generator() requires QGIS interface (iface) to be available")
        return None


# Only execute if running directly in QGIS console (not during plugin import)
if __name__ == "__main__" or ('iface' in globals() and iface is not None):
    try:
        print("🚀 ENHANCED VERTEX POINTS GENERATOR")
        print("=" * 50)
        print("Launching dialog with generation and navigation features...")
        launch_vertex_generator()
    except NameError:
        # This is expected during plugin loading
        pass