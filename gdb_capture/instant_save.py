"""Instant save: any GDB layer that is in edit mode - however editing was started (pencil, Start Capture, the
click tools) - is committed to the GDB about 1.5 s after the last change (geometry, attribute, add, delete)."""
from qgis.PyQt.QtCore import QObject, QTimer, Qt
from qgis.PyQt.QtWidgets import QApplication
from qgis.core import QgsProject, QgsVectorLayer, QgsSettings

from . import qc, mfix

DELAY_MS = 2000
RUNNING = False          # edit tools skip their own autosave while this is active
KEY = "gdb_capture/instant_save"


def enabled():
    return str(QgsSettings().value(KEY, True)).lower() not in ("false", "0")


def set_enabled(on):
    QgsSettings().setValue(KEY, bool(on))


class InstantSave(QObject):
    def __init__(self, iface):
        super().__init__()
        self.iface = iface
        self.watched, self.hooked, self.layers = set(), set(), {}
        self.dirty = []                      # layer ids waiting to be saved, in the order they changed
        self.reported = set()
        self.timer = QTimer(self)            # ONE timer for all layers: a topological edit that touches several
        self.timer.setSingleShot(True)       # layers is saved in one quiet pass instead of many back-to-back freezes
        self.timer.setInterval(DELAY_MS)
        self.timer.timeout.connect(self._flush)

    def start(self):
        global RUNNING
        RUNNING = True
        proj = QgsProject.instance()
        proj.layerWasAdded.connect(self._added)
        for l in list(proj.mapLayers().values()):
            self._added(l)

    def stop(self):
        global RUNNING
        RUNNING = False
        try:
            QgsProject.instance().layerWasAdded.disconnect(self._added)
        except Exception:
            pass
        self.timer.stop()

    def _is_gdb(self, l):
        return isinstance(l, QgsVectorLayer) and l.providerType() == "ogr" and bool(qc._gdb_of(l))

    def _added(self, l):
        if not self._is_gdb(l) or l.id() in self.watched:
            return
        self.watched.add(l.id())
        l.editingStarted.connect(lambda l=l: self._hook(l))
        if l.isEditable():
            self._hook(l)

    def _hook(self, l):
        if l.id() in self.hooked:
            return
        self.hooked.add(l.id())
        self.layers[l.id()] = l

        def arm(*_a, l=l):
            if enabled() and l.isEditable():
                if l.id() not in self.dirty:
                    self.dirty.append(l.id())
                self.timer.start()                       # restarts: waits for a quiet moment
        for sig in (l.geometryChanged, l.attributeValueChanged, l.featureAdded, l.featureDeleted):
            sig.connect(arm)
        l.beforeCommitChanges.connect(lambda *_a, l=l: mfix.fix_nan_m(l))     # also covers the pencil's own Save

    def _flush(self):
        if QApplication.mouseButtons() != Qt.MouseButton.NoButton:      # still dragging: wait for the release
            self.timer.start(400)
            return
        ids, self.dirty = list(self.dirty), []
        todo = []
        for i in ids:
            l = self.layers.get(i)
            try:
                if l is not None and l.isEditable() and l.isModified():
                    todo.append(l)
            except RuntimeError:
                pass
        for n, l in enumerate(todo, 1):
            self.iface.statusBarIface().showMessage(f"Saving {l.name()} to GDB ({n}/{len(todo)})...")
            QApplication.processEvents()                                 # keep the window alive between layers
            self._save(l)

    def _save(self, l):
        try:
            if not (l.isEditable() and l.isModified()):
                return
            mfix.fix_nan_m(l)
            if l.commitChanges(False):
                self.reported.discard(l.id())
                self.iface.statusBarIface().showMessage(f"Saved {l.name()} to GDB", 3000)
            elif l.id() not in self.reported:
                self.reported.add(l.id())
                self.iface.messageBar().pushCritical(
                    "Instant save - could not save", f"{l.name()}: {'; '.join(l.commitErrors()[:2])}")
        except RuntimeError:
            pass                                                     # layer removed meanwhile
