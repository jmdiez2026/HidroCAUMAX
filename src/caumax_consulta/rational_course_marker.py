"""Keep CAUMAX's original green cross at the upstream end of the active D8 course."""
import math

from qgis.PyQt import sip
from qgis.PyQt.QtGui import QColor
from qgis.core import (QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsCsException,
                       QgsGeometry, QgsLineString, QgsPointXY, QgsProject)
from qgis.gui import QgsVertexMarker

from .delineation_cleanup import register_native_overlay, remove_overlay


def _head(analysis, canvas):
    """The committed course line starts at the accepted outlet, not the mouse click."""
    raw = getattr(analysis, 'main_course_wkb', None)
    if not raw:
        return None
    geometry = QgsGeometry()
    geometry.fromWkb(bytes(raw))
    course = geometry.constGet()
    if not isinstance(course, QgsLineString) or course.numPoints() < 2:
        return None
    start, end = QgsPointXY(course.startPoint()), QgsPointXY(course.endPoint())
    outlet = QgsPointXY(analysis.outlet_x, analysis.outlet_y)
    if start.distance(outlet) > 1e-6:
        if end.distance(outlet) > 1e-6:
            return None
        end = start
    if end.distance(outlet) <= 1e-6:
        return None
    source = QgsCoordinateReferenceSystem.fromWkt(analysis.crs_wkt)
    target = canvas.mapSettings().destinationCrs()
    if not source.isValid() or not target.isValid():
        return None
    if source != target:
        end = QgsCoordinateTransform(source, target, QgsProject.instance()).transform(end)
    return end if math.isfinite(end.x()) and math.isfinite(end.y()) else None


def sync_course_marker(dialog, analysis, iface):
    """Move the native marker in place, or remove it when the course is unavailable.

    CAUMAX retains its original 500 m basinCalc. This updates the displayed
    marker only, leaving the native calculations and the outlet untouched.
    """
    if dialog is None or not hasattr(dialog, 'maxDistanceMarker'):
        return
    marker = dialog.maxDistanceMarker
    if marker is not None and sip.isdeleted(marker):
        dialog.maxDistanceMarker = marker = None
    try:
        canvas = iface.mapCanvas()
        point = _head(analysis, canvas)
    except (AttributeError, RuntimeError, TypeError, ValueError, QgsCsException):
        point = None
    if point is None or (marker is not None and marker.scene() != canvas.scene()):
        dialog.maxDistanceMarker = None
        remove_overlay(marker)
        marker = None
    if point is None:
        return
    if marker is None:
        dialog.maxDistanceMarker = marker = QgsVertexMarker(canvas)
        marker.setIconSize(8)
        marker.setPenWidth(4)
        marker.setColor(QColor(0, 255, 0))
    register_native_overlay(dialog, canvas, 'maxDistanceMarker', marker)
    if marker.center() != point:
        marker.setCenter(point)
    marker.show()
