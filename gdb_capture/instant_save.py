"""Instant save: any GDB layer that is in edit mode - however editing was started (pencil, Start Capture, the
click tools) - is committed to the GDB about 1.5 s after the last change (geometry, attribute, add, delete)."""
from qgis.PyQt.QtCore import QObject, QTimer
from qgis.core import QgsProject, QgsVectorLayer, QgsSettings

from . import qc, mfix

DELAY_MS = 1500
KEY = "gdb_capture/instant_save"


def enabled():
    return str(QgsSettings().value(KEY, True)).lower() not in ("false", "0")


def set_enabled(on):
    QgsSettings().setValue(KEY, bool(on))


class InstantSave(QObject):
    def __init__(self, iface):
        super().__init__()
        self.iface = iface
        self.watched, self.hooked, self.timers = set(), set(), {}
        self.reported = set()

    def start(self):
        proj = QgsProject.instance()
        proj.layerWasAdded.connect(self._added)
        for l in list(proj.mapLayers().values()):
            self._added(l)

    def stop(self):
        try:
            QgsProject.instance().layerWasAdded.disconnect(self._added)
        except Exception:
            pass
        for t in self.timers.values():
            t.stop()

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
        t = QTimer(self)
        t.setSingleShot(True)
        t.setInterval(DELAY_MS)
        t.timeout.connect(lambda l=l: self._save(l))
        self.timers[l.id()] = t
        arm = lambda *_a, t=t, l=l: t.start() if enabled() and l.isEditable() else None
        for sig in (l.geometryChanged, l.attributeValueChanged, l.featureAdded, l.featureDeleted):
            sig.connect(arm)
        l.editingStopped.connect(t.stop)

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
