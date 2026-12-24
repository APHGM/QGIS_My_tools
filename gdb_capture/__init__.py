def classFactory(iface):
    from .plugin import GdbCapturePlugin
    return GdbCapturePlugin(iface)
