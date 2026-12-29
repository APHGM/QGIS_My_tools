"""Help / About: opens the bundled user guide and shows the plugin version."""
import configparser
import os
from qgis.PyQt.QtCore import QUrl
from qgis.PyQt.QtGui import QDesktopServices
from qgis.PyQt.QtWidgets import QMessageBox

HERE = os.path.dirname(__file__)


def version():
    try:
        cp = configparser.ConfigParser(interpolation=None)
        cp.read(os.path.join(HERE, "metadata.txt"), encoding="utf-8")
        return cp.get("general", "version")
    except Exception:
        return "?"


def open_help(anchor=""):
    p = os.path.join(HERE, "help.html")
    url = QUrl.fromLocalFile(p)
    if anchor:
        url.setFragment(anchor)
    QDesktopServices.openUrl(url)


def about(parent=None):
    QMessageBox.information(
        parent, "About GDB Capture Tools",
        f"GDB Capture Tools - version {version()}\n\nCapture, style and QC features for File Geodatabases.\n"
        f"User guide: Help button, or the file help.html in the plugin folder.\n"
        f"Release notes: CHANGELOG.md in the plugin folder.\nSource: https://github.com/APHGM/QGIS_My_tools")
