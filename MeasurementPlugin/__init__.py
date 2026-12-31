from .measurement_plugin import MeasurementPlugin


def classFactory(iface):
    return MeasurementPlugin(iface)
