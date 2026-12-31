"""Toggle Layer Visibility v1.1
Press once  -> show ONLY the selected layer(s) / group(s) (or the active layer); everything else is hidden.
Press again -> restore exactly what was visible before.
Works with layers inside (nested) groups, with whole groups selected in the Layers panel, and with GDB layers.
"""
import os
from qgis.PyQt.QtGui import QIcon
from qgis.PyQt.QtWidgets import QAction, QMessageBox
from qgis.core import QgsProject, QgsLayerTree


def _gkey(group):
    names, n = [], group
    while n is not None and n.parent() is not None:
        names.append(n.name())
        n = n.parent()
    return "group:" + "/".join(reversed(names))


class ToggleLayerVisibilityPlugin:
    def __init__(self, iface):
        self.iface = iface
        self.action = None
        self.saved = None            # {key: bool} taken before we isolated
        self.last_keep = set()
        QgsProject.instance().cleared.connect(self._forget)

    def _forget(self):
        self.saved = None

    def initGui(self):
        icon_path = os.path.join(os.path.dirname(__file__), 'icon.png')
        self.action = QAction(QIcon(icon_path), "Toggle Layer Visibility", self.iface.mainWindow())
        self.action.triggered.connect(self.toggle_visibility)
        self.iface.addToolBarIcon(self.action)
        self.iface.addPluginToMenu("&Layer Visibility", self.action)

    def unload(self):
        try:
            QgsProject.instance().cleared.disconnect(self._forget)
        except Exception:
            pass
        self.iface.removeToolBarIcon(self.action)
        self.iface.removePluginMenu("&Layer Visibility", self.action)

    # ---- helpers ------------------------------------------------------------------------------
    def _keep_ids(self, root):
        """Layer ids to keep: selected layers, every layer under selected groups, else the active layer."""
        keep = set()
        view = self.iface.layerTreeView()
        nodes = list(view.selectedNodes()) if view else []
        cur = view.currentNode() if view else None
        if cur is not None and cur not in nodes:
            nodes.append(cur) if not nodes else None
        for n in nodes:
            if QgsLayerTree.isLayer(n):
                keep.add(n.layerId())
            elif QgsLayerTree.isGroup(n):
                keep.update(l.layerId() for l in n.findLayers())
        if not keep:
            lyr = self.iface.activeLayer()
            if lyr is not None:
                keep.add(lyr.id())
        return keep

    def _snapshot(self, root):
        snap = {l.layerId(): l.itemVisibilityChecked() for l in root.findLayers()}
        snap.update({_gkey(g): g.itemVisibilityChecked() for g in root.findGroups()})
        return snap

    def _restore(self, root, snap):
        for g in root.findGroups():            # groups first, then layers (layer state is independent)
            g.setItemVisibilityChecked(snap.get(_gkey(g), True))
        for l in root.findLayers():
            l.setItemVisibilityChecked(snap.get(l.layerId(), True))

    # ---- action -------------------------------------------------------------------------------
    def toggle_visibility(self):
        root = QgsProject.instance().layerTreeRoot()
        keep = self._keep_ids(root)
        if self.saved is not None:
            if keep and keep != self.last_keep:   # a different selection: isolate that one instead
                self.last_keep = keep
                self._isolate(root, keep)
                return
            self._restore(root, self.saved)       # same selection again: bring everything back
            self.saved = None
            self.iface.messageBar().pushInfo("Toggle Layer Visibility", "Previous visibility restored")
            return

        if not keep:
            QMessageBox.warning(self.iface.mainWindow(), "Nothing selected",
                                "Select a layer or a group in the Layers panel first.")
            return

        self.saved = self._snapshot(root)
        self.last_keep = keep
        self._isolate(root, keep)

    def _isolate(self, root, keep):
        for l in root.findLayers():
            l.setItemVisibilityChecked(l.layerId() in keep)
        for g in root.findGroups():            # a group stays on only if it holds a kept layer
            g.setItemVisibilityChecked(any(l.layerId() in keep for l in g.findLayers()))
        self.iface.messageBar().pushInfo(
            "Toggle Layer Visibility", "Showing only %d layer(s) - press again to restore" % len(keep))
