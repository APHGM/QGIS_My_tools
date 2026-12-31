"""Safety net for deletions: every feature deleted by the plugin's Delete tools is first copied into
<gdb folder>/<gdb name>_Deleted_Features.gpkg (one table per source layer, with when/how it was deleted), so a
mistaken delete can be undone by copy + paste from that file back into the live layer."""
import os
import time

from qgis.PyQt.QtCore import QMetaType
from qgis.core import (QgsVectorLayer, QgsVectorFileWriter, QgsFeature, QgsField, QgsFields, QgsProject,
                       QgsCoordinateTransformContext, QgsWkbTypes)

from . import qc


def recycle_path(layer):
    gdb = qc._gdb_of(layer)
    folder, name = os.path.dirname(gdb), os.path.splitext(os.path.basename(gdb))[0]
    if not os.access(folder, os.W_OK):
        folder = os.path.join(os.path.expanduser("~"), "Documents")
    return os.path.join(folder, f"{name}_Deleted_Features.gpkg")


def save_deleted(layer, features, tool):
    """Copy `features` of `layer` into the recycle GeoPackage. Returns its path, or None if it could not be written
    (callers must then NOT delete)."""
    try:
        path = recycle_path(layer)
        name = qc._lname(layer)
        fields = QgsFields(layer.fields())
        fields.append(QgsField("deleted_at", QMetaType.Type.QString))
        fields.append(QgsField("deleted_by", QMetaType.Type.QString))
        mem = QgsVectorLayer(f"{QgsWkbTypes.displayString(layer.wkbType())}?crs={layer.crs().authid()}", name, "memory")
        mem.dataProvider().addAttributes(list(fields))
        mem.updateFields()
        stamp = time.strftime("%Y-%m-%d %H:%M:%S")
        out = []
        for src in features:
            f = QgsFeature(mem.fields())
            f.setGeometry(src.geometry())
            f.setAttributes(list(src.attributes()) + [stamp, tool])
            out.append(f)
        mem.dataProvider().addFeatures(out)
        opts = QgsVectorFileWriter.SaveVectorOptions()
        opts.driverName = "GPKG"
        opts.layerName = name
        if not os.path.exists(path):
            opts.actionOnExistingFile = QgsVectorFileWriter.ActionOnExistingFile.CreateOrOverwriteFile
        elif QgsVectorLayer(f"{path}|layername={name}", "x", "ogr").isValid():
            opts.actionOnExistingFile = QgsVectorFileWriter.ActionOnExistingFile.AppendToLayerNoNewFields
        else:
            opts.actionOnExistingFile = QgsVectorFileWriter.ActionOnExistingFile.CreateOrOverwriteLayer
        res = QgsVectorFileWriter.writeAsVectorFormatV3(mem, path, QgsCoordinateTransformContext(), opts)
        return path if res[0] == QgsVectorFileWriter.WriterError.NoError else None
    except Exception:
        return None
