# -*- coding: utf-8 -*-
"""Sección de cierre y perfiles de UVa-Hidrología 42173, H13, versión 0.9.785.

J. M. Diez-Hernández (Universidad de Valladolid). GPL v2 o posterior, véase LICENSE.
Adaptación a HidroCAUMAX. El diálogo conserva los cálculos de UVa y trabaja
con la red del proyecto o la generada por el motor D8 propio de HidroCAUMAX.
"""

from __future__ import annotations

import csv
import html
from itertools import zip_longest
import json
import math
import os
import re
import shutil
import tempfile
import time
import zipfile

from qgis.PyQt import sip
from qgis.PyQt.QtCore import Qt, QUrl, QTimer, QPointF, pyqtSignal, QVariant
from qgis.PyQt.QtGui import QColor, QDesktopServices, QFont, QPainter, QPainterPath, QPen, QBrush, QPixmap
from qgis.PyQt.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)
from qgis.core import (
    QgsTask,
    QgsApplication,
    QgsCoordinateTransform,
    QgsFeature,
    QgsField,
    QgsFillSymbol,
    QgsGeometry,
    QgsGraduatedSymbolRenderer,
    QgsLineSymbol,
    QgsMarkerSymbol,
    QgsPointXY,
    QgsProject,
    QgsRasterLayer,
    QgsRectangle,
    QgsRendererRange,
    QgsSingleSymbolRenderer,
    QgsSpatialIndex,
    QgsUnitTypes,
    QgsVectorFileWriter,
    QgsVectorLayer,
    QgsWkbTypes,
)
from qgis.gui import QgsMapToolEmitPoint, QgsRubberBand

from ..chart_export import ChartContextMenu, WorkbookExport
from ..chart_workbook import Chart, Series, Worksheet
from ..storage_layout import results_root
from .hydraulic_jump_core import (
    classify_jump, jump_energy_loss, momentum_function, wetted_centroid_depth,
)
from ..map_canvas import register_layer

GROUP_NAME = "HidroCAUMAX · 13. Hidráulica"
OWNER = "HidroCAUMAX/hydraulics"
HYDRAULICS_SUBDIRECTORY_NAME = "HIDRÁULICA"
LEGACY_HYDRAULICS_SUBDIRECTORY_NAME = "HIDRAULICA"
GRAPH_HEIGHT_SCALE = 0.81


def _hydraulic_group(root):
    for group in root.findGroups(recursive=True):
        if group.customProperty(OWNER, "") == "group":
            return group
    group = root.insertGroup(0, GROUP_NAME)
    group.setCustomProperty(OWNER, "group")
    return group


def _replace_results(project):
    """Update only our own result layers. Other layers in the group are user data."""
    group = _hydraulic_group(project.layerTreeRoot())
    for node in group.findLayers():
        layer = node.layer()
        if layer is not None and layer.customProperty(OWNER, "") == "result" and not layer.isEditable():
            project.removeMapLayer(layer.id())
    return group


class _DrainageTask(QgsTask):
    def __init__(self, dialog, dem, folder):
        super().__init__("HidroCAUMAX · Red de drenaje de Hidráulica", QgsTask.CanCancel)
        self.dialog, self.dem, self.folder = dialog, dem, folder
        self.output = self.error = ""

    def run(self):
        try:
            from .drainage import generate
            self.output = generate(self.dem, self.folder, self.isCanceled, self.setProgress)
            return not self.isCanceled()
        except Exception as error:
            self.error = str(error)
            return False

    def finished(self, success):
        dialog = self.dialog
        if not sip.isdeleted(dialog) and dialog._drainage_task is self:
            dialog._drainage_finished(self, success)



class HydraulicComputationError(RuntimeError):
    """Hydraulic computation could not be completed with the selected data."""


def _relative_view_transform(view_bounds, auto_bounds):
    """Return zoom/pan normalized to an automatic data frame.

    Storing the viewport relative to the current automatic bounds lets the same
    magnification and displacement survive a recalculation even when the section
    geometry, station count or elevation range changes.
    """
    if not view_bounds or not auto_bounds or len(view_bounds) != 4 or len(auto_bounds) != 4:
        return None
    vx0, vx1, vz0, vz1 = (float(value) for value in view_bounds)
    ax0, ax1, az0, az1 = (float(value) for value in auto_bounds)
    asx = ax1 - ax0
    asz = az1 - az0
    vsx = vx1 - vx0
    vsz = vz1 - vz0
    if min(asx, asz, vsx, vsz) <= 1e-12:
        return None
    if not all(math.isfinite(value) for value in (vx0, vx1, vz0, vz1, ax0, ax1, az0, az1)):
        return None
    acx = 0.5 * (ax0 + ax1)
    acz = 0.5 * (az0 + az1)
    vcx = 0.5 * (vx0 + vx1)
    vcz = 0.5 * (vz0 + vz1)
    return (
        vsx / asx,
        vsz / asz,
        (vcx - acx) / asx,
        (vcz - acz) / asz,
    )


def _view_bounds_from_relative_transform(transform, auto_bounds):
    """Apply a normalized zoom/pan transform to a new automatic data frame."""
    if not transform or not auto_bounds or len(transform) != 4 or len(auto_bounds) != 4:
        return None
    x_ratio, z_ratio, x_offset, z_offset = (float(value) for value in transform)
    ax0, ax1, az0, az1 = (float(value) for value in auto_bounds)
    asx = max(1e-12, ax1 - ax0)
    asz = max(1e-12, az1 - az0)
    # Keep the same practical limits used by wheel zoom.
    x_ratio = max(0.005, min(100.0, x_ratio))
    z_ratio = max(0.005, min(100.0, z_ratio))
    vcx = 0.5 * (ax0 + ax1) + x_offset * asx
    vcz = 0.5 * (az0 + az1) + z_offset * asz
    half_x = 0.5 * asx * x_ratio
    half_z = 0.5 * asz * z_ratio
    return (vcx - half_x, vcx + half_x, vcz - half_z, vcz + half_z)


def _section_sheet(title, profile, water_level, wet, velocities=()):
    x_title, y_title = 'Distancia transversal (m)', 'Cota (m)'
    headers = [x_title, 'Cota del lecho (m)']
    columns = list(zip(*profile))
    series = [Series('Lecho', 0, 1, '523C29')]
    if water_level is not None and len(wet) >= 2:
        headers.extend(('Distancia de orillas (m)', 'Cota de la lámina (m)'))
        columns.extend(((wet[0][0], wet[-1][0]), (water_level, water_level)))
        series.append(Series('Lámina', 2, 3, '0589C7'))
    charts = [Chart(title, x_title, y_title, tuple(series))]
    if velocities:
        start = len(headers)
        headers.extend(('Distancia al centro de celda (m)', 'Velocidad (m/s)'))
        columns.extend(zip(*((.5 * (float(cell['x0']) + float(cell['x1'])), float(cell['velocity']))
                             for cell in velocities)))
        charts.append(Chart('Distribución de velocidades', x_title, 'Velocidad (m/s)',
                            (Series('Velocidad', start, start + 1, 'C4472D'),)))
    return Worksheet(title, tuple(headers), tuple(zip_longest(*columns)), tuple(charts))


class SectionPlotWidget(QWidget):
    """Compact profile plot rendered without optional plotting dependencies."""

    pointClicked = pyqtSignal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.profile = []
        self.water_level = None
        self.wetted_profile = []
        self.depth = None
        self.bed_elevation = None
        self.bed_x = None
        self.preview_profile = []
        self.preview_water_level = None
        self.preview_wetted_profile = []
        self.preview_label = ""
        self.selected_index = None
        self._screen_points = []
        self._view_bounds = None
        self._last_plot_rect = None
        self._last_auto_bounds = None
        self._pending_view_transform = None
        self._profile_origin = 0.0
        self.velocity_distribution = []
        self.velocity_distribution_enabled = False
        self.velocity_map_enabled = True
        self.velocity_profile_enabled = True
        self._velocity_hover_cell = None
        self._velocity_hit_cells = []
        self._drag_active = False
        self._drag_moved = False
        self._drag_start_pos = None
        self._drag_start_bounds = None
        self.setMouseTracking(True)
        self.setMinimumHeight(int(round(285 * GRAPH_HEIGHT_SCALE)))
        self.setToolTip(
            "Perfil transversal · rueda: zoom bajo el cursor · arrastrar: desplazar · "
            "doble clic: encuadre automático · clic corto: seleccionar punto"
        )
        title = 'Perfil transversal'
        export = WorkbookExport(self, self._export_sheets, title, prefer_xls=True)
        self.chart_menu = ChartContextMenu(self, title, workbook=export, available=lambda: len(self.profile) >= 2)

    def _export_sheets(self):
        if len(self.profile) < 2:
            return None
        velocities = self.velocity_distribution if self.velocity_distribution_enabled else ()
        return (_section_sheet('Perfil transversal', self.profile, self.water_level,
                               self.wetted_profile, velocities),)

    def set_results(self, profile, water_level=None, wetted_profile=None, depth=None, bed_elevation=None, bed_x=None):
        raw_profile = list(profile or [])
        origin = float(raw_profile[0][0]) if raw_profile else 0.0
        self._profile_origin = origin
        new_profile = [(float(x) - origin, float(z)) for x, z in raw_profile]
        # Preserve the user's magnification and relative pan for EVERY refresh,
        # including navigation to another ST and geometry-changing recalculations.
        # Absolute coordinates are deliberately not reused because the next ST may
        # have a different width/elevation range.
        if new_profile:
            transform = _relative_view_transform(self._view_bounds, self._last_auto_bounds)
            if transform is not None:
                self._pending_view_transform = transform
        else:
            self._view_bounds = None
            self._pending_view_transform = None
        # Defensive normalization: whatever abscissa convention reaches the widget,
        # the left end of the transverse profile is always 0.00 m.
        self.profile = new_profile
        self.water_level = water_level
        self.wetted_profile = [(float(x) - origin, float(z)) for x, z in (wetted_profile or [])]
        self.depth = depth
        self.bed_elevation = bed_elevation
        self.bed_x = (float(bed_x) - origin) if bed_x is not None else None
        self.selected_index = None
        self._velocity_hover_cell = None
        self._velocity_hit_cells = []
        self.update()

    def set_velocity_distribution(self, cells=None):
        # The transverse plot normalises every ST to x=0 at its left end.
        # Flow-distribution cells are calculated in the original profile abscissa,
        # therefore they must be normalised by the same origin before painting.
        # Without this, Qt closes cell polygons across unrelated X positions and
        # can create the large coloured "sails" above the water surface.
        origin = float(getattr(self, "_profile_origin", 0.0) or 0.0)
        normalised = []
        for source in (cells or []):
            cell = dict(source)
            raw_bed = list(cell.get("bed_points") or [])
            x0 = float(cell.get("x0", raw_bed[0][0] if raw_bed else origin)) - origin
            x1 = float(cell.get("x1", raw_bed[-1][0] if raw_bed else origin)) - origin
            lo, hi = sorted((x0, x1))
            clipped_bed = []
            for bx, bz in raw_bed:
                bx = float(bx) - origin
                bz = float(bz)
                if bx < lo - 1e-8 or bx > hi + 1e-8:
                    continue
                # A velocity-map cell is strictly the wetted area. Never allow a
                # display vertex to rise above the computed free surface.
                if self.water_level is not None:
                    bz = min(bz, float(self.water_level))
                clipped_bed.append((max(lo, min(hi, bx)), bz))
            if len(clipped_bed) >= 2:
                clipped_bed.sort(key=lambda item: item[0])
                cell["x0"], cell["x1"] = lo, hi
                cell["bed_points"] = clipped_bed
                normalised.append(cell)
        self.velocity_distribution = normalised
        self._velocity_hover_cell = None
        self._velocity_hit_cells = []
        self.update()

    def set_velocity_distribution_enabled(self, enabled):
        self.velocity_distribution_enabled = bool(enabled)
        self._velocity_hover_cell = None
        self.update()

    def set_velocity_map_enabled(self, enabled):
        self.velocity_map_enabled = bool(enabled)
        self.update()

    def set_velocity_profile_enabled(self, enabled):
        self.velocity_profile_enabled = bool(enabled)
        self.update()

    @staticmethod
    def _velocity_color(value, minimum, maximum):
        """Blue→cyan→yellow→red velocity ramp, returned as QColor."""
        value = float(value)
        minimum = float(minimum)
        maximum = float(maximum)
        ratio = 0.0 if maximum <= minimum + 1e-12 else (value - minimum) / (maximum - minimum)
        ratio = max(0.0, min(1.0, ratio))
        stops = (
            (0.00, (33, 102, 172)),
            (0.33, (48, 196, 220)),
            (0.66, (250, 220, 74)),
            (1.00, (211, 47, 47)),
        )
        for (r0, c0), (r1, c1) in zip(stops[:-1], stops[1:]):
            if ratio <= r1:
                local = 0.0 if r1 <= r0 else (ratio - r0) / (r1 - r0)
                rgb = [int(round(c0[i] + local * (c1[i] - c0[i]))) for i in range(3)]
                return QColor(rgb[0], rgb[1], rgb[2])
        return QColor(*stops[-1][1])

    def set_preview_results(
        self, profile=None, water_level=None, label="", wetted_profile=None
    ):
        """Show the immediately upstream ST as a small, independent inset."""
        raw_profile = list(profile or [])
        origin = float(raw_profile[0][0]) if raw_profile else 0.0
        self.preview_profile = [
            (float(x) - origin, float(z)) for x, z in raw_profile
        ]
        self.preview_water_level = (
            float(water_level) if water_level is not None else None
        )
        self.preview_wetted_profile = [
            (float(x) - origin, float(z)) for x, z in (wetted_profile or [])
        ]
        self.preview_label = str(label or "")
        self.update()

    def _draw_upstream_preview(self, painter, left, top, plot_w, plot_h):
        """Render the next real upstream section without linking it to the main ST."""
        if len(self.preview_profile) < 2:
            return
        inset_w = int(min(230, max(155, plot_w * 0.36)))
        inset_h = int(min(135, max(96, plot_h * 0.38)))
        inset_left = int(left + plot_w - inset_w - 9)
        inset_top = int(top + 9)
        painter.setPen(QPen(QColor("#9caeb7"), 1.0))
        painter.setBrush(QBrush(QColor(255, 255, 255, 242)))
        painter.drawRoundedRect(inset_left, inset_top, inset_w, inset_h, 6, 6)

        inner_left = inset_left + 10
        inner_right = inset_left + inset_w - 9
        inner_top = inset_top + 25
        inner_bottom = inset_top + inset_h - 10
        xs = [item[0] for item in self.preview_profile]
        zs = [item[1] for item in self.preview_profile]
        z_values = list(zs)
        if self.preview_water_level is not None:
            z_values.append(self.preview_water_level)
        x_min, x_max = min(xs), max(xs)
        z_min, z_max = min(z_values), max(z_values)
        z_pad = max(0.10, (z_max - z_min) * 0.08)
        z_min -= z_pad
        z_max += z_pad

        def mini_x(value):
            return inner_left + (float(value) - x_min) / max(1e-9, x_max - x_min) * (inner_right - inner_left)

        def mini_y(value):
            return inner_top + (z_max - float(value)) / max(1e-9, z_max - z_min) * (inner_bottom - inner_top)

        terrain = QPainterPath()
        terrain.moveTo(mini_x(xs[0]), mini_y(zs[0]))
        for x_value, z_value in self.preview_profile[1:]:
            terrain.lineTo(mini_x(x_value), mini_y(z_value))
        painter.setPen(QPen(QColor("#5c4634"), 1.4))
        painter.setBrush(Qt.NoBrush)
        painter.drawPath(terrain)
        if self.preview_water_level is not None and len(self.preview_wetted_profile) >= 2:
            water_y = mini_y(self.preview_water_level)
            painter.setPen(QPen(QColor("#4b4b4b"), 1.2, Qt.DashLine))
            painter.drawLine(
                int(round(mini_x(self.preview_wetted_profile[0][0]))),
                int(round(water_y)),
                int(round(mini_x(self.preview_wetted_profile[-1][0]))),
                int(round(water_y)),
            )
        painter.setPen(QColor("#344b57"))
        title = "Siguiente aguas arriba: {}".format(self.preview_label or "ST")
        painter.drawText(
            inset_left + 8,
            inset_top + 4,
            inset_w - 16,
            18,
            Qt.AlignLeft | Qt.AlignVCenter,
            title,
        )

    def set_selected_index(self, index):
        if index is None or not self.profile:
            self.selected_index = None
        else:
            self.selected_index = max(0, min(int(index), len(self.profile) - 1))
        self.update()

    def _point_in_plot(self, position):
        if not self._last_plot_rect:
            return False
        left, top, width, height = self._last_plot_rect
        return (
            left <= float(position.x()) <= left + width
            and top <= float(position.y()) <= top + height
        )

    def _select_profile_point(self, position):
        if not self._screen_points:
            return False
        x = float(position.x())
        y = float(position.y())
        nearest = None
        nearest_d2 = None
        for index, px_value, py_value in self._screen_points:
            d2 = (px_value - x) ** 2 + (py_value - y) ** 2
            if nearest_d2 is None or d2 < nearest_d2:
                nearest = index
                nearest_d2 = d2
        if nearest is not None and nearest_d2 is not None and nearest_d2 <= 14.0 ** 2:
            self.set_selected_index(nearest)
            self.pointClicked.emit(int(nearest))
            return True
        return False

    def mousePressEvent(self, event):  # pylint: disable=invalid-name
        if event.button() == Qt.LeftButton and self._point_in_plot(event.pos()):
            self._drag_active = True
            self._drag_moved = False
            self._drag_start_pos = event.pos()
            self._drag_start_bounds = tuple(self._view_bounds or self._last_auto_bounds or ())
            self.setCursor(Qt.ClosedHandCursor)
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):  # pylint: disable=invalid-name
        if self._drag_active and self._drag_start_pos is not None and self._drag_start_bounds:
            left, top, plot_w, plot_h = self._last_plot_rect or (0, 0, 1, 1)
            dx = float(event.pos().x() - self._drag_start_pos.x())
            dy = float(event.pos().y() - self._drag_start_pos.y())
            if abs(dx) + abs(dy) >= 3.0:
                self._drag_moved = True
            x_min, x_max, z_min, z_max = self._drag_start_bounds
            x_span = max(1e-9, x_max - x_min)
            z_span = max(1e-9, z_max - z_min)
            shift_x = -dx / max(1.0, float(plot_w)) * x_span
            shift_z = dy / max(1.0, float(plot_h)) * z_span
            self._view_bounds = (
                x_min + shift_x,
                x_max + shift_x,
                z_min + shift_z,
                z_max + shift_z,
            )
            self.update()
            event.accept()
            return
        if self.velocity_distribution_enabled and self._velocity_hit_cells and self._point_in_plot(event.pos()):
            px_mouse = float(event.pos().x())
            py_mouse = float(event.pos().y())
            hovered = next(
                (cell for x0, x1, y0, y1, cell in self._velocity_hit_cells
                 if x0 <= px_mouse <= x1 and y0 <= py_mouse <= y1),
                None,
            )
            if hovered is not self._velocity_hover_cell:
                self._velocity_hover_cell = hovered
                self.update()
        elif self._velocity_hover_cell is not None:
            self._velocity_hover_cell = None
            self.update()
        if self._point_in_plot(event.pos()):
            self.setCursor(Qt.OpenHandCursor)
        else:
            self.unsetCursor()
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):  # pylint: disable=invalid-name
        if event.button() == Qt.LeftButton and self._drag_active:
            moved = bool(self._drag_moved)
            self._drag_active = False
            self._drag_start_pos = None
            self._drag_start_bounds = None
            self.setCursor(Qt.OpenHandCursor if self._point_in_plot(event.pos()) else Qt.ArrowCursor)
            if not moved:
                self._select_profile_point(event.pos())
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def wheelEvent(self, event):  # pylint: disable=invalid-name
        if len(self.profile) < 2 or not self._point_in_plot(event.pos()):
            return super().wheelEvent(event)
        bounds = tuple(self._view_bounds or self._last_auto_bounds or ())
        if len(bounds) != 4:
            return super().wheelEvent(event)
        x_min, x_max, z_min, z_max = bounds
        left, top, plot_w, plot_h = self._last_plot_rect
        x_span = max(1e-9, x_max - x_min)
        z_span = max(1e-9, z_max - z_min)
        rx = max(0.0, min(1.0, (float(event.pos().x()) - left) / max(1.0, plot_w)))
        ry = max(0.0, min(1.0, (float(event.pos().y()) - top) / max(1.0, plot_h)))
        anchor_x = x_min + rx * x_span
        anchor_z = z_max - ry * z_span
        zoom_factor = 0.80 if event.angleDelta().y() > 0 else 1.25
        auto = self._last_auto_bounds or bounds
        auto_x_span = max(1e-9, float(auto[1]) - float(auto[0]))
        auto_z_span = max(1e-9, float(auto[3]) - float(auto[2]))
        new_x_span = max(auto_x_span * 0.005, min(auto_x_span * 100.0, x_span * zoom_factor))
        new_z_span = max(auto_z_span * 0.005, min(auto_z_span * 100.0, z_span * zoom_factor))
        new_x_min = anchor_x - rx * new_x_span
        new_x_max = new_x_min + new_x_span
        new_z_max = anchor_z + ry * new_z_span
        new_z_min = new_z_max - new_z_span
        self._view_bounds = (new_x_min, new_x_max, new_z_min, new_z_max)
        self.update()
        event.accept()

    def mouseDoubleClickEvent(self, event):  # pylint: disable=invalid-name
        if event.button() == Qt.LeftButton and self._point_in_plot(event.pos()):
            self._view_bounds = None
            self._pending_view_transform = None
            self.update()
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    @staticmethod
    def _nice_number(value):
        """Return a 1/2/5 × 10^n interval suitable for a major axis."""
        value = abs(float(value))
        if value <= 1e-12:
            return 1.0
        exponent = math.floor(math.log10(value))
        fraction = value / (10.0 ** exponent)
        if fraction <= 1.0:
            nice_fraction = 1.0
        elif fraction <= 2.0:
            nice_fraction = 2.0
        elif fraction <= 5.0:
            nice_fraction = 5.0
        else:
            nice_fraction = 10.0
        return nice_fraction * (10.0 ** exponent)

    @classmethod
    def _x_major_step(cls, xs):
        """Major X interval derived from the real profile sample spacing."""
        positive = [b - a for a, b in zip(xs[:-1], xs[1:]) if b - a > 1e-9]
        if not positive:
            return 1.0
        positive.sort()
        sample = positive[len(positive) // 2]
        span = max(xs) - min(xs)
        target_multiple = max(1.0, (span / 6.0) / sample)
        multiple = max(1.0, cls._nice_number(target_multiple))
        return sample * multiple

    @classmethod
    def _y_major_step(cls, z_min, z_max):
        return cls._nice_number(max(1e-9, (z_max - z_min) / 5.0))

    @staticmethod
    def _tick_text(value, step):
        decimals = 0 if abs(step) >= 10 else (1 if abs(step) >= 1 else 2)
        return ("{:.%df}" % decimals).format(value).replace(".", ",")

    def paintEvent(self, event):  # pylint: disable=invalid-name,unused-argument
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.fillRect(self.rect(), QColor("#fbfdff"))
        painter.setPen(QPen(QColor("#b7c7d1"), 1))
        painter.drawRoundedRect(self.rect().adjusted(1, 1, -2, -2), 8, 8)
        if len(self.profile) < 2:
            painter.setPen(QColor("#536873"))
            painter.drawText(self.rect(), Qt.AlignCenter, "Ejecute el cálculo para visualizar la sección transversal")
            return

        top, right, bottom = 18, 20, 44
        xs = [float(item[0]) for item in self.profile]
        zs = [float(item[1]) for item in self.profile]
        # Automatic full-section bounds are kept separately from the user's
        # interactive viewport. Zoom/pan may intentionally leave ST edges outside.
        auto_x_min = 0.0
        auto_x_max = max(xs) if xs else 1.0
        z_data_min = min(zs + ([self.water_level] if self.water_level is not None else []))
        z_data_max = max(zs + ([self.water_level] if self.water_level is not None else []))
        pad = max(0.25, (z_data_max - z_data_min) * 0.08)
        auto_z_raw_min = z_data_min - pad
        auto_z_raw_max = z_data_max + pad
        auto_y_step = self._y_major_step(auto_z_raw_min, auto_z_raw_max)
        auto_z_min = math.floor(auto_z_raw_min / auto_y_step) * auto_y_step
        auto_z_max = math.ceil(auto_z_raw_max / auto_y_step) * auto_y_step
        if auto_z_max <= auto_z_min:
            auto_z_max = auto_z_min + auto_y_step
        self._last_auto_bounds = (auto_x_min, auto_x_max, auto_z_min, auto_z_max)
        if self._pending_view_transform is not None:
            restored = _view_bounds_from_relative_transform(
                self._pending_view_transform, self._last_auto_bounds
            )
            if restored is not None:
                self._view_bounds = restored
            self._pending_view_transform = None
        if self._view_bounds is None:
            x_min, x_max, z_min, z_max = self._last_auto_bounds
        else:
            x_min, x_max, z_min, z_max = self._view_bounds
        y_step = self._y_major_step(z_min, z_max)
        if self._view_bounds is None:
            x_step = self._x_major_step(xs)
        else:
            x_step = self._nice_number(max(1e-9, (x_max - x_min) / 6.0))
        # User-requested higher horizontal resolution: marks every 50 % of
        # the former interval, without changing profile extent or geometry.
        x_step = max(1e-9, float(x_step) * 0.50)
        # Reserve enough horizontal room for the widest Y tick plus the rotated
        # axis title. This prevents "Cota (m)" from colliding with numeric marks.
        y_tick_labels = []
        probe = z_min
        probe_guard = 0
        while probe <= z_max + y_step * 0.25 and probe_guard < 100:
            y_tick_labels.append(self._tick_text(probe, y_step))
            probe += y_step
            probe_guard += 1
        fm = painter.fontMetrics()
        max_y_label_width = max([fm.horizontalAdvance(text) for text in y_tick_labels] or [30])
        # Tick labels occupy a right-aligned strip immediately beside the axis;
        # the vertical title has its own strip at the far left.
        left = max(92, max_y_label_width + 58)
        plot_w = max(1, self.width() - left - right)
        plot_h = max(1, self.height() - top - bottom)
        self._last_plot_rect = (float(left), float(top), float(plot_w), float(plot_h))

        def px(x):
            return left + (float(x) - x_min) / max(1e-9, x_max - x_min) * plot_w

        def py(z):
            return top + (z_max - float(z)) / max(1e-9, z_max - z_min) * plot_h

        # Grid and principal Y marks.
        y_tick = z_min
        y_guard = 0
        while y_tick <= z_max + y_step * 0.25 and y_guard < 100:
            yy = py(y_tick)
            painter.setPen(QPen(QColor("#dbe5ea"), 1, Qt.DotLine))
            painter.drawLine(left, int(round(yy)), left + plot_w, int(round(yy)))
            painter.setPen(QPen(QColor("#344b57"), 1.4))
            painter.drawLine(left - 6, int(round(yy)), left, int(round(yy)))
            painter.setPen(QColor("#526873"))
            label = self._tick_text(y_tick, y_step)
            label_height = fm.height()
            painter.drawText(
                left - max_y_label_width - 10,
                int(round(yy)) - label_height // 2,
                max_y_label_width,
                label_height,
                Qt.AlignRight | Qt.AlignVCenter,
                label,
            )
            y_tick += y_step
            y_guard += 1

        # Grid and principal X marks follow the active viewport. In the default
        # frame the first mark remains 0 m; after zoom/pan only visible marks draw.
        x_tick = math.ceil(x_min / x_step) * x_step
        if abs(x_tick) <= x_step * 1e-9:
            x_tick = 0.0
        x_guard = 0
        while x_tick <= x_max + x_step * 0.25 and x_guard < 100:
            xx = px(x_tick)
            painter.setPen(QPen(QColor("#dbe5ea"), 1, Qt.DotLine))
            painter.drawLine(int(round(xx)), top, int(round(xx)), top + plot_h)
            painter.setPen(QPen(QColor("#344b57"), 1.4))
            painter.drawLine(int(round(xx)), top + plot_h, int(round(xx)), top + plot_h + 6)
            painter.setPen(QColor("#526873"))
            label = self._tick_text(x_tick, x_step)
            painter.drawText(int(round(xx)) - 18, top + plot_h + 22, label)
            x_tick += x_step
            x_guard += 1
        # In the automatic frame, always label the exact section end if needed.
        if self._view_bounds is None and x_max > 0 and abs((x_max / x_step) - round(x_max / x_step)) > 1e-6:
            xx = px(x_max)
            painter.setPen(QPen(QColor("#344b57"), 1.4))
            painter.drawLine(int(round(xx)), top + plot_h, int(round(xx)), top + plot_h + 6)
            painter.setPen(QColor("#526873"))
            painter.drawText(int(round(xx)) - 18, top + plot_h + 22, self._tick_text(x_max, x_step))

        # Solid principal axes.
        painter.setPen(QPen(QColor("#344b57"), 1.6))
        painter.drawLine(left, top, left, top + plot_h)
        painter.drawLine(left, top + plot_h, left + plot_w, top + plot_h)

        # Zoom/pan is allowed to crop the section aggressively. Clip geometry to
        # the plotting rectangle so off-screen terrain/water never invades labels.
        painter.save()
        painter.setClipRect(left, top, plot_w, plot_h)
        self._velocity_hit_cells = []
        velocity_map_requested = (
            self.velocity_distribution_enabled
            and self.velocity_map_enabled
            and self.water_level is not None
        )
        draw_velocity_map = velocity_map_requested and bool(self.velocity_distribution)
        if self.water_level is not None and len(self.wetted_profile) >= 2:
            if draw_velocity_map:
                # Absolute safety clip: velocity-map colour may exist only at or
                # below the free-surface elevation. This also protects against any
                # malformed/intermediate cell geometry during reactive refreshes.
                painter.save()
                water_y = float(py(self.water_level))
                wet_top = max(float(top), min(float(top + plot_h), water_y))
                painter.setClipRect(
                    int(left), int(math.floor(wet_top)), int(plot_w),
                    max(1, int(math.ceil(float(top + plot_h) - wet_top))),
                    Qt.IntersectClip,
                )
                velocities = [float(cell.get("velocity", 0.0)) for cell in self.velocity_distribution]
                v_min = min(velocities) if velocities else 0.0
                v_max = max(velocities) if velocities else 0.0
                for cell in self.velocity_distribution:
                    bed_points = list(cell.get("bed_points") or [])
                    if len(bed_points) < 2:
                        continue
                    x0 = float(cell.get("x0", bed_points[0][0]))
                    x1 = float(cell.get("x1", bed_points[-1][0]))
                    cell_path = QPainterPath()
                    cell_path.moveTo(px(x0), py(self.water_level))
                    cell_path.lineTo(px(bed_points[0][0]), py(bed_points[0][1]))
                    for bx, bz in bed_points[1:]:
                        cell_path.lineTo(px(bx), py(bz))
                    cell_path.lineTo(px(x1), py(self.water_level))
                    cell_path.closeSubpath()
                    color = self._velocity_color(cell.get("velocity", 0.0), v_min, v_max)
                    color.setAlpha(178)
                    painter.setPen(QPen(QColor(255, 255, 255, 85), 0.6))
                    painter.setBrush(QBrush(color))
                    painter.drawPath(cell_path)
                    sx0, sx1 = sorted((float(px(x0)), float(px(x1))))
                    sy0 = float(py(self.water_level))
                    sy1 = max(float(py(z)) for _x, z in bed_points)
                    self._velocity_hit_cells.append((sx0, sx1, min(sy0, sy1), max(sy0, sy1), cell))
                painter.restore()
            elif not velocity_map_requested:
                # Normal uniform-water rendering is used only when the velocity
                # map is NOT requested. Never fall back to it while Mapa velocidad
                # is active, because transient/malformed wet geometry can create a
                # large blue polygon above the free surface (the old "vela").
                water_path = QPainterPath()
                water_path.moveTo(px(self.wetted_profile[0][0]), py(self.water_level))
                for x, z in self.wetted_profile:
                    water_path.lineTo(px(x), py(z))
                water_path.lineTo(px(self.wetted_profile[-1][0]), py(self.water_level))
                water_path.closeSubpath()
                painter.fillPath(water_path, QBrush(QColor(25, 156, 214, 92)))
            painter.setPen(QPen(QColor("#0589c7"), 2.4))
            painter.drawLine(
                int(round(px(self.wetted_profile[0][0]))),
                int(round(py(self.water_level))),
                int(round(px(self.wetted_profile[-1][0]))),
                int(round(py(self.water_level))),
            )

        # Horizontal velocity distribution plotted as a mountain above the free surface.
        if (
            self.velocity_distribution_enabled
            and self.velocity_profile_enabled
            and self.velocity_distribution
            and self.water_level is not None
        ):
            v_max = max(float(cell.get("velocity", 0.0)) for cell in self.velocity_distribution)
            if v_max > 1e-9:
                # The horizontal-velocity profile grows directly from the free
                # surface: no gap and no coloured filled area. Its two endpoints
                # are exactly the wetted-bank points at the water elevation.
                baseline = float(py(self.water_level))
                amplitude = min(88.0, max(34.0, float(plot_h) * 0.22))
                mountain = QPainterPath()
                centers = []
                for cell in self.velocity_distribution:
                    xc = 0.5 * (float(cell.get("x0", 0.0)) + float(cell.get("x1", 0.0)))
                    vv = float(cell.get("velocity", 0.0))
                    centers.append((float(px(xc)), baseline - amplitude * vv / v_max, vv))
                if centers:
                    left_bank_px = float(px(self.velocity_distribution[0].get("x0", 0.0)))
                    right_bank_px = float(px(self.velocity_distribution[-1].get("x1", 0.0)))
                    mountain.moveTo(left_bank_px, baseline)
                    for xx, yy, _vv in centers:
                        mountain.lineTo(xx, yy)
                    mountain.lineTo(right_bank_px, baseline)
                    painter.setBrush(Qt.NoBrush)
                    painter.setPen(QPen(QColor("#c4472d"), 2.0))
                    painter.drawPath(mountain)
                    painter.setPen(QColor("#8b3a2a"))
                    painter.drawText(
                        int(round(min(centers[-1][0] - 88, left + plot_w - 92))),
                        int(round(max(top + 14, baseline - amplitude - 5))),
                        "V máx {:.2f} m/s".format(v_max).replace(".", ","),
                    )

        terrain = QPainterPath()
        terrain.moveTo(px(self.profile[0][0]), py(self.profile[0][1]))
        for x, z in self.profile[1:]:
            terrain.lineTo(px(x), py(z))
        painter.setPen(QPen(QColor("#523c29"), 2.2))
        painter.drawPath(terrain)

        # Explicit profile vertices: these are the same sampling points exposed in
        # QGIS, allowing bidirectional graph ↔ map synchronization.
        self._screen_points = []
        for index, (x, z) in enumerate(self.profile):
            xx = float(px(x))
            yy = float(py(z))
            self._screen_points.append((index, xx, yy))
            if index == self.selected_index:
                painter.setPen(QPen(QColor("#b00020"), 2.0))
                painter.setBrush(QBrush(QColor("#fff3b0")))
                radius = 5
            else:
                painter.setPen(QPen(QColor("#523c29"), 1.0))
                painter.setBrush(QBrush(QColor("#ffffff")))
                radius = 2
            painter.drawEllipse(int(round(xx)) - radius, int(round(yy)) - radius, radius * 2, radius * 2)
        painter.restore()
        if self.velocity_distribution_enabled and self._velocity_hover_cell is not None:
            cell = self._velocity_hover_cell
            info = (
                "Franja {idx} · V={v:.3f} m/s · q={q:.3f} m³/s · "
                "A={a:.3f} m² · {pct:.1f}% Q"
            ).format(
                idx=int(cell.get("index", 0)) + 1,
                v=float(cell.get("velocity", 0.0)),
                q=float(cell.get("discharge", 0.0)),
                a=float(cell.get("area", 0.0)),
                pct=float(cell.get("flow_pct", 0.0)),
            ).replace(".", ",")
            fm_info = painter.fontMetrics()
            info_w = fm_info.horizontalAdvance(info) + 12
            info_h = fm_info.height() + 8
            info_x = min(left + plot_w - info_w - 4, left + 7)
            info_y = top + 24
            bg = QColor(255, 255, 255, 155)
            painter.setPen(QPen(QColor(96, 111, 119, 130), 1.0))
            painter.setBrush(QBrush(bg))
            painter.drawRoundedRect(info_x, info_y, info_w, info_h, 5, 5)
            painter.setPen(QColor("#213945"))
            painter.drawText(info_x + 6, info_y + fm_info.ascent() + 4, info)
        if self.selected_index is not None and 0 <= self.selected_index < len(self.profile):
            selected_x, selected_z = self.profile[self.selected_index]
            selected_text = "P{} · Distancia = {:.2f} m · Cota = {:.2f} m".format(
                self.selected_index, selected_x, selected_z
            ).replace(".", ",")
            painter.setPen(QColor("#8b0017"))
            painter.drawText(left + 6, top + 36, selected_text)

        # Vertical dimension of normal depth, explicitly labelled in centimetres.
        if (
            self.water_level is not None
            and self.depth is not None
            and self.bed_elevation is not None
            and self.bed_x is not None
            and math.isfinite(float(self.depth))
        ):
            dim_x = min(left + plot_w - 34, max(left + 34, int(round(px(self.bed_x))) + 18))
            y_water = int(round(py(self.water_level)))
            y_bed = int(round(py(self.bed_elevation)))
            painter.setPen(QPen(QColor("#c51b2c"), 1.8))
            painter.drawLine(dim_x, y_water, dim_x, y_bed)
            arrow = 5
            painter.drawLine(dim_x, y_water, dim_x - arrow, y_water + arrow)
            painter.drawLine(dim_x, y_water, dim_x + arrow, y_water + arrow)
            painter.drawLine(dim_x, y_bed, dim_x - arrow, y_bed - arrow)
            painter.drawLine(dim_x, y_bed, dim_x + arrow, y_bed - arrow)
            depth_cm = float(self.depth) * 100.0
            label = "Calado = {:.2f} cm".format(depth_cm).replace(".", ",")
            # The depth annotation is always above the water-surface elevation,
            # never inside the wetted polygon.
            label_y = max(top + 14, y_water - 9)
            label_width = painter.fontMetrics().horizontalAdvance(label)
            label_x = min(dim_x + 8, left + plot_w - label_width - 4)
            painter.fillRect(label_x - 2, label_y - painter.fontMetrics().ascent(), label_width + 4, painter.fontMetrics().height(), QColor(251, 253, 255, 220))
            painter.setPen(QPen(QColor("#c51b2c"), 1.8))
            painter.drawText(label_x, label_y, label)

        painter.setPen(QColor("#213945"))
        painter.drawText(left + 6, top + 17, "Terreno")
        if self.water_level is not None:
            painter.setPen(QColor("#0577aa"))
            painter.drawText(left + 72, top + 17, "Cota de agua {:.2f} m".format(self.water_level).replace(".", ","))
        painter.setPen(QColor("#344b57"))
        painter.drawText(left + plot_w // 2 - 55, self.height() - 8, "Distancia (m)")
        painter.save()
        # Axis title is centered in a separate far-left strip, so it cannot cross
        # the numeric tick labels even when elevations have many digits.
        axis_title = "Cota (m)"
        axis_title_width = painter.fontMetrics().horizontalAdvance(axis_title)
        painter.translate(16, top + (plot_h + axis_title_width) // 2)
        painter.rotate(-90)
        painter.drawText(0, 0, axis_title)
        painter.restore()


class SectionPairPreviewWidget(QWidget):
    """Auto-scaled upstream/downstream ST previews shown beside Perfil Transversal."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.upstream_section = None
        self.downstream_section = None
        self.setMinimumWidth(175)
        self.setMinimumHeight(int(round(285 * GRAPH_HEIGHT_SCALE)))
        self.setToolTip("ST inmediatamente contiguas a la sección principal mostrada, con autoencuadre independiente")
        self.hide()
        title = 'Secciones transversales contiguas'
        export = WorkbookExport(self, self._export_sheets, title, prefer_xls=True)
        self.chart_menu = ChartContextMenu(self, title, workbook=export,
                                           available=lambda: bool(self.upstream_section or self.downstream_section))

    def _export_sheets(self):
        sheets = []
        for title, section in (('Aguas arriba', self.upstream_section), ('Aguas abajo', self.downstream_section)):
            if section and len(section.get('profile') or ()) >= 2:
                result = section.get('result') or {}
                sheets.append(_section_sheet(title, section['profile'], result.get('water_level'),
                                             result.get('wet') or ()))
        return sheets

    def set_sections(self, sections, current_index=None):
        """Show the real STs immediately adjacent to the main profile section.

        ``sections`` must use the same hydraulic ordering as the navigation
        controls: ascending ``signed_m`` means upstream sections occur at lower
        indexes and downstream sections at higher indexes.  ``current_index``
        therefore makes both preview boxes follow every navigation step instead
        of remaining anchored to ST0 or to the reach endpoints.
        """
        ordered = sorted(
            list(sections or []),
            key=lambda section: float(section.get("signed_m", 0.0)),
        )
        if not ordered:
            self.upstream_section = None
            self.downstream_section = None
            self.hide()
            self.update()
            return

        try:
            ref_index = int(current_index)
        except (TypeError, ValueError):
            ref_index = next(
                (
                    i
                    for i, section in enumerate(ordered)
                    if str(section.get("id", "")) == "ST0"
                ),
                0,
            )
        ref_index = max(0, min(ref_index, len(ordered) - 1))
        self.upstream_section = ordered[ref_index - 1] if ref_index > 0 else None
        self.downstream_section = (
            ordered[ref_index + 1] if ref_index < len(ordered) - 1 else None
        )
        # Keep the panel present for multiple-ST calculations even at an end of
        # the reach, so the missing-neighbour box clearly reads "Sin ST".
        self.setVisible(len(ordered) > 1)
        self.update()

    @staticmethod
    def _draw_section(painter, section, x, y, width, height, title):
        painter.setPen(QPen(QColor("#9caeb7"), 1.0))
        painter.setBrush(QBrush(QColor(255, 255, 255, 242)))
        painter.drawRoundedRect(x, y, width, height, 7, 7)
        if section is None:
            painter.setPen(QColor("#6b7d86"))
            painter.drawText(x + 8, y + 6, width - 16, height - 12, Qt.AlignCenter, title + "\nSin ST")
            return
        profile = list(section.get("profile") or [])
        result = section.get("result") or {}
        if len(profile) < 2:
            return
        xs = [float(item[0]) for item in profile]
        zs = [float(item[1]) for item in profile]
        water_level = result.get("water_level")
        z_values = list(zs)
        if water_level is not None:
            z_values.append(float(water_level))
        x_min, x_max = min(xs), max(xs)
        z_min, z_max = min(z_values), max(z_values)
        # Independent automatic framing keeps wide/flat and narrow/deep ST legible.
        z_pad = max(0.10, (z_max - z_min) * 0.10)
        x_pad = max(0.25, (x_max - x_min) * 0.025)
        z_min -= z_pad
        z_max += z_pad
        x_min -= x_pad
        x_max += x_pad
        inner_left, inner_right = x + 10, x + width - 9
        inner_top, inner_bottom = y + 27, y + height - 11

        def mx(value):
            return inner_left + (float(value) - x_min) / max(1e-9, x_max - x_min) * (inner_right - inner_left)

        def my(value):
            return inner_top + (z_max - float(value)) / max(1e-9, z_max - z_min) * (inner_bottom - inner_top)

        terrain = QPainterPath()
        terrain.moveTo(mx(xs[0]), my(zs[0]))
        for xv, zv in zip(xs[1:], zs[1:]):
            terrain.lineTo(mx(xv), my(zv))
        painter.setBrush(Qt.NoBrush)
        painter.setPen(QPen(QColor("#6c5138"), 1.5))
        painter.drawPath(terrain)
        wet = result.get("wet") or []
        if water_level is not None and len(wet) >= 2:
            painter.setPen(QPen(QColor("#08a7ce"), 1.8))
            painter.drawLine(
                int(round(mx(float(wet[0][0])))), int(round(my(float(water_level)))),
                int(round(mx(float(wet[-1][0])))), int(round(my(float(water_level)))),
            )
        painter.setPen(QColor("#344b57"))
        painter.drawText(x + 8, y + 4, width - 16, 18, Qt.AlignLeft | Qt.AlignVCenter, title)

    def paintEvent(self, event):  # pylint: disable=invalid-name,unused-argument
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.fillRect(self.rect(), QColor("#fbfdff"))
        if self.upstream_section is None and self.downstream_section is None:
            return
        gap = 8
        top = 2
        height = max(70, int((self.height() - top * 2 - gap) / 2))
        width = max(1, self.width() - 4)
        self._draw_section(
            painter, self.upstream_section, 2, top, width, height,
            "Aguas arriba · {}".format(
                (self.upstream_section or {}).get("id", "ST")
            ),
        )
        self._draw_section(
            painter, self.downstream_section, 2, top + height + gap, width, height,
            "Aguas abajo · {}".format(
                (self.downstream_section or {}).get("id", "ST")
            ),
        )

class LongitudinalPlotWidget(QWidget):
    """Interactive longitudinal bed/water profile with static cyan water body."""

    def __init__(self, parent=None, tight_end_bounds=False):
        super().__init__(parent)
        self.sections = []
        self.tight_end_bounds = bool(tight_end_bounds)
        self.show_bed = True
        self.show_water = True
        self.show_station_names = True
        self.show_water_labels = True
        self._water_hit_points = []
        self._selected_section_id = None
        self.jump_event = None
        self._view_bounds = None
        self._last_auto_bounds = None
        self._pending_view_transform = None
        self._last_plot_rect = None
        self._drag_active = False
        self._drag_moved = False
        self._drag_start_pos = None
        self._drag_start_bounds = None
        self.setMinimumHeight(int(round(285 * GRAPH_HEIGHT_SCALE)))
        self.setMouseTracking(True)
        self.setToolTip(
            "Perfil longitudinal · rueda: zoom bajo el cursor · arrastrar: desplazar · "
            "doble clic: encuadre automático · pase el ratón por un punto azul: consultar hidráulica"
        )
        self.chart_menu = ChartContextMenu(self, 'Perfil longitudinal hidráulico',
                                           dataset=self._export_dataset, available=self._has_export)

    def _has_export(self):
        return len(self.sections) >= 2 and (self.show_bed or self.show_water)

    def _export_dataset(self):
        if not self._has_export():
            return None
        x_title, y_title = 'Distancia longitudinal (m)', 'Cota (m)'
        sections = sorted(self.sections, key=self._abscissa)
        rows = [(self._abscissa(section), section['result']['bed_elevation'],
                 section['result']['water_level'], str(section.get('id', ''))) for section in sections]
        series = tuple(item for item, shown in (
            (Series('Lecho', 0, 1, '59432F'), self.show_bed),
            (Series('Lámina', 0, 2, '008FC5'), self.show_water),
        ) if shown)
        return (x_title, 'Cota del lecho (m)', 'Cota de la lámina (m)', 'Sección'), rows, (
            Chart('Perfil longitudinal hidráulico', x_title, y_title, series),)

    @staticmethod
    def _abscissa(section):
        return float(section.get("abscissa_m", section.get("longitudinal_m", 0.0)))

    @classmethod
    def _geometry_signature(cls, sections):
        signature = []
        for section in sorted(list(sections or []), key=cls._abscissa):
            result = section.get("result") or {}
            signature.append(
                (
                    str(section.get("id", "")),
                    round(cls._abscissa(section), 7),
                    round(float(result.get("bed_elevation", 0.0)), 7),
                )
            )
        return tuple(signature)

    def set_jump_event(self, event):
        self.jump_event = dict(event) if event else None
        self.update()

    def set_show_bed(self, enabled):
        self.show_bed = bool(enabled)
        self.update()

    def set_show_water(self, enabled):
        self.show_water = bool(enabled)
        self.update()

    def set_show_station_names(self, enabled):
        self.show_station_names = bool(enabled)
        self.update()

    def set_show_water_labels(self, enabled):
        self.show_water_labels = bool(enabled)
        self.update()

    def set_sections(self, sections):
        new_sections = list(sections or [])
        had_sections = bool(self.sections)
        # First presentation is ALWAYS full-extent in both axes. Once the user has
        # zoomed/panned, subsequent reactive recalculations preserve that relative
        # viewport exactly as requested, even when count, direction, equidistance or longitudinal geometry change.
        if new_sections and had_sections:
            transform = _relative_view_transform(self._view_bounds, self._last_auto_bounds)
            if transform is not None:
                self._pending_view_transform = transform
        elif new_sections and not had_sections:
            self._view_bounds = None
            self._pending_view_transform = None
        else:
            self._view_bounds = None
            self._pending_view_transform = None
        self.sections = new_sections
        valid_ids = {str(section.get("id", "")) for section in self.sections}
        if self._selected_section_id not in valid_ids:
            self._selected_section_id = None
        self._water_hit_points = []
        self.update()

    def _point_in_plot(self, position):
        if not self._last_plot_rect:
            return False
        left, top, width, height = self._last_plot_rect
        return (
            left <= float(position.x()) <= left + width
            and top <= float(position.y()) <= top + height
        )

    def _water_point_near(self, position, radius=14.0):
        if not self._water_hit_points or not self.show_water:
            return None
        x = float(position.x())
        y = float(position.y())
        nearest = min(
            self._water_hit_points,
            key=lambda item: (item[0] - x) ** 2 + (item[1] - y) ** 2,
        )
        if (nearest[0] - x) ** 2 + (nearest[1] - y) ** 2 <= float(radius) ** 2:
            return nearest[2]
        return None

    def _select_water_point(self, position):
        section = self._water_point_near(position, radius=14.0)
        if section is not None:
            self._selected_section_id = str(section.get("id", ""))
            self.update()
            return True
        self._selected_section_id = None
        self.update()
        return False

    def mousePressEvent(self, event):  # pylint: disable=invalid-name
        if event.button() == Qt.LeftButton and self._point_in_plot(event.pos()):
            self._drag_active = True
            self._drag_moved = False
            self._drag_start_pos = event.pos()
            self._drag_start_bounds = tuple(self._view_bounds or self._last_auto_bounds or ())
            self.setCursor(Qt.ArrowCursor)
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):  # pylint: disable=invalid-name
        if self._drag_active and self._drag_start_pos is not None and self._drag_start_bounds:
            left, top, plot_w, plot_h = self._last_plot_rect or (0, 0, 1, 1)
            dx = float(event.pos().x() - self._drag_start_pos.x())
            dy = float(event.pos().y() - self._drag_start_pos.y())
            if abs(dx) + abs(dy) >= 3.0:
                self._drag_moved = True
            x_min, x_max, z_min, z_max = self._drag_start_bounds
            x_span = max(1e-9, x_max - x_min)
            z_span = max(1e-9, z_max - z_min)
            shift_x = -dx / max(1.0, float(plot_w)) * x_span
            shift_z = dy / max(1.0, float(plot_h)) * z_span
            self._view_bounds = (
                x_min + shift_x,
                x_max + shift_x,
                z_min + shift_z,
                z_max + shift_z,
            )
            self.update()
            event.accept()
            return
        # Hover near a blue hydraulic point to reveal its values. Keep the
        # standard arrow cursor even though zoom/pan remain fully available.
        self.setCursor(Qt.ArrowCursor)
        hovered = self._water_point_near(event.pos(), radius=14.0)
        hovered_id = str(hovered.get("id", "")) if hovered is not None else None
        if hovered_id != self._selected_section_id:
            self._selected_section_id = hovered_id
            self.update()
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):  # pylint: disable=invalid-name
        if event.button() == Qt.LeftButton and self._drag_active:
            moved = bool(self._drag_moved)
            self._drag_active = False
            self._drag_start_pos = None
            self._drag_start_bounds = None
            self.setCursor(Qt.ArrowCursor)
            if not moved:
                self._select_water_point(event.pos())
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def wheelEvent(self, event):  # pylint: disable=invalid-name
        if len(self.sections) < 2 or not self._point_in_plot(event.pos()):
            return super().wheelEvent(event)
        bounds = tuple(self._view_bounds or self._last_auto_bounds or ())
        if len(bounds) != 4:
            return super().wheelEvent(event)
        x_min, x_max, z_min, z_max = bounds
        left, top, plot_w, plot_h = self._last_plot_rect
        x_span = max(1e-9, x_max - x_min)
        z_span = max(1e-9, z_max - z_min)
        rx = max(0.0, min(1.0, (float(event.pos().x()) - left) / max(1.0, plot_w)))
        ry = max(0.0, min(1.0, (float(event.pos().y()) - top) / max(1.0, plot_h)))
        anchor_x = x_min + rx * x_span
        anchor_z = z_max - ry * z_span
        zoom_factor = 0.80 if event.angleDelta().y() > 0 else 1.25
        auto = self._last_auto_bounds or bounds
        auto_x_span = max(1e-9, float(auto[1]) - float(auto[0]))
        auto_z_span = max(1e-9, float(auto[3]) - float(auto[2]))
        new_x_span = max(auto_x_span * 0.005, min(auto_x_span * 100.0, x_span * zoom_factor))
        new_z_span = max(auto_z_span * 0.005, min(auto_z_span * 100.0, z_span * zoom_factor))
        new_x_min = anchor_x - rx * new_x_span
        new_x_max = new_x_min + new_x_span
        new_z_max = anchor_z + ry * new_z_span
        new_z_min = new_z_max - new_z_span
        self._view_bounds = (new_x_min, new_x_max, new_z_min, new_z_max)
        self.update()
        event.accept()

    def mouseDoubleClickEvent(self, event):  # pylint: disable=invalid-name
        if event.button() == Qt.LeftButton and self._point_in_plot(event.pos()):
            self._view_bounds = None
            self._pending_view_transform = None
            self.update()
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    @staticmethod
    def _interp(xs, values, x):
        if not xs:
            return 0.0
        if x <= xs[0]:
            return float(values[0])
        if x >= xs[-1]:
            return float(values[-1])
        for index in range(len(xs) - 1):
            if xs[index] <= x <= xs[index + 1]:
                span = xs[index + 1] - xs[index]
                ratio = 0.0 if abs(span) <= 1e-12 else (x - xs[index]) / span
                return float(values[index]) + ratio * (float(values[index + 1]) - float(values[index]))
        return float(values[-1])

    def paintEvent(self, event):  # pylint: disable=invalid-name,unused-argument
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.fillRect(self.rect(), QColor("#fbfdff"))
        painter.setPen(QPen(QColor("#b7c7d1"), 1))
        painter.drawRoundedRect(self.rect().adjusted(1, 1, -2, -2), 8, 8)
        if len(self.sections) < 2:
            self._water_hit_points = []
            self._last_plot_rect = None
            self._last_auto_bounds = None
            self._pending_view_transform = None
            painter.setPen(QColor("#536873"))
            painter.drawText(self.rect(), Qt.AlignCenter, "Active ST múltiples para obtener el perfil longitudinal")
            return

        display_sections = sorted(self.sections, key=self._abscissa)
        fm = painter.fontMetrics()
        # Compact but collision-safe axis layout: numeric labels stay close to
        # their respective titles without ever crossing them.
        top, right = 24, 22
        bottom = max(44, fm.height() * 2 + 18)
        xs = [self._abscissa(section) for section in display_sections]
        beds = [float(section["result"]["bed_elevation"]) for section in display_sections]
        waters = [float(section["result"]["water_level"]) for section in display_sections]
        auto_x_min, auto_x_max = 0.0, max(xs)
        if auto_x_max <= auto_x_min:
            auto_x_max = auto_x_min + 1.0

        # Auto Y frame: ALWAYS enclose every bed and water value.  The lower
        # padding keeps the complete talweg visibly above the horizontal axis,
        # while remaining tight enough to maximise hydraulic-profile amplitude.
        z_data_min = min(beds + waters)
        z_data_max = max(beds + waters)
        z_span_data = max(0.01, z_data_max - z_data_min)
        bottom_pad = max(0.05, z_span_data * 0.10)
        top_pad = max(0.05, z_span_data * 0.06)
        auto_z_min = z_data_min - bottom_pad
        auto_z_max = z_data_max + top_pad
        if auto_z_max <= auto_z_min + 1e-9:
            auto_z_max = auto_z_min + 1.0
        self._last_auto_bounds = (auto_x_min, auto_x_max, auto_z_min, auto_z_max)
        if self._pending_view_transform is not None:
            restored = _view_bounds_from_relative_transform(
                self._pending_view_transform, self._last_auto_bounds
            )
            if restored is not None:
                self._view_bounds = restored
            self._pending_view_transform = None

        if self._view_bounds is None:
            x_min, x_max, z_min, z_max = self._last_auto_bounds
        else:
            x_min, x_max, z_min, z_max = self._view_bounds
            if not all(math.isfinite(value) for value in (x_min, x_max, z_min, z_max)) or x_max <= x_min or z_max <= z_min:
                self._view_bounds = None
                x_min, x_max, z_min, z_max = self._last_auto_bounds

        station_gaps = [b - a for a, b in zip(xs[:-1], xs[1:]) if b - a > 1e-9]
        if self._view_bounds is None and station_gaps:
            sample = sorted(station_gaps)[len(station_gaps) // 2]
            multiple = max(1.0, SectionPlotWidget._nice_number(max(1.0, ((x_max - x_min) / 6.0) / sample)))
            x_step = sample * multiple
        else:
            x_step = SectionPlotWidget._nice_number(max(1e-9, (x_max - x_min) / 6.0))
        y_step = SectionPlotWidget._y_major_step(z_min, z_max)

        # Dynamic left margin: reserve independent strips for the rotated axis title
        # and the widest numeric Y tick. This prevents Cota (m) overlapping values.
        tick_labels = []
        tick_probe = math.ceil(z_min / y_step) * y_step
        tick_guard = 0
        while tick_probe <= z_max + y_step * 0.25 and tick_guard < 100:
            tick_labels.append(SectionPlotWidget._tick_text(tick_probe, y_step))
            tick_probe += y_step
            tick_guard += 1
        max_y_label_width = max([fm.horizontalAdvance(label) for label in tick_labels] or [30])
        left = max(72, max_y_label_width + fm.height() + 24)
        y_tick_label_x = left - max_y_label_width - 8
        y_title_x = max(4, y_tick_label_x - fm.height() - 6)
        plot_w = max(1, self.width() - left - right)
        plot_h = max(1, self.height() - top - bottom)
        self._last_plot_rect = (left, top, plot_w, plot_h)

        def px(x):
            return left + (float(x) - x_min) / max(1e-9, x_max - x_min) * plot_w

        def py(z):
            return top + (z_max - float(z)) / max(1e-9, z_max - z_min) * plot_h

        y_tick = math.ceil(z_min / y_step) * y_step
        guard = 0
        while y_tick <= z_max + y_step * 0.25 and guard < 100:
            yy = int(round(py(y_tick)))
            if top - 1 <= yy <= top + plot_h + 1:
                painter.setPen(QPen(QColor("#dbe5ea"), 1, Qt.DotLine))
                painter.drawLine(left, yy, left + plot_w, yy)
                painter.setPen(QPen(QColor("#344b57"), 1.4))
                painter.drawLine(left - 6, yy, left, yy)
                painter.setPen(QColor("#526873"))
                label = SectionPlotWidget._tick_text(y_tick, y_step)
                painter.drawText(
                    y_tick_label_x,
                    yy - fm.height() // 2,
                    max_y_label_width,
                    fm.height(),
                    Qt.AlignRight | Qt.AlignVCenter,
                    label,
                )
            y_tick += y_step
            guard += 1

        x_tick = math.ceil(x_min / x_step) * x_step
        guard = 0
        while x_tick <= x_max + x_step * 0.25 and guard < 100:
            xx = int(round(px(x_tick)))
            if left - 1 <= xx <= left + plot_w + 1:
                painter.setPen(QPen(QColor("#dbe5ea"), 1, Qt.DotLine))
                painter.drawLine(xx, top, xx, top + plot_h)
                painter.setPen(QPen(QColor("#344b57"), 1.4))
                painter.drawLine(xx, top + plot_h, xx, top + plot_h + 6)
                painter.setPen(QColor("#526873"))
                label = SectionPlotWidget._tick_text(x_tick, x_step)
                painter.drawText(
                    xx - 28, top + plot_h + 6, 56, fm.height() + 2,
                    Qt.AlignHCenter | Qt.AlignTop, label
                )
            x_tick += x_step
            guard += 1

        painter.setPen(QPen(QColor("#344b57"), 1.6))
        painter.drawLine(left, top, left, top + plot_h)
        painter.drawLine(left, top + plot_h, left + plot_w, top + plot_h)

        def series_path(values):
            path = QPainterPath()
            path.moveTo(px(xs[0]), py(values[0]))
            for x_value, z_value in zip(xs[1:], values[1:]):
                path.lineTo(px(x_value), py(z_value))
            return path

        # Clip all hydraulic geometry to the plotting rectangle when the user
        # zooms/pans, exactly like a magnifier rather than forcing full extent.
        painter.save()
        painter.setClipRect(left, top, plot_w, plot_h)

        # Cyan water body between talweg and hydraulic grade line.
        if self.show_water:
            water_body = QPainterPath()
            water_body.moveTo(px(xs[0]), py(waters[0]))
            for x_value, z_value in zip(xs[1:], waters[1:]):
                water_body.lineTo(px(x_value), py(z_value))
            for x_value, z_value in reversed(list(zip(xs, beds))):
                water_body.lineTo(px(x_value), py(z_value))
            water_body.closeSubpath()
            fill = QColor("#2ccbe8")
            fill.setAlpha(92)
            painter.setPen(Qt.NoPen)
            painter.setBrush(QBrush(fill))
            painter.drawPath(water_body)

        if self.show_bed:
            painter.setBrush(Qt.NoBrush)
            painter.setPen(QPen(QColor("#59432f"), 2.5))
            painter.drawPath(series_path(beds))

        if self.show_water:
            painter.setBrush(Qt.NoBrush)
            painter.setPen(QPen(QColor("#008fc5"), 2.8))
            painter.drawPath(series_path(waters))

        # Static, solver-driven hydraulic-jump marker. The highlighted band uses
        # the estimated jump length and remains visible without any animation.
        if self.jump_event and self.show_water:
            jump_x_value = float(self.jump_event.get("abscissa_m", 0.0))
            if x_min <= jump_x_value <= x_max:
                jump_x = px(jump_x_value)
                jump_length = max(0.0, float(self.jump_event.get("length_m", 0.0)))
                half_px = max(5.0, 0.5 * jump_length / max(1e-9, x_max - x_min) * plot_w)
                band_left = int(round(max(left, jump_x - half_px)))
                band_right = int(round(min(left + plot_w, jump_x + half_px)))
                painter.fillRect(
                    band_left, top, max(2, band_right - band_left), plot_h,
                    QColor(196, 53, 104, 30),
                )
                pre_z = float(self.jump_event.get("pre_water_level_m", self._interp(xs, waters, jump_x_value)))
                post_z = float(self.jump_event.get("post_water_level_m", pre_z))
                y_pre, y_post = py(pre_z), py(post_z)
                painter.setPen(QPen(QColor("#b33568"), 2.8))
                painter.drawLine(int(round(jump_x)), top, int(round(jump_x)), top + plot_h)
                painter.drawLine(int(round(jump_x)), int(round(y_pre)), int(round(jump_x)), int(round(y_post)))

        self._water_hit_points = []
        for index, section in enumerate(display_sections):
            xx = px(self._abscissa(section))
            result = section.get("result") or {}
            selected = str(section.get("id", "")) == self._selected_section_id

            # ST identifiers belong to the terrain profile: black station point on
            # Fondo/talweg + station name immediately below it.
            if self.show_bed:
                bed_yy = py(float(result.get("bed_elevation", 0.0)))
                if left - 14 <= xx <= left + plot_w + 14 and top - 14 <= bed_yy <= top + plot_h + 14:
                    painter.setPen(QPen(QColor("#111111"), 1.2 if selected else 1.0))
                    painter.setBrush(QBrush(QColor("#111111")))
                    bed_radius = 4 if selected else 3
                    painter.drawEllipse(
                        int(round(xx)) - bed_radius,
                        int(round(bed_yy)) - bed_radius,
                        bed_radius * 2,
                        bed_radius * 2,
                    )
                    if self.show_station_names:
                        painter.setPen(QColor("#111111"))
                        station_label = str(section.get("id", "ST"))
                        station_y = int(round(bed_yy)) + fm.ascent() + 7 + (index % 2) * max(0, fm.height() // 2)
                        painter.drawText(int(round(xx)) + 5, station_y, station_label)

            # Hydraulic points remain blue on the free surface. Their labels show
            # the actual water elevation (metres), not the station identifier.
            if self.show_water:
                water_level = float(result.get("water_level", 0.0))
                water_yy = py(water_level)
                if left - 14 <= xx <= left + plot_w + 14 and top - 14 <= water_yy <= top + plot_h + 14:
                    self._water_hit_points.append((float(xx), float(water_yy), section))
                    painter.setPen(QPen(QColor("#006f9f"), 1.2 if selected else 1.0))
                    painter.setBrush(QBrush(QColor("#bdeeff" if selected else "#d9f3ff")))
                    water_radius = 5 if selected else 3
                    painter.drawEllipse(
                        int(round(xx)) - water_radius,
                        int(round(water_yy)) - water_radius,
                        water_radius * 2,
                        water_radius * 2,
                    )
                    if self.show_water_labels:
                        painter.setPen(QColor("#045f83"))
                        water_label = "{:.2f} m".format(water_level).replace(".", ",")
                        label_y = int(round(water_yy)) - 7 - (index % 2) * fm.height()
                        painter.drawText(int(round(xx)) + 5, label_y, water_label)

        painter.restore()

        # Jump label outside clipping so it remains legible above the plot.
        if self.jump_event and self.show_water:
            jump_x_value = float(self.jump_event.get("abscissa_m", 0.0))
            if x_min <= jump_x_value <= x_max:
                jump_x = px(jump_x_value)
                painter.setPen(QColor("#8a244e"))
                label = "RESALTO HIDRÁULICO · {}".format(self.jump_event.get("classification", ""))
                label_width = painter.fontMetrics().horizontalAdvance(label)
                label_x = min(left + plot_w - label_width - 4, max(left + 4, int(round(jump_x)) + 7))
                painter.drawText(label_x, top + 16, label)

        painter.setPen(QColor("#344b57"))
        x_axis_title = "Abscisado (m)"
        title_width = fm.horizontalAdvance(x_axis_title)
        x_tick_text_top = top + plot_h + 6
        x_title_baseline = x_tick_text_top + fm.height() + fm.ascent() + 3
        painter.drawText(left + (plot_w - title_width) // 2, x_title_baseline, x_axis_title)
        painter.save()
        axis_title = "Cota (m)"
        axis_title_width = fm.horizontalAdvance(axis_title)
        painter.translate(y_title_x, top + (plot_h + axis_title_width) // 2)
        painter.rotate(-90)
        painter.drawText(0, 0, axis_title)
        painter.restore()

        if self._selected_section_id and self.show_water:
            selected = next(
                (section for section in display_sections if str(section.get("id", "")) == self._selected_section_id),
                None,
            )
            if selected is not None:
                result = selected.get("result") or {}
                lines = [
                    "{} · Abscisado {:.2f} m".format(selected.get("id", "ST"), self._abscissa(selected)).replace(".", ","),
                    "Nivel del agua: {:.3f} m".format(float(result.get("water_level", 0.0))).replace(".", ","),
                    "Calado medio: {:.3f} m".format(
                        float(result.get("area", 0.0)) / max(1e-9, float(result.get("top_width", 0.0)))
                    ).replace(".", ","),
                    "Velocidad media: {:.3f} m/s".format(float(result.get("velocity", 0.0))).replace(".", ","),
                ]
                metrics = painter.fontMetrics()
                box_w = max(metrics.horizontalAdvance(line) for line in lines) + 20
                box_h = metrics.height() * len(lines) + 14
                box_x = max(left + 4, self.width() - right - box_w - 4)
                box_y = top + 24
                painter.fillRect(box_x, box_y, box_w, box_h, QColor(245, 252, 255, 72))
                painter.setPen(QPen(QColor(0, 143, 197, 185), 1.2))
                painter.drawRect(box_x, box_y, box_w, box_h)
                painter.setPen(QColor("#17485b"))
                baseline = box_y + metrics.ascent() + 7
                for line_index, line in enumerate(lines):
                    painter.drawText(box_x + 9, baseline + line_index * metrics.height(), line)


class Perspective3DWidget(QWidget):
    """Dependency-free interactive 3D corridor view of terrain and free surface."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.sections = []
        self.azimuth = 35.0
        self.elevation = 30.0
        self.vertical_multiplier = 1.0
        self.zoom_factor = 1.0
        self.pan_x = 0.0
        self.pan_y = 0.0
        self.show_water_surface = True
        self.show_section_labels = True
        self.show_velocity_distribution = False
        self._velocity_hit_cells = []
        self._velocity_hover_cell = None
        self.smooth_terrain = True
        self.plan_view = False
        self._last_mouse = None
        self._press_pos = None
        self._dragged = False
        self._flow_phase = 0.0
        self._water_hit_lines = []
        self._selected_section_id = None
        self.jump_event = None
        self._projection_state = None
        self._water_timer = QTimer(self)
        self._water_timer.setInterval(70)
        self._water_timer.timeout.connect(self._advance_water_animation)
        self.setMinimumHeight(int(round(300 * GRAPH_HEIGHT_SCALE)))
        self.setMouseTracking(True)
        self.setToolTip(
            "Arrastre para girar 360°. Mayús+arrastrar desplaza. Rueda: zoom tipo lupa. "
            "Ctrl+rueda: exageración vertical. Pulse sobre el agua de una ST para consultar hidráulica."
        )

    def set_jump_event(self, event):
        self.jump_event = dict(event) if event else None
        self.update()

    def set_show_water_surface(self, enabled):
        self.show_water_surface = bool(enabled)
        if self.show_water_surface and self.isVisible() and len(self._oriented_water_sections(self.sections)) >= 2:
            self._water_timer.start()
        elif not self.show_water_surface:
            self._water_timer.stop()
        self.update()

    def set_smooth_terrain(self, enabled):
        self.smooth_terrain = bool(enabled)
        self.update()

    def set_show_section_labels(self, enabled):
        self.show_section_labels = bool(enabled)
        self.update()

    def set_show_velocity_distribution(self, enabled):
        self.show_velocity_distribution = bool(enabled)
        if not self.show_velocity_distribution:
            self._velocity_hover_cell = None
            self._velocity_hit_cells = []
        self.update()

    @staticmethod
    def _velocity_color(value, minimum, maximum, alpha=205):
        """Blue→cyan→yellow→orange→red ramp shared by 3D velocity cells."""
        if maximum <= minimum + 1e-12:
            t = 0.5
        else:
            t = max(0.0, min(1.0, (float(value) - minimum) / (maximum - minimum)))
        stops = (
            (0.00, (22, 74, 190)),
            (0.25, (0, 180, 235)),
            (0.50, (250, 225, 45)),
            (0.75, (245, 128, 26)),
            (1.00, (205, 32, 39)),
        )
        for (t0, c0), (t1, c1) in zip(stops[:-1], stops[1:]):
            if t <= t1 + 1e-12:
                f = 0.0 if t1 <= t0 else (t - t0) / (t1 - t0)
                rgb = [int(round(c0[i] + f * (c1[i] - c0[i]))) for i in range(3)]
                return QColor(rgb[0], rgb[1], rgb[2], alpha)
        return QColor(205, 32, 39, alpha)

    @staticmethod
    def _velocity_cell_at_fraction(section, fraction):
        cells = list(((section.get("result") or {}).get("velocity_distribution") or []))
        if not cells:
            return None
        left = float(cells[0].get("x0", 0.0))
        right = float(cells[-1].get("x1", left))
        x = left + max(0.0, min(1.0, float(fraction))) * max(1e-12, right - left)
        for cell in cells:
            if float(cell.get("x0", x)) - 1e-9 <= x <= float(cell.get("x1", x)) + 1e-9:
                return cell
        return cells[-1]

    def _orient_plan_downstream_bottom(self, reset_view=False):
        """Align plan view so max abscissa is at top and abscissa 0 m at bottom."""
        valid = [section for section in self.sections if section.get("center") is not None]
        if len(valid) >= 2:
            upstream = max(valid, key=lambda section: float(section.get("abscissa_m", 0.0)))
            downstream = min(valid, key=lambda section: float(section.get("abscissa_m", 0.0)))
            up_center = upstream["center"]
            dw_center = downstream["center"]
            dx = float(dw_center.x()) - float(up_center.x())
            dy = float(dw_center.y()) - float(up_center.y())
            if math.hypot(dx, dy) > 1e-9:
                heading = math.degrees(math.atan2(dy, dx))
                # In raw_project(plan), +v is screen-down. Therefore the
                # upstream→downstream vector is forced to +v.
                self.azimuth = (90.0 - heading) % 360.0
        if reset_view:
            self.zoom_factor = 1.0
            self.pan_x = 0.0
            self.pan_y = 0.0

    def set_plan_view(self, enabled):
        self.plan_view = bool(enabled)
        if self.plan_view:
            self._orient_plan_downstream_bottom(reset_view=True)
        self.update()

    def set_sections(self, sections):
        had_sections = bool(self.sections)
        self.sections = list(sections or [])
        self._selected_section_id = None
        # A recalculation must never throw away the user's camera. Preserve zoom,
        # pan, elevation, azimuth and vertical exaggeration. Only the first valid
        # dataset receives an automatic camera; plan view still enforces the
        # hydraulic top/bottom orientation without resetting magnification.
        valid = [section for section in self.sections if section.get("center") is not None]
        if not had_sections:
            if len(valid) >= 2:
                self._orient_plan_downstream_bottom(reset_view=False)
                self.elevation = 30.0
            elif len(valid) == 1:
                points = valid[0].get("map_points") or []
                if len(points) >= 2:
                    dx = float(points[-1].x()) - float(points[0].x())
                    dy = float(points[-1].y()) - float(points[0].y())
                    if math.hypot(dx, dy) > 1e-9:
                        section_heading = math.degrees(math.atan2(dy, dx))
                        self.azimuth = (-section_heading) % 360.0
                        self.elevation = 18.0
        elif self.plan_view and len(valid) >= 2:
            self._orient_plan_downstream_bottom(reset_view=False)
        if self.isVisible() and self.show_water_surface and len(self._oriented_water_sections(self.sections)) >= 2:
            self._water_timer.start()
        else:
            self._water_timer.stop()
        self.update()

    def _advance_water_animation(self):
        velocities = [float((s.get("result") or {}).get("velocity", 0.0)) for s in self.sections]
        mean_velocity = sum(velocities) / max(1, len(velocities))
        self._flow_phase = (self._flow_phase + min(0.06, max(0.014, 0.015 + 0.006 * mean_velocity))) % 1.0
        self.update()

    def showEvent(self, event):  # pylint: disable=invalid-name
        if self.show_water_surface and len(self._oriented_water_sections(self.sections)) >= 2:
            self._water_timer.start()
        super().showEvent(event)

    def hideEvent(self, event):  # pylint: disable=invalid-name
        self._water_timer.stop()
        super().hideEvent(event)

    def mousePressEvent(self, event):  # pylint: disable=invalid-name
        self._last_mouse = event.pos()
        self._press_pos = event.pos()
        self._dragged = False
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):  # pylint: disable=invalid-name
        if self._last_mouse is not None and event.buttons() & Qt.LeftButton:
            delta = event.pos() - self._last_mouse
            if abs(delta.x()) + abs(delta.y()) > 1:
                self._dragged = True
            if self.plan_view or event.modifiers() & Qt.ShiftModifier:
                # Plan view keeps the hydraulic orientation fixed: drag pans only.
                self.pan_x += float(delta.x())
                self.pan_y += float(delta.y())
            else:
                self.azimuth = (self.azimuth + delta.x() * 0.5) % 360.0
                self.elevation = ((self.elevation - delta.y() * 0.45 + 180.0) % 360.0) - 180.0
            self._last_mouse = event.pos()
            self.update()
        elif self.show_velocity_distribution and self._velocity_hit_cells:
            point = QPointF(event.pos())
            hovered = None
            for path, info in reversed(self._velocity_hit_cells):
                if path.contains(point):
                    hovered = info
                    break
            if hovered != self._velocity_hover_cell:
                self._velocity_hover_cell = hovered
                self.update()
        elif self._velocity_hover_cell is not None:
            self._velocity_hover_cell = None
            self.update()
        super().mouseMoveEvent(event)

    @staticmethod
    def _point_segment_distance(px, py, x1, y1, x2, y2):
        dx, dy = x2 - x1, y2 - y1
        length_sq = dx * dx + dy * dy
        if length_sq <= 1e-12:
            return math.hypot(px - x1, py - y1)
        t = max(0.0, min(1.0, ((px - x1) * dx + (py - y1) * dy) / length_sq))
        qx, qy = x1 + t * dx, y1 + t * dy
        return math.hypot(px - qx, py - qy)

    def _select_water_at(self, pos):
        if not self._water_hit_lines:
            self._selected_section_id = None
            return
        px, py = float(pos.x()), float(pos.y())
        nearest = min(
            self._water_hit_lines,
            key=lambda item: self._point_segment_distance(px, py, item[0], item[1], item[2], item[3]),
        )
        distance = self._point_segment_distance(px, py, nearest[0], nearest[1], nearest[2], nearest[3])
        self._selected_section_id = str(nearest[4].get("id", "")) if distance <= 14.0 else None

    def mouseReleaseEvent(self, event):  # pylint: disable=invalid-name
        if event.button() == Qt.LeftButton and not self._dragged:
            self._select_water_at(event.pos())
            self.update()
        self._last_mouse = None
        self._press_pos = None
        super().mouseReleaseEvent(event)

    def wheelEvent(self, event):  # pylint: disable=invalid-name
        steps = event.angleDelta().y() / 120.0
        if event.modifiers() & Qt.ControlModifier:
            self.vertical_multiplier = min(8.0, max(0.15, self.vertical_multiplier * (1.12 ** steps)))
        else:
            old_zoom = self.zoom_factor
            new_zoom = min(40.0, max(0.15, old_zoom * (1.22 ** steps)))
            state = self._projection_state
            if state and old_zoom > 1e-12:
                cursor_x, cursor_y = float(event.pos().x()), float(event.pos().y())
                center_x, center_y, base_scale = state
                old_scale = max(1e-12, base_scale * old_zoom)
                scene_u = (cursor_x - center_x - self.pan_x) / old_scale
                scene_v = (cursor_y - center_y - self.pan_y) / old_scale
                new_scale = max(1e-12, base_scale * new_zoom)
                self.pan_x = cursor_x - center_x - scene_u * new_scale
                self.pan_y = cursor_y - center_y - scene_v * new_scale
            self.zoom_factor = new_zoom
        self.update()
        event.accept()

    def _collect_vertices(self):
        vertices = []
        for section in self.sections:
            points = section.get("map_points") or []
            profile = section.get("profile") or []
            for point, (_distance, z) in zip(points, profile):
                vertices.append((float(point.x()), float(point.y()), float(z)))
            water = section.get("water_map")
            result = section.get("result")
            if water and result:
                z = float(result["water_level"])
                vertices.extend((float(p.x()), float(p.y()), z) for p in water)
        return vertices

    @staticmethod
    def _distance_sq(first, second):
        return (
            (float(first.x()) - float(second.x())) ** 2
            + (float(first.y()) - float(second.y())) ** 2
        )

    @classmethod
    def _oriented_water_sections(cls, sections):
        ordered = sorted(
            (
                section for section in sections
                if section.get("water_map") and section.get("result")
                and len(section.get("water_map") or []) >= 2
            ),
            key=lambda section: float(section.get("signed_m", 0.0)),
        )
        oriented = []
        previous = None
        for section in ordered:
            water = list(section["water_map"][:2])
            if previous is not None:
                aligned = cls._distance_sq(previous[0], water[0]) + cls._distance_sq(previous[1], water[1])
                crossed = cls._distance_sq(previous[0], water[1]) + cls._distance_sq(previous[1], water[0])
                if crossed < aligned:
                    water.reverse()
            previous = water
            oriented.append((section, water))
        return oriented

    @staticmethod
    def _resample_section(section, count=45):
        points = list(section.get("map_points") or [])
        profile = list(section.get("profile") or [])
        if len(points) < 2 or len(profile) < 2:
            return []
        distances = [float(item[0]) for item in profile]
        d0, d1 = distances[0], distances[-1]
        span = max(1e-9, d1 - d0)
        samples = []
        cursor = 0
        for sample_index in range(count):
            target = d0 + span * sample_index / max(1, count - 1)
            while cursor < len(distances) - 2 and distances[cursor + 1] < target:
                cursor += 1
            da, db = distances[cursor], distances[cursor + 1]
            ratio = 0.0 if abs(db - da) <= 1e-12 else (target - da) / (db - da)
            pa, pb = points[cursor], points[cursor + 1]
            za, zb = float(profile[cursor][1]), float(profile[cursor + 1][1])
            samples.append([
                float(pa.x()) + ratio * (float(pb.x()) - float(pa.x())),
                float(pa.y()) + ratio * (float(pb.y()) - float(pa.y())),
                za + ratio * (zb - za),
            ])
        return samples

    def _terrain_grid(self, valid_sections):
        ordered = sorted(valid_sections, key=lambda section: float(section.get("signed_m", 0.0)))
        rows = [(section, self._resample_section(section)) for section in ordered]
        rows = [(section, samples) for section, samples in rows if len(samples) >= 2]
        # Keep homologous banks on the same side even if a local ST normal flips.
        previous = None
        for _section, samples in rows:
            if previous is not None:
                aligned = (samples[0][0] - previous[0][0]) ** 2 + (samples[0][1] - previous[0][1]) ** 2
                aligned += (samples[-1][0] - previous[-1][0]) ** 2 + (samples[-1][1] - previous[-1][1]) ** 2
                crossed = (samples[0][0] - previous[-1][0]) ** 2 + (samples[0][1] - previous[-1][1]) ** 2
                crossed += (samples[-1][0] - previous[0][0]) ** 2 + (samples[-1][1] - previous[0][1]) ** 2
                if crossed < aligned:
                    samples.reverse()
            previous = samples
        if not self.smooth_terrain or len(rows) < 2:
            return rows
        # Gentle lateral moving average; endpoints remain tied to the sampled ST.
        for _section, samples in rows:
            original = [sample[2] for sample in samples]
            for index in range(1, len(samples) - 1):
                samples[index][2] = 0.25 * original[index - 1] + 0.50 * original[index] + 0.25 * original[index + 1]
        # Longitudinal relaxation smooths the visual surface only, never the solver geometry.
        if len(rows) >= 3:
            original_rows = [[sample[2] for sample in samples] for _section, samples in rows]
            for row_index in range(1, len(rows) - 1):
                samples = rows[row_index][1]
                for col in range(len(samples)):
                    samples[col][2] = (
                        0.20 * original_rows[row_index - 1][col]
                        + 0.60 * original_rows[row_index][col]
                        + 0.20 * original_rows[row_index + 1][col]
                    )
        return rows

    @staticmethod
    def _draw_section_inset(painter, section, x, y, width, height, title):
        if section is None:
            return
        profile = list(section.get("profile") or [])
        result = section.get("result") or {}
        if len(profile) < 2 or not result:
            return
        painter.setPen(QPen(QColor("#9caeb7"), 1.0))
        painter.setBrush(QBrush(QColor(255, 255, 255, 238)))
        painter.drawRoundedRect(x, y, width, height, 6, 6)
        inner_left, inner_right = x + 9, x + width - 8
        inner_top, inner_bottom = y + 24, y + height - 9
        xs = [float(item[0]) for item in profile]
        zs = [float(item[1]) for item in profile]
        water_level = float(result.get("water_level", max(zs)))
        z_min, z_max = min(zs + [water_level]), max(zs + [water_level])
        z_pad = max(0.08, (z_max - z_min) * 0.07)
        z_min -= z_pad
        z_max += z_pad
        x_min, x_max = min(xs), max(xs)

        def mx(value):
            return inner_left + (float(value) - x_min) / max(1e-9, x_max - x_min) * (inner_right - inner_left)

        def my(value):
            return inner_top + (z_max - float(value)) / max(1e-9, z_max - z_min) * (inner_bottom - inner_top)

        terrain = QPainterPath()
        terrain.moveTo(mx(xs[0]), my(zs[0]))
        for xv, zv in zip(xs[1:], zs[1:]):
            terrain.lineTo(mx(xv), my(zv))
        painter.setBrush(Qt.NoBrush)
        painter.setPen(QPen(QColor("#6c5138"), 1.3))
        painter.drawPath(terrain)
        wet = result.get("wet") or []
        if len(wet) >= 2:
            painter.setPen(QPen(QColor("#08a7ce"), 1.6))
            painter.drawLine(int(round(mx(wet[0][0]))), int(round(my(water_level))), int(round(mx(wet[-1][0]))), int(round(my(water_level))))
        painter.setPen(QColor("#344b57"))
        painter.drawText(x + 7, y + 3, width - 14, 18, Qt.AlignLeft | Qt.AlignVCenter, title)

    def paintEvent(self, event):  # pylint: disable=invalid-name,unused-argument
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.fillRect(self.rect(), QColor("#ffffff"))
        painter.setPen(QPen(QColor("#b8b8b8"), 1))
        painter.drawRoundedRect(self.rect().adjusted(1, 1, -2, -2), 8, 8)
        vertices = self._collect_vertices()
        if len(vertices) < 2:
            painter.setPen(QColor("#555555"))
            painter.drawText(self.rect(), Qt.AlignCenter, "Ejecute el cálculo para generar la vista 3D del tramo")
            return

        mean_x = sum(v[0] for v in vertices) / len(vertices)
        mean_y = sum(v[1] for v in vertices) / len(vertices)
        z_min = min(v[2] for v in vertices)
        x_span = max(v[0] for v in vertices) - min(v[0] for v in vertices)
        y_span = max(v[1] for v in vertices) - min(v[1] for v in vertices)
        horizontal_span = max(1.0, x_span, y_span)
        z_span = max(0.1, max(v[2] for v in vertices) - z_min)
        auto_vertical = min(10.0, max(1.0, horizontal_span / (7.0 * z_span))) * self.vertical_multiplier
        az = math.radians(self.azimuth)
        el = math.radians(self.elevation)
        ca, sa = math.cos(az), math.sin(az)
        ce, se = math.cos(el), math.sin(el)

        def raw_project(vertex):
            dx = vertex[0] - mean_x
            dy = vertex[1] - mean_y
            if self.plan_view:
                u = dx * ca - dy * sa
                v = dx * sa + dy * ca
                return u, v
            dz = (vertex[2] - z_min) * auto_vertical
            u = dx * ca - dy * sa
            v = dx * sa * se + dy * ca * se - dz * ce
            return u, v

        projected_all = [raw_project(v) for v in vertices]
        u_min, u_max = min(v[0] for v in projected_all), max(v[0] for v in projected_all)
        v_min, v_max = min(v[1] for v in projected_all), max(v[1] for v in projected_all)
        margin = 26.0
        # Full canvas belongs to the 3D/plan scene; ST previews live in Perfil Transversal.
        preview_strip = 0.0
        usable_w = max(1.0, self.width() - 2 * margin - preview_strip)
        usable_h = max(1.0, self.height() - 2 * margin - 22)
        base_scale = min(usable_w / max(1e-9, u_max - u_min), usable_h / max(1e-9, v_max - v_min))
        scene_u = 0.5 * (u_min + u_max)
        scene_v = 0.5 * (v_min + v_max)
        center_x = margin + usable_w * 0.5
        center_y = margin + usable_h * 0.5
        scale = base_scale * self.zoom_factor
        self._projection_state = (center_x, center_y, base_scale)

        def project(vertex):
            u, v = raw_project(vertex)
            return (
                center_x + self.pan_x + (u - scene_u) * scale,
                center_y + self.pan_y + (v - scene_v) * scale,
            )

        valid_sections = [s for s in self.sections if s.get("map_points") and s.get("profile")]
        terrain_rows = self._terrain_grid(valid_sections)

        # Brown represents ONLY the actual terrain skin between consecutive STs.
        # No vertical curtains or artificial earth floor are drawn.
        terrain_fill = QColor("#d6b486")
        terrain_fill.setAlpha(205)
        terrain_edge = QColor("#a48766")
        terrain_edge.setAlpha(105)
        terrain_cells = []
        for row_index in range(len(terrain_rows) - 1):
            first_samples = terrain_rows[row_index][1]
            second_samples = terrain_rows[row_index + 1][1]
            count = min(len(first_samples), len(second_samples))
            for col in range(count - 1):
                corners3d = [first_samples[col], first_samples[col + 1], second_samples[col + 1], second_samples[col]]
                corners = [project(corner) for corner in corners3d]
                path = QPainterPath()
                path.moveTo(*corners[0])
                for xx, yy in corners[1:]:
                    path.lineTo(xx, yy)
                path.closeSubpath()
                terrain_cells.append((sum(point[1] for point in corners) / 4.0, path))
        painter.setPen(QPen(terrain_edge, 0.55))
        painter.setBrush(QBrush(terrain_fill))
        for _depth, path in sorted(terrain_cells, key=lambda item: item[0]):
            painter.drawPath(path)

        # Actual sampled ST lines remain as thin brown references, never filled walls.
        for section in valid_sections:
            path = QPainterPath()
            for index, (point, (_distance, z)) in enumerate(zip(section["map_points"], section["profile"])):
                xx, yy = project((point.x(), point.y(), z))
                if index == 0:
                    path.moveTo(xx, yy)
                else:
                    path.lineTo(xx, yy)
            is_reference = section.get("id") == "ST0"
            painter.setBrush(Qt.NoBrush)
            painter.setPen(QPen(QColor("#4f3d2b" if is_reference else "#80694f"), 2.0 if is_reference else 0.9))
            painter.drawPath(path)

        water_sections = self._oriented_water_sections(valid_sections)
        self._water_hit_lines = []
        self._velocity_hit_cells = []
        velocity_values = [
            float(cell.get("velocity", 0.0))
            for section in valid_sections
            for cell in ((section.get("result") or {}).get("velocity_distribution") or [])
        ]
        velocity_min = min(velocity_values) if velocity_values else 0.0
        velocity_max = max(velocity_values) if velocity_values else 1.0

        if self.show_velocity_distribution and velocity_values:
            # Coloured free-surface bands between successive STs. In plan view
            # these form a clear velocity map; in perspective they sit on the water mirror.
            band_count = 24
            surface_velocity_paths = []
            if len(water_sections) >= 2:
                for pair_index in range(len(water_sections)-1):
                    first, first_banks = water_sections[pair_index]
                    second, second_banks = water_sections[pair_index+1]
                    for band in range(band_count):
                        f0 = band/float(band_count); f1=(band+1)/float(band_count); fm=0.5*(f0+f1)
                        c0 = self._velocity_cell_at_fraction(first, fm); c1 = self._velocity_cell_at_fraction(second, fm)
                        if c0 is None or c1 is None:
                            continue
                        velocity = 0.5*(float(c0.get("velocity",0.0))+float(c1.get("velocity",0.0)))
                        q_pct = 0.5*(float(c0.get("flow_pct",0.0))+float(c1.get("flow_pct",0.0)))
                        corners3d=[]
                        for section,banks,fraction in ((first,first_banks,f0),(first,first_banks,f1),(second,second_banks,f1),(second,second_banks,f0)):
                            p0,p1=banks[0],banks[1]
                            corners3d.append((
                                float(p0.x())+fraction*(float(p1.x())-float(p0.x())),
                                float(p0.y())+fraction*(float(p1.y())-float(p0.y())),
                                float(section["result"]["water_level"]),
                            ))
                        corners=[project(c) for c in corners3d]
                        path=QPainterPath(); path.moveTo(*corners[0])
                        for xx,yy in corners[1:]: path.lineTo(xx,yy)
                        path.closeSubpath()
                        info={"kind":"surface","ST":"{}–{}".format(first.get("id",""),second.get("id","")),"velocity":velocity,"flow_pct":q_pct}
                        surface_velocity_paths.append((sum(y for _x,y in corners)/4.0,path,info))
                for _depth,path,info in sorted(surface_velocity_paths,key=lambda item:item[0]):
                    color=self._velocity_color(info["velocity"],velocity_min,velocity_max,210)
                    painter.setPen(QPen(QColor(255,255,255,70),0.45)); painter.setBrush(QBrush(color)); painter.drawPath(path)
                    self._velocity_hit_cells.append((path,info))

            # At each ST draw the actual vertical velocity cells from free surface
            # down to the bed. They remain visible in perspective and collapse to
            # their wetted bands in strict plan view.
            for section in valid_sections:
                cells=list(((section.get("result") or {}).get("velocity_distribution") or []))
                banks=list(section.get("water_map") or [])
                if not cells or len(banks)<2:
                    continue
                left=float(cells[0].get("x0",0.0)); right=float(cells[-1].get("x1",left)); span=max(1e-12,right-left)
                wse=float((section.get("result") or {}).get("water_level",z_min))
                for cell in cells:
                    f0=(float(cell.get("x0",left))-left)/span; f1=(float(cell.get("x1",right))-left)/span
                    bed=list(cell.get("bed_points") or [])
                    if len(bed)<2: continue
                    p0=banks[0]; p1=banks[1]
                    def mp(frac):
                        return (float(p0.x())+frac*(float(p1.x())-float(p0.x())), float(p0.y())+frac*(float(p1.y())-float(p0.y())))
                    m0=mp(f0); m1=mp(f1); z0=float(bed[0][1]); z1=float(bed[-1][1])
                    corners=[project((m0[0],m0[1],wse)),project((m1[0],m1[1],wse)),project((m1[0],m1[1],z1)),project((m0[0],m0[1],z0))]
                    path=QPainterPath(); path.moveTo(*corners[0])
                    for xx,yy in corners[1:]: path.lineTo(xx,yy)
                    path.closeSubpath()
                    velocity=float(cell.get("velocity",0.0)); color=self._velocity_color(velocity,velocity_min,velocity_max,185)
                    painter.setPen(QPen(QColor(255,255,255,70),0.4)); painter.setBrush(QBrush(color)); painter.drawPath(path)
                    self._velocity_hit_cells.append((path,{"kind":"section","ST":section.get("id","ST"),"velocity":velocity,"discharge":float(cell.get("discharge",0.0)),"area":float(cell.get("area",0.0)),"flow_pct":float(cell.get("flow_pct",0.0))}))

        if self.show_water_surface and not self.show_velocity_distribution and len(water_sections) >= 2:
            water_surface = QColor("#25c9e7")
            water_surface.setAlpha(138)
            water_edge = QColor("#079ac3")
            water_edge.setAlpha(190)
            painter.setPen(QPen(water_edge, 0.8))
            painter.setBrush(QBrush(water_surface))
            water_cells = []
            # Longitudinal subdivisions with smooth-step interpolation remove the
            # faceted mirror appearance while respecting each ST wetted width.
            subdivisions = 7
            for index in range(len(water_sections) - 1):
                first, first_banks = water_sections[index]
                second, second_banks = water_sections[index + 1]
                z_first = float(first["result"]["water_level"])
                z_second = float(second["result"]["water_level"])
                previous_row = None
                for sub in range(subdivisions + 1):
                    t = sub / float(subdivisions)
                    smooth_t = t * t * (3.0 - 2.0 * t)
                    row = []
                    for bank_index in (0, 1):
                        p0, p1 = first_banks[bank_index], second_banks[bank_index]
                        row.append((
                            float(p0.x()) + smooth_t * (float(p1.x()) - float(p0.x())),
                            float(p0.y()) + smooth_t * (float(p1.y()) - float(p0.y())),
                            z_first + smooth_t * (z_second - z_first),
                        ))
                    if previous_row is not None:
                        corners = [project(previous_row[0]), project(previous_row[1]), project(row[1]), project(row[0])]
                        path = QPainterPath()
                        path.moveTo(*corners[0])
                        for xx, yy in corners[1:]:
                            path.lineTo(xx, yy)
                        path.closeSubpath()
                        water_cells.append((sum(point[1] for point in corners) / 4.0, path))
                    previous_row = row
            for _depth, path in sorted(water_cells, key=lambda item: item[0]):
                painter.drawPath(path)

            # Animated streamlines: spacing/length responds to local mean velocity.
            vmax = max(max(float(s[0]["result"].get("velocity", 0.0)) for s in water_sections), 1e-9)
            for lane_fraction in (0.23, 0.40, 0.57, 0.74):
                path = QPainterPath()
                screen_nodes = []
                for section, banks in water_sections:
                    z = float(section["result"]["water_level"])
                    map_x = float(banks[0].x()) + lane_fraction * (float(banks[1].x()) - float(banks[0].x()))
                    map_y = float(banks[0].y()) + lane_fraction * (float(banks[1].y()) - float(banks[0].y()))
                    screen_nodes.append(project((map_x, map_y, z)))
                for node_index, (xx, yy) in enumerate(screen_nodes):
                    if node_index == 0:
                        path.moveTo(xx, yy)
                    else:
                        path.lineTo(xx, yy)
                flow_pen = QPen(QColor(238, 253, 255, 210), 1.3, Qt.CustomDashLine)
                flow_pen.setDashPattern([3.0, 5.0])
                flow_pen.setDashOffset(-self._flow_phase * 9.0)
                painter.setPen(flow_pen)
                painter.setBrush(Qt.NoBrush)
                painter.drawPath(path)

            segment_count = len(water_sections) - 1
            painter.setBrush(QBrush(QColor(240, 254, 255, 220)))
            for lane_fraction in (0.30, 0.50, 0.70):
                for phase_offset in (0.0, 0.28, 0.56, 0.84):
                    travel = ((self._flow_phase + phase_offset) % 1.0) * segment_count
                    segment_index = min(segment_count - 1, int(math.floor(travel)))
                    local_t = travel - segment_index
                    first_section, first_banks = water_sections[segment_index]
                    second_section, second_banks = water_sections[segment_index + 1]
                    v_local = 0.5 * (
                        float(first_section["result"].get("velocity", 0.0))
                        + float(second_section["result"].get("velocity", 0.0))
                    )
                    intensity = min(1.0, max(0.0, v_local / vmax))
                    first_x = float(first_banks[0].x()) + lane_fraction * (float(first_banks[1].x()) - float(first_banks[0].x()))
                    first_y = float(first_banks[0].y()) + lane_fraction * (float(first_banks[1].y()) - float(first_banks[0].y()))
                    second_x = float(second_banks[0].x()) + lane_fraction * (float(second_banks[1].x()) - float(second_banks[0].x()))
                    second_y = float(second_banks[0].y()) + lane_fraction * (float(second_banks[1].y()) - float(second_banks[0].y()))
                    map_x = first_x + local_t * (second_x - first_x)
                    map_y = first_y + local_t * (second_y - first_y)
                    z_first = float(first_section["result"]["water_level"])
                    z_second = float(second_section["result"]["water_level"])
                    map_z = z_first + local_t * (z_second - z_first)
                    xx, yy = project((map_x, map_y, map_z))
                    radius = 2 + int(round(2 * intensity))
                    painter.setPen(QPen(QColor(240, 254, 255, int(175 + 70 * intensity)), 0.8))
                    painter.drawEllipse(int(round(xx)) - radius, int(round(yy)) - radius, radius * 2, radius * 2)

        # Water level lines at every ST are retained as click targets even if the
        # continuous free-surface mesh is hidden.
        for section in valid_sections:
            if not section.get("water_map") or not section.get("result"):
                continue
            z = float(section["result"]["water_level"])
            p1, p2 = section["water_map"][:2]
            x1, y1 = project((p1.x(), p1.y(), z))
            x2, y2 = project((p2.x(), p2.y(), z))
            self._water_hit_lines.append((float(x1), float(y1), float(x2), float(y2), section))
            painter.setPen(QPen(QColor("#029ec7"), 2.1 if section.get("id") == self._selected_section_id else 1.5))
            painter.drawLine(int(round(x1)), int(round(y1)), int(round(x2)), int(round(y2)))

        if valid_sections and self.show_section_labels:
            painter.setPen(QColor("#333333"))
            for section in valid_sections:
                center = section.get("center")
                result = section.get("result") or {}
                if center is None or not result:
                    continue
                xx, yy = project((center.x(), center.y(), float(result.get("water_level", result.get("bed_elevation", z_min)))))
                painter.drawText(int(round(xx)) + 4, int(round(yy)) - 4, str(section.get("id", "ST")))

        if self.jump_event and valid_sections:
            jump_abscissa = float(self.jump_event.get("abscissa_m", 0.0))
            nearest = min(valid_sections, key=lambda s: abs(float(s.get("abscissa_m", 0.0)) - jump_abscissa))
            center = nearest.get("center")
            if center is not None:
                z_jump = 0.5 * (
                    float(self.jump_event.get("pre_water_level_m", nearest["result"].get("water_level", z_min)))
                    + float(self.jump_event.get("post_water_level_m", nearest["result"].get("water_level", z_min)))
                )
                jx, jy = project((center.x(), center.y(), z_jump))
                painter.setPen(QPen(QColor("#b33568"), 2.4))
                painter.setBrush(QBrush(QColor(255, 235, 243, 225)))
                painter.drawEllipse(int(round(jx)) - 10, int(round(jy)) - 10, 20, 20)
                painter.setBrush(QBrush(QColor("#b33568")))
                painter.drawEllipse(int(round(jx)) - 4, int(round(jy)) - 4, 8, 8)
                painter.setPen(QColor("#8a244e"))
                painter.drawText(
                    int(round(jx)) + 13, int(round(jy)) - 8,
                    "RESALTO HIDRÁULICO · {}".format(self.jump_event.get("classification", "")),
                )

        painter.setPen(QColor("#333333"))
        title = "Vista en planta · abscisado 0 m aguas abajo" if self.plan_view else "Vista 3D · abscisado 0 m abajo · aguas arriba al fondo"
        painter.drawText(12, 18, title)
        interaction_text = (
            "Arrastrar = desplazar · rueda = zoom ×{:.2f}"
            if self.plan_view else
            "Arrastrar = giro · Mayús+arrastrar = desplazar · rueda = zoom ×{:.2f} · Ctrl+rueda = Z ×{:.2f}"
        )
        painter.drawText(
            12, self.height() - 10,
            interaction_text.format(self.zoom_factor, self.vertical_multiplier).replace(".", ",")
            if not self.plan_view else interaction_text.format(self.zoom_factor).replace(".", ","),
        )

        if self.show_velocity_distribution and self._velocity_hover_cell:
            info = self._velocity_hover_cell
            lines = [
                "Distribución de velocidad · {}".format(info.get("ST", "ST")),
                "Velocidad: {:.3f} m/s".format(float(info.get("velocity", 0.0))).replace(".", ","),
            ]
            if "discharge" in info:
                lines.append("Caudal celda: {:.3f} m³/s".format(float(info.get("discharge",0.0))).replace(".", ","))
                lines.append("Área celda: {:.3f} m²".format(float(info.get("area",0.0))).replace(".", ","))
            lines.append("Fracción del caudal: {:.2f} %".format(float(info.get("flow_pct",0.0))).replace(".", ","))
            metrics=painter.fontMetrics(); box_w=max(metrics.horizontalAdvance(line) for line in lines)+20; box_h=metrics.height()*len(lines)+14
            box_x=max(14,self.width()-box_w-16); box_y=30
            painter.fillRect(box_x,box_y,box_w,box_h,QColor(255,255,255,205)); painter.setPen(QPen(QColor("#345e7a"),1.0)); painter.drawRect(box_x,box_y,box_w,box_h)
            painter.setPen(QColor("#183c50")); baseline=box_y+metrics.ascent()+7
            for i,line in enumerate(lines): painter.drawText(box_x+9,baseline+i*metrics.height(),line)

        if self._selected_section_id:
            selected = next((s for s in valid_sections if str(s.get("id", "")) == self._selected_section_id), None)
            if selected is not None:
                result = selected.get("result") or {}
                lines = [
                    "{} · Abscisado {:.2f} m".format(
                        selected.get("id", "ST"), float(selected.get("abscissa_m", 0.0))
                    ).replace(".", ","),
                    "Calado máximo: {:.3f} m".format(float(result.get("depth", 0.0))).replace(".", ","),
                    "Pendiente longitudinal: {:.5f} m/m".format(float(selected.get("slope", result.get("friction_slope", 0.0)))).replace(".", ","),
                    "Velocidad media: {:.3f} m/s".format(float(result.get("velocity", 0.0))).replace(".", ","),
                ]
                metrics = painter.fontMetrics()
                box_w = max(metrics.horizontalAdvance(line) for line in lines) + 20
                box_h = metrics.height() * len(lines) + 14
                box_x, box_y = 14, 30
                painter.fillRect(box_x, box_y, box_w, box_h, QColor(245, 252, 255, 238))
                painter.setPen(QPen(QColor("#039dc6"), 1.2))
                painter.drawRect(box_x, box_y, box_w, box_h)
                painter.setPen(QColor("#17485b"))
                baseline = box_y + metrics.ascent() + 7
                for line_index, line in enumerate(lines):
                    painter.drawText(box_x + 9, baseline + line_index * metrics.height(), line)


class HydraulicDialog(QDialog):
    """Visual workspace for a normal-depth calculation at the closure section."""

    def __init__(self, iface, parent=None):
        super().__init__(parent or iface.mainWindow())
        self.iface = iface
        self.layer_ids = {"dem": [], "network": [], "outlet": []}
        self.last_results = None
        self._sync_layer = None
        self._sync_profile = []
        self._sync_map_points = []
        self._sync_crs = None
        self._sync_map_tool = None
        self._previous_map_tool = None
        self._sync_guard = False
        self._closure_map_tool = None
        self._closure_previous_map_tool = None
        self._closure_point = None
        self._closure_point_crs = None
        self._closure_marker_layer = None
        self._run_in_progress = False
        self._auto_timer = None
        self._auto_pending = False
        self._auto_last_error = ""
        self._auto_debounce_ms = 280
        self._preview_paths = []
        self._drainage_task = None
        self._drainage_generation_running = False
        self._profile_sections = []
        self._profile_section_index = 0
        self._profile_crs = None
        self._basin_network = ''
        self._qgis_flow_timer = None
        self._qgis_flow_bands = []
        self._qgis_flow_path = []
        self._qgis_flow_times = []
        self._qgis_flow_phase = 0.0
        self._qgis_flow_crs = None
        self._fitting_dialog_height = False
        self._initial_dialog_fit_done = False
        # Régimen mixto is deliberately OFF by default. The compact button in the
        # lower-left activates it; advanced thresholds live in a separate dialog so
        # the main Tool 13 window does not grow vertically.
        self._mixed_regime_enabled = False
        self._mixed_regime_config = {
            "mode": "auto",
            "momentum_tolerance": 0.08,
            "fr_super_min": 1.05,
            "fr_sub_max": 0.95,
            "forced_abscissa": 0.0,
            "jump_length_factor": 6.0,
            "allow_submerged": True,
        }
        self.setWindowTitle("HidroCAUMAX · 13. Hidráulica")
        # Native resizable dialog: minimize/maximize/restore/close are exposed by Qt
        # and the user can freely resize both axes with the mouse.
        flags = self.windowFlags() | Qt.WindowMinMaxButtonsHint | Qt.WindowCloseButtonHint
        try:
            flags &= ~Qt.WindowContextHelpButtonHint
        except AttributeError:
            pass
        self.setWindowFlags(flags)
        self.setSizeGripEnabled(True)
        self.resize(1280, 660)
        self.setMinimumSize(900, 520)
        self._build_ui()
        self._refresh_layers()
        self._fit_topography_paths()
        self._setup_auto_recalculation()
        self._setup_manual_drainage_generation()
        self._setup_drainage_scale_style()

    @staticmethod
    def _normalized_setting_path(value):
        """Normalize the user-supplied output directory."""
        text = str(value or "").strip().strip('"')
        if not text:
            return ""
        return os.path.normpath(os.path.expandvars(os.path.expanduser(text)))

    @classmethod
    def _hydraulics_directory_from_work_directory(cls, work_directory):
        """Return the single Tool-13 output folder below the Tool-01 work root."""
        base = cls._normalized_setting_path(work_directory)
        if not base:
            base = str(results_root())
        # Compatibility for a manually pasted legacy/final directory: never
        # create HIDRÁULICA\HIDRÁULICA or HIDRAULICA\HIDRÁULICA.
        if os.path.basename(base).casefold() in {
            HYDRAULICS_SUBDIRECTORY_NAME.casefold(),
            LEGACY_HYDRAULICS_SUBDIRECTORY_NAME.casefold(),
        }:
            return os.path.normpath(base)
        return os.path.normpath(os.path.join(base, HYDRAULICS_SUBDIRECTORY_NAME))

    def _hydraulics_output_directory(self, create=False):
        """Resolve, and optionally create, the definitive Tool-13 output folder."""
        directory = self._hydraulics_directory_from_work_directory(
            self.output_directory.text() if hasattr(self, "output_directory") else ""
        )
        if create:
            os.makedirs(directory, exist_ok=True)
        return directory


    def _build_ui(self):
        main = QVBoxLayout(self)
        main.setContentsMargins(12, 12, 12, 12)
        main.setSpacing(8)

        intro = QLabel(
            "<b>Hidráulica de cauces</b> · Seleccione un MDT y una red lineal o genere la red D8. "
            "Indique el punto de estudio en la red o mediante un archivo. "
            "Manning permite calcular la cota del agua a partir del caudal o realizar el cálculo inverso. "
            "El modo de varias secciones resuelve el perfil por paso estándar y permite estudiar resaltos.",
            self,
        )
        intro.setWordWrap(True)
        intro.setMinimumWidth(0)
        intro.setStyleSheet(
            "QLabel {background:#e8f7fb; border:1px solid #52a9bf; border-left:6px solid #087f9b; "
            "border-radius:7px; padding:9px;}"
        )
        main.addWidget(intro)

        content = QWidget(self)
        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setWidget(content)
        main.addWidget(scroll, 1)
        columns = QHBoxLayout(content)
        self._controls_panel = QWidget(self)
        self._graphics_panel = QWidget(self)
        left = QVBoxLayout(self._controls_panel)
        right = QVBoxLayout(self._graphics_panel)
        left.setContentsMargins(0, 0, 0, 0)
        right.setContentsMargins(0, 0, 0, 0)
        right.setSpacing(0)
        # Exact 50/50 layout. Both panels receive the same minimum width when paths grow.
        columns.addWidget(self._controls_panel, 1)
        columns.addWidget(self._graphics_panel, 1)
        columns.setStretch(0, 1)
        columns.setStretch(1, 1)

        data_box = QGroupBox("ST - Topografía", self)
        data_form = QFormLayout(data_box)
        self.dem_path = QLineEdit(data_box)
        self.output_directory = QLineEdit(str(results_root()), data_box)
        self.hydraulics_directory_display = QLineEdit(
            self._hydraulics_directory_from_work_directory(self.output_directory.text()),
            data_box,
        )
        self.hydraulics_directory_display.setReadOnly(True)
        self.network_path = QLineEdit(data_box)
        self.network_path.setPlaceholderText("Red lineal del proyecto o archivo vectorial")
        self.outlet_path = QLineEdit(data_box)
        self.dem_path.setPlaceholderText("Ruta completa del MDT Sector raster externo (*.tif)")
        self.output_directory.setPlaceholderText("Carpeta para resultados de HidroCAUMAX")
        self.hydraulics_directory_display.setPlaceholderText(
            "Subcarpeta HIDRÁULICA para todos los archivos de la Herramienta 13"
        )
        self.outlet_path.setPlaceholderText("Ruta completa del archivo del punto de estudio")
        for path_edit in (
            self.dem_path,
            self.output_directory,
            self.hydraulics_directory_display,
            self.outlet_path,
        ):
            path_edit.setMinimumWidth(140)
            path_edit.textChanged.connect(lambda _text, w=path_edit: self._fit_path_edit(w))
        self.output_directory.textChanged.connect(self._sync_hydraulics_directory_display)
        self.network_path.textChanged.connect(self._network_path_changed)

        data_form.addRow("MDT Sector:", self._file_path_row(data_box, self.dem_path, "dem"))
        data_form.addRow("Red de drenaje:", self._file_path_row(data_box, self.network_path, "network"))

        work_row = QWidget(data_box)
        work_layout = QHBoxLayout(work_row)
        work_layout.setContentsMargins(0, 0, 0, 0)
        work_layout.setSpacing(4)
        work_browse = QPushButton("…", work_row)
        work_browse.setMaximumWidth(42)
        work_browse.setToolTip("Seleccionar el directorio de trabajo de HidroCAUMAX")
        work_browse.clicked.connect(self._browse_output)
        work_layout.addWidget(self.output_directory, 1)
        work_layout.addWidget(work_browse)
        data_form.addRow("Directorio de trabajo:", work_row)
        data_form.addRow("Directorio HIDRÁULICA:", self.hydraulics_directory_display)

        generation_row = QWidget(data_box)
        generation_layout = QHBoxLayout(generation_row)
        generation_layout.setContentsMargins(0, 0, 0, 0)
        generation_layout.setSpacing(8)
        self.generate_network_button = QPushButton("Generar red de drenaje", generation_row)
        self.generate_network_button.setToolTip(
            "Genera la red D8 del sector con el motor de HidroCAUMAX y un umbral de 1.000 celdas."
        )
        self.generate_network_button.clicked.connect(self._generate_network_clicked)
        button_height = max(1, self.generate_network_button.sizeHint().height())
        self.generate_network_button.setFixedHeight(button_height)
        icon_height = max(1, int(round(button_height * 1.10)))
        self.generate_network_icon = QLabel(generation_row)
        drainage_icon_path = os.path.join(
            os.path.dirname(__file__), "tool_50.svg"
        )
        drainage_pixmap = QPixmap(drainage_icon_path)
        if not drainage_pixmap.isNull():
            drainage_pixmap = drainage_pixmap.scaledToHeight(
                icon_height, Qt.SmoothTransformation
            )
            self.generate_network_icon.setPixmap(drainage_pixmap)
            self.generate_network_icon.setFixedSize(drainage_pixmap.size())
        else:
            self.generate_network_icon.setFixedSize(icon_height, icon_height)
        self.generate_network_icon.setToolTip("Red de drenaje")
        self.generate_network_icon.setAccessibleName("Icono de red de drenaje")
        self.drainage_generation_status = QLabel(
            "Seleccione una red o genérela con D8 a partir de 1.000 celdas aportantes.", generation_row
        )
        self.drainage_generation_status.setWordWrap(True)
        generation_layout.addWidget(self.generate_network_button)
        generation_layout.addWidget(self.generate_network_icon)
        generation_layout.addWidget(self.drainage_generation_status, 1)
        data_form.addRow("Generación de red:", generation_row)

        self.outlet_mode = QComboBox(data_box)
        self.outlet_mode.addItem("Picar sobre la red de drenaje", "map")
        self.outlet_mode.addItem("Archivo o capa puntual", "file")
        self.outlet_mode.setCurrentIndex(0)
        data_form.addRow("Punto de estudio:", self.outlet_mode)
        self.outlet_file_row = self._file_path_row(data_box, self.outlet_path, "outlet")
        self.outlet_file_label = QLabel("Archivo o capa puntual:", data_box)
        data_form.addRow(self.outlet_file_label, self.outlet_file_row)
        self.pick_outlet_button = QPushButton("Picar en QGIS y ajustar a la red", data_box)
        self.pick_outlet_button.setToolTip(
            "Seleccione un punto aproximadamente sobre la red. La herramienta lo proyectará exactamente sobre la línea de drenaje más próxima."
        )
        self.pick_outlet_button.clicked.connect(self._activate_closure_pick)
        pick_button_height = max(1, self.pick_outlet_button.sizeHint().height())
        self.pick_outlet_button.setFixedHeight(pick_button_height)
        # v0.9.631: requested 110% of the icon size used previously.
        # Previous size was 110% of button height, therefore 1.10 × 1.10 = 1.21.
        outlet_icon_height = max(1, int(round(pick_button_height * 1.21)))
        self.pick_outlet_icon = QLabel(data_box)
        outlet_icon_path = os.path.join(
            os.path.dirname(__file__),
            "tool15_localizar_cuenca.svg",
        )
        outlet_pixmap = QPixmap(outlet_icon_path)
        if not outlet_pixmap.isNull():
            outlet_pixmap = outlet_pixmap.scaledToHeight(
                outlet_icon_height, Qt.SmoothTransformation
            )
            self.pick_outlet_icon.setPixmap(outlet_pixmap)
            self.pick_outlet_icon.setFixedSize(outlet_pixmap.size())
        else:
            self.pick_outlet_icon.setFixedSize(outlet_icon_height, outlet_icon_height)
        self.pick_outlet_icon.setToolTip(
            "Punto de desagüe destacado sobre la red de drenaje de la cuenca"
        )
        self.pick_outlet_icon.setAccessibleName(
            "Icono de punto de desagüe en red de drenaje"
        )
        self.picked_outlet_label = QLabel("Todavía no se ha seleccionado un punto en el mapa.", data_box)
        self.picked_outlet_label.setWordWrap(True)
        pick_row = QWidget(data_box)
        pick_layout = QHBoxLayout(pick_row)
        pick_layout.setContentsMargins(0, 0, 0, 0)
        pick_layout.addWidget(self.pick_outlet_button)
        pick_layout.addWidget(self.pick_outlet_icon)
        pick_layout.addWidget(self.picked_outlet_label, 1)
        data_form.addRow("Punto sobre la red:", pick_row)
        self.outlet_mode.currentIndexChanged.connect(self._update_outlet_mode)

        self.section_width = QSpinBox(data_box)
        self.section_width.setRange(10, 10000)
        self.section_width.setValue(150)
        self.section_width.setSuffix(" m")
        self.sample_spacing = QDoubleSpinBox(data_box)
        self.sample_spacing.setRange(0.05, 1000.0)
        self.sample_spacing.setDecimals(2)
        self.sample_spacing.setValue(2.0)
        self.sample_spacing.setSuffix(" m")
        self.sample_spacing.setToolTip(
            "Por defecto coincide con la resolución del MDT Sector. Puede indicar una "
            "equidistancia menor; el perfil se densifica mediante interpolación del corte del MDT."
        )
        self.section_width.setToolTip(
            "Anchura TOTAL de la ST, repartida a ambos lados del punto de drenaje/talweg; "
            "no se mide desde uno de los extremos."
        )
        section_sampling_row = QWidget(data_box)
        section_sampling_layout = QHBoxLayout(section_sampling_row)
        section_sampling_layout.setContentsMargins(0, 0, 0, 0)
        section_sampling_layout.setSpacing(7)
        section_sampling_layout.addWidget(QLabel("Ancho de ST:", section_sampling_row))
        section_sampling_layout.addWidget(self.section_width)
        section_sampling_layout.addSpacing(10)
        section_sampling_layout.addWidget(QLabel("Muestreo:", section_sampling_row))
        section_sampling_layout.addWidget(self.sample_spacing)
        self.sample_spacing_note = QLabel(
            "Paso inicial del MDT. Un paso menor interpola el perfil.",
            section_sampling_row,
        )
        self.sample_spacing_note.setWordWrap(True)
        self.sample_spacing_note.setMinimumWidth(138)
        self.sample_spacing_note.setStyleSheet(
            "QLabel {background:#f3eadb; border:1px solid #d7c3a3; border-radius:4px; "
            "padding:2px 5px; color:#66543d; font-size:7.2pt;}"
        )
        section_sampling_layout.addWidget(self.sample_spacing_note)
        section_sampling_layout.addStretch(1)
        data_form.addRow(section_sampling_row)
        self.dem_path.textChanged.connect(self._sync_sample_spacing_to_dem)
        QTimer.singleShot(0, self._sync_sample_spacing_to_dem)
        left.addWidget(data_box)

        parameters = QGroupBox("Cálculos hidráulicos", self)
        grid = QGridLayout(parameters)
        self.hydraulic_prediction_mode = QComboBox(parameters)
        self.hydraulic_prediction_mode.addItems((
            "Predecir cota de agua para un caudal dado",
            "Predecir caudal para una cota de agua dada",
        ))
        self.discharge = QDoubleSpinBox(parameters)
        self.discharge.setRange(0.001, 1_000_000.0)
        self.discharge.setDecimals(3)
        self.discharge.setValue(10.0)
        self.discharge.setSuffix(" m³/s")
        self.water_level_input = QDoubleSpinBox(parameters)
        self.water_level_input.setRange(-10000.0, 100000.0)
        self.water_level_input.setDecimals(3)
        self.water_level_input.setSingleStep(0.10)
        self.water_level_input.setValue(0.0)
        self.water_level_input.setSuffix(" m")
        self.manning = QDoubleSpinBox(parameters)
        self.manning.setRange(0.005, 0.300)
        self.manning.setDecimals(4)
        self.manning.setSingleStep(0.005)
        self.manning.setValue(0.035)
        self.slope_reach = QSpinBox(parameters)
        self.slope_reach.setRange(10, 10000)
        self.slope_reach.setValue(100)
        self.slope_reach.setSuffix(" m")
        self.manual_slope = QCheckBox(
            "Usar pendiente longitudinal indicada (J)", parameters
        )
        self.slope_ratio = QDoubleSpinBox(parameters)
        self.slope_ratio.setRange(0.000001, 10.0)
        self.slope_ratio.setDecimals(6)
        self.slope_ratio.setSingleStep(0.001)
        self.slope_ratio.setValue(0.01)
        self.slope_ratio.setSuffix(" m/m")
        self.slope_ratio.setEnabled(False)
        self.manual_slope.toggled.connect(self.slope_ratio.setEnabled)
        self.hydraulic_prediction_mode.currentIndexChanged.connect(self._update_hydraulic_mode)

        grid.addWidget(QLabel("Tipo de cálculo:"), 0, 0)
        grid.addWidget(self.hydraulic_prediction_mode, 0, 1)
        grid.addWidget(QLabel("Caudal de cálculo (Q)"), 1, 0)
        grid.addWidget(self.discharge, 1, 1)
        self.water_level_input_label = QLabel("Cota de agua de cálculo:", parameters)
        grid.addWidget(self.water_level_input_label, 2, 0)
        grid.addWidget(self.water_level_input, 2, 1)
        grid.addWidget(QLabel("Rugosidad de Manning (n)"), 3, 0)
        grid.addWidget(self.manning, 3, 1)
        grid.addWidget(QLabel("Distancia para calcular pendiente (J)"), 4, 0)
        grid.addWidget(self.slope_reach, 4, 1)
        grid.addWidget(self.manual_slope, 5, 0)
        grid.addWidget(self.slope_ratio, 5, 1, Qt.AlignLeft)
        left.addWidget(parameters)

        self.multi_box = QGroupBox("ST Múltiples (RGV/Mixto)", self)
        multi_form = QFormLayout(self.multi_box)
        self.calculation_mode = QComboBox(self.multi_box)
        self.calculation_mode.addItems(("Una sección transversal (ST básica)", "Múltiples secciones transversales"))
        self.multi_direction = QComboBox(self.multi_box)
        self.multi_direction.addItems(("Aguas arriba", "Aguas abajo", "Aguas arriba y aguas abajo"))
        self.multi_spacing = QDoubleSpinBox(self.multi_box)
        self.multi_spacing.setRange(1.0, 10000.0)
        self.multi_spacing.setDecimals(2)
        self.multi_spacing.setValue(20.0)
        self.multi_spacing.setSuffix(" m")
        self.multi_count = QSpinBox(self.multi_box)
        self.multi_count.setRange(1, 100)
        self.multi_count.setValue(5)
        self.multi_manning_mode = QComboBox(self.multi_box)
        self.multi_manning_mode.addItems((
            "Rugosidad (n) común para todas las ST",
            "Rugosidad (n) individual para cada ST",
        ))
        self.multi_manning_table = QTableWidget(0, 6, self.multi_box)
        self.multi_manning_table.setHorizontalHeaderLabels((
            "ST", "Abscisa (m)", "n Manning",
            "ST", "Abscisa (m)", "n Manning",
        ))
        self.multi_manning_table.horizontalHeader().setStretchLastSection(False)
        self.multi_manning_table.verticalHeader().setVisible(False)
        self.multi_manning_table.verticalHeader().setDefaultSectionSize(22)
        self.multi_manning_table.setMinimumHeight(92)
        self.multi_manning_table.setMaximumHeight(168)

        self.minor_losses_box = QGroupBox("Pérdidas singulares", self.multi_box)
        minor_grid = QGridLayout(self.minor_losses_box)
        minor_grid.setContentsMargins(7, 7, 7, 7)
        self.k_contraction = QDoubleSpinBox(self.minor_losses_box)
        self.k_contraction.setRange(0.0, 5.0)
        self.k_contraction.setDecimals(3)
        self.k_contraction.setSingleStep(0.05)
        self.k_contraction.setValue(0.10)
        self.k_expansion = QDoubleSpinBox(self.minor_losses_box)
        self.k_expansion.setRange(0.0, 5.0)
        self.k_expansion.setDecimals(3)
        self.k_expansion.setSingleStep(0.05)
        self.k_expansion.setValue(0.30)
        minor_grid.addWidget(QLabel("K contracción:", self.minor_losses_box), 0, 0)
        minor_grid.addWidget(self.k_contraction, 0, 1)
        self.k_contraction_help = QLabel('<a href="contraction">guía práctica</a>', self.minor_losses_box)
        self.k_contraction_help.setTextFormat(Qt.RichText)
        self.k_contraction_help.setTextInteractionFlags(Qt.TextBrowserInteraction)
        self.k_contraction_help.setOpenExternalLinks(False)
        self.k_contraction_help.linkActivated.connect(
            lambda _link: self._show_minor_loss_guidance("contraction")
        )
        minor_grid.addWidget(self.k_contraction_help, 0, 2)
        minor_grid.addWidget(QLabel("K expansión:", self.minor_losses_box), 1, 0)
        minor_grid.addWidget(self.k_expansion, 1, 1)
        self.k_expansion_help = QLabel('<a href="expansion">guía práctica</a>', self.minor_losses_box)
        self.k_expansion_help.setTextFormat(Qt.RichText)
        self.k_expansion_help.setTextInteractionFlags(Qt.TextBrowserInteraction)
        self.k_expansion_help.setOpenExternalLinks(False)
        self.k_expansion_help.linkActivated.connect(
            lambda _link: self._show_minor_loss_guidance("expansion")
        )
        minor_grid.addWidget(self.k_expansion_help, 1, 2)
        minor_note = QLabel("Valores por defecto; 0,10 / 0,30 para paso estándar", self.minor_losses_box)
        minor_note.setWordWrap(True)
        minor_grid.addWidget(minor_note, 2, 0, 1, 3)

        multi_form.addRow("Modo:", self.calculation_mode)
        multi_form.addRow("Dirección:", self.multi_direction)
        station_parameters_row = QWidget(self.multi_box)
        station_parameters_layout = QHBoxLayout(station_parameters_row)
        station_parameters_layout.setContentsMargins(0, 0, 0, 0)
        station_parameters_layout.setSpacing(7)
        station_parameters_layout.addWidget(
            QLabel("Número de ST por sentido:", station_parameters_row)
        )
        station_parameters_layout.addWidget(self.multi_count)
        station_parameters_layout.addSpacing(10)
        station_parameters_layout.addWidget(
            QLabel("Equidistancia entre ST:", station_parameters_row)
        )
        station_parameters_layout.addWidget(self.multi_spacing)
        station_parameters_layout.addStretch(1)
        multi_form.addRow(station_parameters_row)
        multi_form.addRow("Rugosidad en ST múltiples:", self.multi_manning_mode)
        multi_table_row = QWidget(self.multi_box)
        multi_table_layout = QHBoxLayout(multi_table_row)
        multi_table_layout.setContentsMargins(0, 0, 0, 0)
        multi_table_layout.setSpacing(8)
        multi_table_layout.addWidget(self.multi_manning_table, 3)
        multi_table_layout.addWidget(self.minor_losses_box, 2)
        multi_form.addRow(multi_table_row)
        self.calculation_mode.currentIndexChanged.connect(self._update_multi_controls)
        self.multi_direction.currentIndexChanged.connect(self._refresh_multi_manning_table)
        self.multi_count.valueChanged.connect(self._refresh_multi_manning_table)
        self.multi_manning_mode.currentIndexChanged.connect(self._update_multi_manning_controls)
        self.manning.valueChanged.connect(self._refresh_multi_manning_defaults)
        left.addWidget(self.multi_box)

        # Compact bottom action row: mixed-flow activation occupies the former
        # lower-left folder-button position without consuming any extra height.
        tool14_action_row = QWidget(self._controls_panel)
        tool14_action_layout = QHBoxLayout(tool14_action_row)
        tool14_action_layout.setContentsMargins(0, 0, 0, 0)
        tool14_action_layout.setSpacing(4)
        compact_h = 24
        self.mixed_regime_button = QPushButton("Régimen mixto + resalto", tool14_action_row)
        self.mixed_regime_button.setCheckable(True)
        self.mixed_regime_button.setChecked(False)
        self.mixed_regime_button.setFixedHeight(compact_h)
        self.mixed_regime_button.setToolTip(
            "Activa/desactiva el cálculo de régimen mixto con detección de resalto hidráulico. "
            "Use ⚙ para configurar los criterios avanzados."
        )
        self.mixed_regime_button.toggled.connect(self._on_mixed_regime_toggled)
        self.mixed_regime_settings_button = QPushButton("⚙", tool14_action_row)
        self.mixed_regime_settings_button.setFixedSize(28, compact_h)
        self.mixed_regime_settings_button.setToolTip("Configurar detección y cálculo profesional del resalto hidráulico")
        self.mixed_regime_settings_button.clicked.connect(self._show_mixed_regime_settings)
        tool14_action_layout.addWidget(self.mixed_regime_button)
        tool14_action_layout.addWidget(self.mixed_regime_settings_button)
        tool14_action_layout.addStretch(1)
        self.open_folder_button = QPushButton("Abrir carpeta", tool14_action_row)
        self.open_folder_button.setFixedHeight(compact_h)
        self.open_folder_button.setToolTip(
            "Abrir el directorio de trabajo y resultados hidráulicos"
        )
        self.open_folder_button.clicked.connect(self._open_output_folder)
        tool14_action_layout.addWidget(self.open_folder_button)
        left.addWidget(tool14_action_row)

        left.addStretch(1)

        self._results_above_status = QWidget(self._graphics_panel)
        results_above_layout = QVBoxLayout(self._results_above_status)
        results_above_layout.setContentsMargins(0, 0, 0, 0)
        results_above_layout.setSpacing(6)

        self.view_tabs = QTabWidget(self._results_above_status)
        self.profile_tab = QWidget(self.view_tabs)
        profile_tab_layout = QVBoxLayout(self.profile_tab)
        profile_tab_layout.setContentsMargins(4, 4, 4, 4)
        profile_tab_layout.setSpacing(4)
        profile_navigation = QHBoxLayout()
        self.downstream_profile_button = QPushButton("◀ Aguas abajo", self.profile_tab)
        self.downstream_profile_button.setToolTip("Mostrar la sección transversal inmediatamente aguas abajo")
        self.downstream_profile_button.clicked.connect(self._show_downstream_profile)
        self.downstream_profile_button.setEnabled(False)
        self.profile_station_label = QLabel("ST0", self.profile_tab)
        self.profile_station_label.setAlignment(Qt.AlignCenter)
        self.profile_station_label.setStyleSheet("QLabel {font-weight:600; color:#294957;}")
        self.upstream_profile_button = QPushButton("Aguas arriba ▶", self.profile_tab)
        self.upstream_profile_button.setToolTip("Mostrar la sección transversal inmediatamente aguas arriba")
        self.upstream_profile_button.clicked.connect(self._show_upstream_profile)
        self.upstream_profile_button.setEnabled(False)
        profile_navigation.addWidget(self.downstream_profile_button)
        profile_navigation.addWidget(self.upstream_profile_button)
        profile_navigation.addSpacing(10)
        profile_navigation.addWidget(self.profile_station_label)
        profile_navigation.addStretch(1)
        self.velocity_distribution_check = QCheckBox("Distribución Velocidad", self.profile_tab)
        self.velocity_distribution_check.setChecked(False)
        self.velocity_map_check = QCheckBox("Mapa velocidad", self.profile_tab)
        self.velocity_map_check.setChecked(True)
        self.velocity_profile_check = QCheckBox("Perfil horizontal", self.profile_tab)
        self.velocity_profile_check.setChecked(True)
        self.velocity_map_check.setVisible(False)
        self.velocity_profile_check.setVisible(False)
        profile_tab_layout.addLayout(profile_navigation)
        velocity_options = QHBoxLayout()
        velocity_options.addWidget(self.velocity_distribution_check)
        velocity_options.addWidget(self.velocity_map_check)
        velocity_options.addWidget(self.velocity_profile_check)
        velocity_options.addStretch()
        profile_tab_layout.addLayout(velocity_options)
        profile_graphics_layout = QHBoxLayout()
        profile_graphics_layout.setContentsMargins(0, 0, 0, 0)
        profile_graphics_layout.setSpacing(6)
        self.plot = SectionPlotWidget(self.profile_tab)
        self.profile_neighbor_previews = SectionPairPreviewWidget(self.profile_tab)
        profile_graphics_layout.addWidget(self.plot, 3)
        profile_graphics_layout.addWidget(self.profile_neighbor_previews, 1)
        profile_tab_layout.addLayout(profile_graphics_layout, 1)
        self.plot.pointClicked.connect(self._on_plot_point_clicked)
        self.velocity_distribution_check.toggled.connect(self._toggle_velocity_distribution)
        self.velocity_map_check.toggled.connect(self.plot.set_velocity_map_enabled)
        self.velocity_profile_check.toggled.connect(self.plot.set_velocity_profile_enabled)

        self.perspective_tab = QWidget(self.view_tabs)
        perspective_layout = QVBoxLayout(self.perspective_tab)
        perspective_layout.setContentsMargins(4, 4, 4, 4)
        perspective_layout.setSpacing(3)
        perspective_controls = QGridLayout()
        self.surface_free_check = QCheckBox("Superficie libre", self.perspective_tab)
        self.surface_free_check.setChecked(True)
        self.terrain_smoothing_check = QCheckBox("Suavizar terreno", self.perspective_tab)
        self.terrain_smoothing_check.setChecked(True)
        self.plan_view_check = QCheckBox("Vista en planta", self.perspective_tab)
        self.plan_view_check.setChecked(False)
        self.qgis_flow_animation_check = QCheckBox("Animación flujo en QGIS", self.perspective_tab)
        self.qgis_flow_animation_check.setChecked(False)
        perspective_controls.addWidget(self.surface_free_check, 0, 0)
        perspective_controls.addWidget(self.terrain_smoothing_check, 0, 1)
        perspective_controls.addWidget(self.plan_view_check, 0, 2)
        perspective_controls.addWidget(self.qgis_flow_animation_check, 1, 0)
        self.perspective_velocity_distribution_check = QCheckBox("Distribución de velocidad", self.perspective_tab)
        self.perspective_velocity_distribution_check.setChecked(False)
        self.perspective_velocity_distribution_check.setToolTip(
            "Mostrar la distribución 1D de velocidad en Vista 3D/planta y sincronizar la capa temática en QGIS"
        )
        perspective_controls.addWidget(self.perspective_velocity_distribution_check, 1, 1)
        self.perspective_section_names_check = QCheckBox("Nombre ST", self.perspective_tab)
        self.perspective_section_names_check.setChecked(True)
        self.perspective_section_names_check.setToolTip("Mostrar u ocultar las etiquetas con el nombre de las ST en Vista 3D")
        perspective_controls.addWidget(self.perspective_section_names_check, 1, 2)
        perspective_layout.addLayout(perspective_controls)
        self.perspective_3d = Perspective3DWidget(self.perspective_tab)
        perspective_layout.addWidget(self.perspective_3d, 1)

        # The former "Resultados por ST" page is now the single longitudinal
        # workspace: table + Abscisado/Cota graph + its visibility controls.
        # This removes the duplicated standalone longitudinal tab.
        self.results_tab = QWidget(self.view_tabs)
        results_tab_layout = QVBoxLayout(self.results_tab)
        results_tab_layout.setContentsMargins(4, 4, 4, 4)
        results_tab_layout.setSpacing(4)
        self.st_results_table = QTableWidget(0, 10, self.results_tab)
        self.st_results_table.setHorizontalHeaderLabels((
            "ST\n", "Abscisado\n(m)", "n Manning\n", "Fondo\n(m)", "Cota agua\n(m)", "Calado\n(m)",
            "Velocidad\n(m/s)", "Froude\n", "Tensión τ\n(N/m²)", "Método\n"
        ))
        self.st_results_table.setAlternatingRowColors(True)
        self.st_results_table.verticalHeader().setVisible(False)
        self.st_results_table.horizontalHeader().setMinimumHeight(42)
        self.st_results_table.horizontalHeader().setStretchLastSection(True)
        self.st_results_table.setMinimumHeight(120)
        results_tab_layout.addWidget(self.st_results_table, 1)
        self.results_longitudinal_plot = LongitudinalPlotWidget(self.results_tab, tight_end_bounds=True)
        self.results_longitudinal_plot.setMinimumHeight(135)
        results_tab_layout.addWidget(self.results_longitudinal_plot, 2)
        longitudinal_controls = QHBoxLayout()
        longitudinal_controls.setContentsMargins(0, 0, 4, 0)
        longitudinal_controls.setSpacing(10)
        longitudinal_controls.addStretch(1)
        self.longitudinal_bed_check = QCheckBox("Fondo/talweg", self.results_tab)
        self.longitudinal_bed_check.setChecked(True)
        self.longitudinal_water_check = QCheckBox("Lámina de agua", self.results_tab)
        self.longitudinal_water_check.setChecked(True)
        self.longitudinal_station_names_check = QCheckBox("Nombre ST", self.results_tab)
        self.longitudinal_station_names_check.setChecked(True)
        self.longitudinal_water_labels_check = QCheckBox("Cota de Agua (m)", self.results_tab)
        self.longitudinal_water_labels_check.setChecked(True)
        longitudinal_controls.addWidget(self.longitudinal_bed_check)
        longitudinal_controls.addWidget(self.longitudinal_water_check)
        longitudinal_controls.addWidget(self.longitudinal_station_names_check)
        longitudinal_controls.addWidget(self.longitudinal_water_labels_check)
        results_tab_layout.addLayout(longitudinal_controls)
        # Compatibility alias for internal/legacy code: there is now only one
        # longitudinal plot widget and it lives on the renamed results page.
        self.longitudinal_plot = self.results_longitudinal_plot

        self.longitudinal_bed_check.toggled.connect(self.results_longitudinal_plot.set_show_bed)
        self.longitudinal_water_check.toggled.connect(self.results_longitudinal_plot.set_show_water)
        self.longitudinal_station_names_check.toggled.connect(self.results_longitudinal_plot.set_show_station_names)
        self.longitudinal_water_labels_check.toggled.connect(self.results_longitudinal_plot.set_show_water_labels)
        self.surface_free_check.toggled.connect(self.perspective_3d.set_show_water_surface)
        self.perspective_velocity_distribution_check.toggled.connect(self._toggle_3d_velocity_distribution)
        self.perspective_section_names_check.toggled.connect(self.perspective_3d.set_show_section_labels)
        self.terrain_smoothing_check.toggled.connect(self.perspective_3d.set_smooth_terrain)
        self.plan_view_check.toggled.connect(self.perspective_3d.set_plan_view)
        self.qgis_flow_animation_check.toggled.connect(self._toggle_qgis_flow_animation)

        self.view_tabs.addTab(self.profile_tab, "Perfil Transversal")
        self.view_tabs.addTab(self.results_tab, "Perfil longitudinal")
        self.view_tabs.addTab(self.perspective_tab, "Vista 3D")
        self._setup_graph_context_menus()
        results_above_layout.addWidget(self.view_tabs, 2)

        self.metrics_box = QGroupBox("Resultados hidráulicos", self._results_above_status)
        self.metrics_layout = QVBoxLayout(self.metrics_box)
        self.metrics = QTableWidget(0, 2, self.metrics_box)
        self.metrics.setHorizontalHeaderLabels(("Variable", "Resultado"))
        self.metrics.horizontalHeader().setStretchLastSection(True)
        self.metrics.horizontalHeader().resizeSection(0, 285)
        self.metrics.verticalHeader().setVisible(False)
        self.metrics.setAlternatingRowColors(True)
        self.metrics.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.metrics_layout.addWidget(self.metrics)
        results_above_layout.addWidget(self.metrics_box)
        right.addWidget(self._results_above_status)

        self.status = QTextBrowser(self._graphics_panel)
        self.status.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.status.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.status.document().setDocumentMargin(4)
        self.status.setPlaceholderText("Aquí aparecerán las comprobaciones y advertencias del cálculo.")
        right.addWidget(self.status)
        right.addStretch(1)

        bottom = QHBoxLayout()
        self.run_button = QPushButton("Informe", self)
        run_font = QFont(self.run_button.font())
        run_font.setBold(True)
        self.run_button.setFont(run_font)
        # 90% of the former 38 px height, with a calm light-blue background.
        self.run_button.setFixedHeight(int(round(38 * 0.90)))
        self.run_button.setMinimumWidth(max(150, self.run_button.sizeHint().width() + 18))
        self.run_button.setStyleSheet(
            "QPushButton {background:#cfefff; border:1px solid #65abc6; border-radius:5px; padding:2px 12px;}"
            "QPushButton:hover {background:#bfe8fb;}"
            "QPushButton:pressed {background:#abdff5;}"
            "QPushButton:disabled {background:#e7f3f7; color:#78909a;}"
        )
        self.run_button.setToolTip("Genera y abre el informe web de la configuración hidráulica actual. Los cambios válidos del diálogo se recalculan y actualizan en QGIS automáticamente.")
        self.run_button.clicked.connect(self._run)
        close = QPushButton("Cerrar", self)
        close.clicked.connect(self.close)
        bottom.addStretch(1)
        bottom.addWidget(self.run_button)
        bottom.addWidget(close)
        main.addLayout(bottom)
        self._update_outlet_mode()
        self._update_hydraulic_mode()
        self._update_multi_controls()
        self._refresh_multi_manning_table()
        self._update_multi_manning_controls()
        self._fit_metrics_height()
        self._fit_status_height()
        QTimer.singleShot(0, self._align_status_with_multiple_section)
        QTimer.singleShot(0, self._fit_dialog_height_to_contents)

    def _fit_metrics_height(self):
        """Fit the hydraulic-results group exactly to its visible table rows."""
        header_height = self.metrics.horizontalHeader().height()
        rows_height = sum(
            self.metrics.rowHeight(row) for row in range(self.metrics.rowCount())
        )
        table_height = header_height + rows_height + 2 * self.metrics.frameWidth() + 2
        self.metrics.setFixedHeight(max(28, table_height))
        self.metrics_box.setFixedHeight(self.metrics_box.sizeHint().height())

    def _fit_status_height(self):
        """Fit the compact information box to its naturally wrapped text."""
        viewport_width = max(1, self.status.viewport().width())
        self.status.document().setTextWidth(viewport_width)
        content_height = int(math.ceil(self.status.document().size().height()))
        self.status.setFixedHeight(
            max(32, content_height + 2 * self.status.frameWidth() + 2)
        )

    def _align_status_with_multiple_section(self):
        """Align the status top edge with the bottom edge of the multiple-ST box."""
        if not hasattr(self, "multi_box") or not hasattr(
            self, "_results_above_status"
        ):
            return
        target_height = int(self.multi_box.geometry().y() + self.multi_box.height())
        if target_height <= 0:
            return
        self._results_above_status.setFixedHeight(target_height)

    def _fit_dialog_height_to_contents(self):
        """Choose a sensible initial height without blocking later manual resizing."""
        if self._fitting_dialog_height or self.layout() is None or self._initial_dialog_fit_done:
            return
        self._fitting_dialog_height = True
        try:
            self.layout().activate()
            target_height = max(520, int(self.sizeHint().height()))
            screen = None
            try:
                screen = QApplication.screenAt(self.frameGeometry().center())
            except Exception:  # pylint: disable=broad-except
                screen = None
            screen = screen or QApplication.primaryScreen()
            if screen is not None:
                frame_extra = max(0, self.frameGeometry().height() - self.geometry().height())
                target_height = min(
                    target_height,
                    max(520, screen.availableGeometry().height() - frame_extra - 16),
                )
            self.resize(max(900, self.width()), target_height)
            self._initial_dialog_fit_done = True
        finally:
            self._fitting_dialog_height = False

    def showEvent(self, event):  # pylint: disable=invalid-name
        super().showEvent(event)
        QTimer.singleShot(0, self._fit_metrics_height)
        QTimer.singleShot(0, self._fit_status_height)
        QTimer.singleShot(0, self._align_status_with_multiple_section)
        QTimer.singleShot(0, self._fit_dialog_height_to_contents)

    def resizeEvent(self, event):  # pylint: disable=invalid-name
        super().resizeEvent(event)
        QTimer.singleShot(0, self._fit_status_height)
        QTimer.singleShot(0, self._align_status_with_multiple_section)

    def _setup_graph_context_menus(self):
        """Install the same export menu on every graphical/result tab."""
        targets = (
            self.profile_tab,
            self.perspective_3d,
            self.st_results_table,
            self.st_results_table.viewport(),
        )
        for target in targets:
            target.setContextMenuPolicy(Qt.CustomContextMenu)
            target.customContextMenuRequested.connect(
                lambda position, source=target: self._show_graph_context_menu(
                    source, position
                )
            )

    def _show_graph_context_menu(self, source, position):
        """Offer image, clipboard and complete Excel exports for the active tab."""
        menu = QMenu(self)
        save_image = menu.addAction("Guardar como imagen")
        copy_image = menu.addAction("Copiar")
        menu.addSeparator()
        export_xls = menu.addAction("Exportar a XLSX")
        selected = menu.exec_(source.mapToGlobal(position))
        if selected == save_image:
            self._save_current_tab_image()
        elif selected == copy_image:
            self._copy_current_tab_image()
        elif selected == export_xls:
            self._export_all_to_xls()

    def _current_tab_title(self):
        index = self.view_tabs.currentIndex()
        return self.view_tabs.tabText(index) if index >= 0 else "Grafico"

    @staticmethod
    def _safe_filename(value):
        value = re.sub(r"[^0-9A-Za-zÁÉÍÓÚÜÑáéíóúüñ_-]+", "_", str(value or ""))
        return value.strip("_") or "Grafico"

    def _default_export_directory(self):
        try:
            directory = self._hydraulics_output_directory(create=True)
            if directory and os.path.isdir(directory):
                return directory
        except OSError:
            pass
        dem_directory = os.path.dirname(
            self._normalized_local_path(self.dem_path.text())
        )
        return dem_directory if dem_directory and os.path.isdir(dem_directory) else ""

    def _current_tab_pixmap(self):
        page = self.view_tabs.currentWidget()
        if page is None:
            raise HydraulicComputationError("No hay una pestaña visible para exportar.")
        pixmap = page.grab()
        if pixmap.isNull():
            raise HydraulicComputationError("No se ha podido capturar la pestaña visible.")
        return pixmap

    def _save_current_tab_image(self):
        """Save exactly what is visible in the selected graph tab."""
        try:
            stamp = time.strftime("%Y%m%d_%H%M%S")
            filename = "13_Hidraulica_{}_{}.png".format(
                self._safe_filename(self._current_tab_title()), stamp
            )
            suggested = os.path.join(self._default_export_directory(), filename)
            path, _selected_filter = QFileDialog.getSaveFileName(
                self,
                "Guardar gráfico como imagen",
                suggested,
                "Imagen PNG (*.png);;Imagen JPEG (*.jpg *.jpeg)",
            )
            if not path:
                return
            if not os.path.splitext(path)[1]:
                path += ".png"
                if os.path.exists(path) and QMessageBox.question(self, "Guardar imagen", "¿Reemplazar el archivo existente?", QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
                    return
            if not self._current_tab_pixmap().save(path):
                raise HydraulicComputationError(
                    "No se ha podido guardar la imagen seleccionada."
                )
            self.iface.messageBar().pushSuccess(
                "13. Hidráulica", "Imagen guardada: {}".format(path)
            )
        except Exception as exc:  # pylint: disable=broad-except
            QMessageBox.critical(self, "13. Hidráulica", str(exc))

    def _copy_current_tab_image(self):
        """Copy the active graph/result tab as an image to the system clipboard."""
        try:
            QApplication.clipboard().setPixmap(self._current_tab_pixmap())
            self.iface.messageBar().pushSuccess(
                "13. Hidráulica",
                "La pestaña «{}» se ha copiado como imagen.".format(
                    self._current_tab_title()
                ),
            )
        except Exception as exc:  # pylint: disable=broad-except
            QMessageBox.critical(self, "13. Hidráulica", str(exc))

    @staticmethod
    def _plain_text(value):
        """Flatten rich Qt text for tabular exports."""
        text = str(value or "")
        text = re.sub(r"<[^>]*>", "", text)
        return html.unescape(text).replace("\u00a0", " ").strip()

    @classmethod
    def _widget_export_text(cls, widget):
        if widget is None:
            return ""
        if hasattr(widget, "text"):
            return cls._plain_text(widget.text())
        if hasattr(widget, "toPlainText"):
            return str(widget.toPlainText()).strip()
        return cls._plain_text(widget)

    @classmethod
    def _table_export_rows(cls, table):
        """Extract headers and values, including QLabel-backed rich cells."""
        headers = []
        for column in range(table.columnCount()):
            item = table.horizontalHeaderItem(column)
            headers.append(item.text() if item is not None else "Columna {}".format(column + 1))
        rows = [headers]
        for row in range(table.rowCount()):
            values = []
            for column in range(table.columnCount()):
                cell_widget = table.cellWidget(row, column)
                if cell_widget is not None:
                    values.append(cls._widget_export_text(cell_widget))
                    continue
                item = table.item(row, column)
                values.append(item.text() if item is not None else "")
            rows.append(values)
        return rows

    @staticmethod
    def _point_coordinates(point):
        if point is None:
            return "", ""
        try:
            return float(point.x()), float(point.y())
        except (AttributeError, TypeError, ValueError):
            return "", ""

    @staticmethod
    def _xlsx_serializable(value):
        if value is None:
            return ""
        if isinstance(value, bool):
            return "Sí" if value else "No"
        if isinstance(value, (dict, list, tuple)):
            return json.dumps(value, ensure_ascii=False, default=str)
        return value

    def _excel_export_sheets(self):
        """Collect configuration and all calculated numeric/geographic information."""
        last = self.last_results or {}
        metadata = last.get("metadata") or {}
        paths = last.get("paths") or {}
        sections = list(self._profile_sections or last.get("sections") or [])
        point_x, point_y = self._point_coordinates(self._closure_point)
        crs_text = ""
        if self._profile_crs is not None:
            try:
                crs_text = self._profile_crs.authid()
            except AttributeError:
                crs_text = str(self._profile_crs)

        configuration = [
            ["Parámetro", "Valor"],
            ["Aplicación", "HidroCAUMAX · 13. Hidráulica"],
            ["Procedencia", "UVa-Hidrología 42173 · H13 v0.9.785"],
            ["Fecha y hora de exportación", time.strftime("%d/%m/%Y %H:%M:%S")],
            ["Pestaña visible", self._current_tab_title()],
            ["Modo de cálculo", self.calculation_mode.currentText()],
            ["Tipo de cálculo", self.hydraulic_prediction_mode.currentText()],
            ["MDT utilizado", self.dem_path.text().strip()],
            ["Directorio de trabajo", self.output_directory.text().strip()],
            ["Directorio de resultados HIDRÁULICA", self._hydraulics_output_directory(create=False)],
            ["Red de drenaje Sector", self.network_path.text().strip()],
            ["Punto de estudio", self.outlet_mode.currentText()],
            ["Archivo o capa puntual", self.outlet_path.text().strip()],
            ["Punto picado X", point_x],
            ["Punto picado Y", point_y],
            ["CRS de perfiles", crs_text],
            ["Anchura total corte de la ST (m)", self.section_width.value()],
            ["Equidistancia entre puntos (m)", self.sample_spacing.value()],
            ["Caudal de cálculo Q (m³/s)", self.discharge.value()],
            ["Cota de agua dada (m)", self.water_level_input.value()],
            ["Rugosidad de Manning n", self.manning.value()],
            ["Distancia para calcular pendiente J (m)", self.slope_reach.value()],
            ["Pendiente longitudinal indicada", self.manual_slope.isChecked()],
            ["Pendiente longitudinal J (m/m)", self.slope_ratio.value()],
            ["Dirección de ST múltiples", self.multi_direction.currentText()],
            ["Número de ST por sentido", self.multi_count.value()],
            ["Equidistancia entre ST (m)", self.multi_spacing.value()],
            ["Modo de rugosidad múltiple", self.multi_manning_mode.currentText()],
            ["K contracción", self.k_contraction.value()],
            ["K expansión", self.k_expansion.value()],
            ["Régimen mixto + resalto", self._mixed_regime_enabled],
            ["Modo de resalto", self._mixed_regime_config.get("mode", "auto")],
            ["Tolerancia cierre momento", self._mixed_regime_config.get("momentum_tolerance", 0.08)],
            ["Fr supercrítico mínimo", self._mixed_regime_config.get("fr_super_min", 1.05)],
            ["Fr subcrítico máximo", self._mixed_regime_config.get("fr_sub_max", 0.95)],
            ["ST mostrada", self.profile_station_label.text()],
        ]

        result_keys = sorted(
            {
                str(key)
                for section in sections
                for key in (section.get("result") or {}).keys()
            }
        )
        section_headers = [
            "ST", "Distancia firmada (m)", "Distancia longitudinal (m)", "Abscisado desde aguas abajo (m)",
            "Centro X", "Centro Y", "Manning n", "Pendiente J (m/m)",
            "Condición de contorno",
        ] + ["Resultado · {}".format(key) for key in result_keys]
        section_rows = [section_headers]
        longitudinal_rows = [[
            "ST", "Distancia firmada (m)", "Distancia longitudinal (m)", "Abscisado desde aguas abajo (m)",
            "Fondo (m)", "Cota de agua (m)", "Calado (m)", "Caudal (m³/s)",
            "Manning n", "Pendiente J (m/m)", "Velocidad (m/s)", "Froude",
            "Área mojada (m²)", "Anchura de agua (m)", "Radio hidráulico (m)",
            "Perímetro mojado (m)", "Tensión cortante (N/m²)",
            "Potencia hidráulica (W/m²)", "Carga de energía (m)", "Método",
        ]]
        profile_rows = [[
            "ST", "Índice", "Distancia transversal (m)", "Cota terreno (m)",
            "Cota de agua (m)", "Profundidad local (m)", "X mapa", "Y mapa",
        ]]
        wetted_rows = [["ST", "Índice", "Distancia transversal (m)", "Cota (m)"]]
        water_map_rows = [["ST", "Índice", "X mapa", "Y mapa"]]

        for section in sections:
            result = section.get("result") or {}
            center_x, center_y = self._point_coordinates(section.get("center"))
            section_rows.append([
                section.get("id", ""), section.get("signed_m", ""),
                section.get("longitudinal_m", ""), section.get("abscissa_m", section.get("longitudinal_m", "")), center_x, center_y,
                section.get("manning_n", metadata.get("manning", "")),
                section.get("slope", metadata.get("slope", "")),
                section.get("boundary_condition", ""),
            ] + [self._xlsx_serializable(result.get(key)) for key in result_keys])

            longitudinal_rows.append([
                section.get("id", ""), section.get("signed_m", ""),
                section.get("longitudinal_m", ""), section.get("abscissa_m", section.get("longitudinal_m", "")), result.get("bed_elevation", ""),
                result.get("water_level", ""), result.get("depth", ""),
                result.get("discharge", metadata.get("discharge", "")),
                section.get("manning_n", metadata.get("manning", "")),
                section.get("slope", metadata.get("slope", "")),
                result.get("velocity", ""), result.get("froude", ""),
                result.get("area", ""), result.get("top_width", ""),
                result.get("hydraulic_radius", ""), result.get("wetted_perimeter", ""),
                result.get("shear_stress", ""), result.get("stream_power", ""),
                result.get("energy_head", ""), result.get("step_method", ""),
            ])

            profile = list(section.get("profile") or [])
            map_points = list(section.get("map_points") or [])
            water_level = result.get("water_level")
            for index, profile_point in enumerate(profile):
                distance, elevation = profile_point[:2]
                map_x, map_y = self._point_coordinates(
                    map_points[index] if index < len(map_points) else None
                )
                local_depth = ""
                if water_level is not None:
                    local_depth = max(0.0, float(water_level) - float(elevation))
                profile_rows.append([
                    section.get("id", ""), index, distance, elevation,
                    water_level if water_level is not None else "", local_depth,
                    map_x, map_y,
                ])
            for index, wet_point in enumerate(result.get("wet") or []):
                wetted_rows.append([
                    section.get("id", ""), index, wet_point[0], wet_point[1]
                ])
            for index, map_point in enumerate(section.get("water_map") or []):
                map_x, map_y = self._point_coordinates(map_point)
                water_map_rows.append([section.get("id", ""), index, map_x, map_y])

        metadata_rows = [["Clave", "Valor"]] + [
            [key, self._xlsx_serializable(value)]
            for key, value in sorted(metadata.items(), key=lambda item: str(item[0]))
        ]
        path_rows = [["Producto", "Ruta"]] + [
            [key, value]
            for key, value in sorted(paths.items(), key=lambda item: str(item[0]))
        ]
        status_rows = [["Información del cálculo"], [self.status.toPlainText().strip()]]

        sheets = [
            ("Configuración", configuration),
            ("Resumen hidráulico", self._table_export_rows(self.metrics)),
            ("Rugosidades", self._table_export_rows(self.multi_manning_table)),
            ("Resultados visibles ST", self._table_export_rows(self.st_results_table)),
            ("Resultados completos ST", section_rows),
            ("Perfil longitudinal", longitudinal_rows),
            ("Puntos de perfiles", profile_rows),
            ("Contorno mojado", wetted_rows),
            ("Lámina en planta", water_map_rows),
            ("Metadatos", metadata_rows),
            ("Archivos generados", path_rows),
            ("Información", status_rows),
        ]
        index_rows = [["Hoja", "Contenido"]] + [
            [name, "Datos exportados por 13. Hidráulica"] for name, _rows in sheets
        ]
        return [("Índice", index_rows)] + sheets

    @staticmethod
    def _xlsx_column_name(index):
        name = ""
        value = int(index)
        while value > 0:
            value, remainder = divmod(value - 1, 26)
            name = chr(65 + remainder) + name
        return name

    @classmethod
    def _xlsx_text(cls, value):
        value = cls._xlsx_serializable(value)
        text = str(value)
        text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", text)
        # Excel limits cell text to 32,767 characters. Detailed profile and wet
        # geometry remain complete in their dedicated point-by-point sheets.
        return text if len(text) <= 32767 else text[:32766] + "…"

    @classmethod
    def _xlsx_cell_xml(cls, value, row, column, header=False):
        reference = "{}{}".format(cls._xlsx_column_name(column), row)
        style = ' s="1"' if header else ""
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            numeric = float(value)
            if math.isfinite(numeric):
                rendered = str(int(value)) if isinstance(value, int) else repr(numeric)
                return '<c r="{}"{}><v>{}</v></c>'.format(reference, style, rendered)
        escaped = html.escape(cls._xlsx_text(value), quote=False)
        return '<c r="{}" t="inlineStr"{}><is><t xml:space="preserve">{}</t></is></c>'.format(
            reference, style, escaped
        )

    @classmethod
    def _xlsx_sheet_xml(cls, rows):
        rows = list(rows or [["Sin datos"]])
        if not rows:
            rows = [["Sin datos"]]
        column_count = max(1, max(len(row) for row in rows))
        row_count = max(1, len(rows))
        endpoint = "{}{}".format(cls._xlsx_column_name(column_count), row_count)
        widths = []
        for column in range(column_count):
            contents = [
                cls._xlsx_text(row[column]) if column < len(row) else ""
                for row in rows[:5000]
            ]
            widths.append(min(55, max(8, max([len(value) for value in contents] or [8]) + 2)))
        columns_xml = "".join(
            '<col min="{0}" max="{0}" width="{1}" customWidth="1"/>'.format(
                index + 1, width
            )
            for index, width in enumerate(widths)
        )
        row_xml = []
        for row_index, values in enumerate(rows, start=1):
            cells = "".join(
                cls._xlsx_cell_xml(value, row_index, column_index, row_index == 1)
                for column_index, value in enumerate(values, start=1)
            )
            row_xml.append('<row r="{}">{}</row>'.format(row_index, cells))
        frozen = (
            '<pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/>'
            if row_count > 1 else ""
        )
        auto_filter = '<autoFilter ref="A1:{}"/>'.format(endpoint) if row_count > 1 else ""
        return (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
            '<dimension ref="A1:{endpoint}"/><sheetViews><sheetView workbookViewId="0">{frozen}'
            '</sheetView></sheetViews><sheetFormatPr defaultRowHeight="15"/><cols>{columns}</cols>'
            '<sheetData>{rows}</sheetData>{filter}</worksheet>'
        ).format(
            endpoint=endpoint,
            frozen=frozen,
            columns=columns_xml,
            rows="".join(row_xml),
            filter=auto_filter,
        )

    @classmethod
    def _write_xlsx(cls, path, sheets):
        """Write a dependency-free XLSX workbook compatible with desktop Excel."""
        clean_sheets = []
        used_names = set()
        for fallback_index, (raw_name, rows) in enumerate(sheets, start=1):
            base = re.sub(r"[\\/*?:\[\]]", "_", str(raw_name or "Hoja {}".format(fallback_index)))[:31]
            base = base.strip() or "Hoja {}".format(fallback_index)
            name = base
            suffix = 2
            while name.casefold() in used_names:
                marker = "_{}".format(suffix)
                name = base[: 31 - len(marker)] + marker
                suffix += 1
            used_names.add(name.casefold())
            clean_sheets.append((name, list(rows or [["Sin datos"]])))

        content_overrides = "".join(
            '<Override PartName="/xl/worksheets/sheet{0}.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'.format(index)
            for index in range(1, len(clean_sheets) + 1)
        )
        content_types = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
            '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
            '<Override PartName="/docProps/core.xml" ContentType="application/vnd.openxmlformats-package.core-properties+xml"/>'
            '<Override PartName="/docProps/app.xml" ContentType="application/vnd.openxmlformats-officedocument.extended-properties+xml"/>'
            + content_overrides + '</Types>'
        )
        root_relationships = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
            '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties" Target="docProps/core.xml"/>'
            '<Relationship Id="rId3" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/extended-properties" Target="docProps/app.xml"/>'
            '</Relationships>'
        )
        workbook_sheets = "".join(
            '<sheet name="{}" sheetId="{}" r:id="rId{}"/>'.format(
                html.escape(name, quote=True), index, index
            )
            for index, (name, _rows) in enumerate(clean_sheets, start=1)
        )
        workbook = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
            'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
            '<bookViews><workbookView/></bookViews><sheets>{}</sheets></workbook>'
        ).format(workbook_sheets)
        workbook_relationships = "".join(
            '<Relationship Id="rId{0}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet{0}.xml"/>'.format(index)
            for index in range(1, len(clean_sheets) + 1)
        )
        workbook_relationships = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            + workbook_relationships
            + '<Relationship Id="rId{}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>'.format(len(clean_sheets) + 1)
            + '</Relationships>'
        )
        styles = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
            '<fonts count="2"><font><sz val="10"/><name val="Calibri"/></font>'
            '<font><b/><sz val="10"/><name val="Calibri"/></font></fonts>'
            '<fills count="3"><fill><patternFill patternType="none"/></fill>'
            '<fill><patternFill patternType="gray125"/></fill>'
            '<fill><patternFill patternType="solid"><fgColor rgb="FFD9EAF2"/><bgColor indexed="64"/></patternFill></fill></fills>'
            '<borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders>'
            '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
            '<cellXfs count="2"><xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>'
            '<xf numFmtId="0" fontId="1" fillId="2" borderId="0" xfId="0" applyFont="1" applyFill="1"/></cellXfs>'
            '<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles>'
            '</styleSheet>'
        )
        created = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        core = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
            'xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:dcterms="http://purl.org/dc/terms/" '
            'xmlns:dcmitype="http://purl.org/dc/dcmitype/" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">'
            '<dc:creator>HidroCAUMAX · 13. Hidráulica</dc:creator><cp:lastModifiedBy>HidroCAUMAX</cp:lastModifiedBy>'
            '<dcterms:created xsi:type="dcterms:W3CDTF">{0}</dcterms:created>'
            '<dcterms:modified xsi:type="dcterms:W3CDTF">{0}</dcterms:modified></cp:coreProperties>'
        ).format(created)
        titles = "".join('<vt:lpstr>{}</vt:lpstr>'.format(html.escape(name)) for name, _rows in clean_sheets)
        app = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/extended-properties" '
            'xmlns:vt="http://schemas.openxmlformats.org/officeDocument/2006/docPropsVTypes">'
            '<Application>HidroCAUMAX</Application><TitlesOfParts><vt:vector size="{}" baseType="lpstr">{}</vt:vector>'
            '</TitlesOfParts></Properties>'
        ).format(len(clean_sheets), titles)

        with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("[Content_Types].xml", content_types)
            archive.writestr("_rels/.rels", root_relationships)
            archive.writestr("xl/workbook.xml", workbook)
            archive.writestr("xl/_rels/workbook.xml.rels", workbook_relationships)
            archive.writestr("xl/styles.xml", styles)
            archive.writestr("docProps/core.xml", core)
            archive.writestr("docProps/app.xml", app)
            for index, (_name, rows) in enumerate(clean_sheets, start=1):
                archive.writestr(
                    "xl/worksheets/sheet{}.xml".format(index),
                    cls._xlsx_sheet_xml(rows),
                )

    def _export_all_to_xls(self):
        """Export the complete hydraulic session to a modern Excel workbook."""
        try:
            stamp = time.strftime("%Y%m%d_%H%M%S")
            filename = "13_Hidraulica_datos_completos_{}.xlsx".format(stamp)
            suggested = os.path.join(self._default_export_directory(), filename)
            path, _selected_filter = QFileDialog.getSaveFileName(
                self,
                "Exportar toda la información a XLSX",
                suggested,
                "Libro de Excel (*.xlsx)",
            )
            if not path:
                return
            if not path.lower().endswith(".xlsx"):
                path += ".xlsx"
                if os.path.exists(path) and QMessageBox.question(self, "Exportar Excel", "¿Reemplazar el archivo existente?", QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
                    return
            with tempfile.TemporaryDirectory(dir=os.path.dirname(os.path.abspath(path))) as stage:
                workbook = os.path.join(stage, "hidraulica.xlsx")
                self._write_xlsx(workbook, self._excel_export_sheets())
                os.replace(workbook, path)
            self.iface.messageBar().pushSuccess(
                "13. Hidráulica", "Datos completos exportados: {}".format(path)
            )
        except Exception as exc:  # pylint: disable=broad-except
            QMessageBox.critical(
                self,
                "13. Hidráulica",
                "No se ha podido exportar el libro Excel: {}".format(exc),
            )

    def _show_minor_loss_guidance(self, loss_kind):
        """Show concise engineering guidance for manual contraction/expansion K."""
        if str(loss_kind) == "contraction":
            title = "K de contracción · guía práctica"
            body = (
                "Use K para representar la pérdida adicional por aumento de la carga cinética entre ST.\n\n"
                "• Transición gradual y cauce relativamente uniforme: K ≈ 0,10 (valor general recomendado).\n"
                "• Contracción apreciable o cambio geométrico brusco: K ≈ 0,30.\n"
                "• Contracción muy abrupta/estructura: pueden requerirse valores mayores, con justificación.\n\n"
                "Compruebe el cambio real de geometría entre las ST contiguas. Evite aumentar K solo para forzar una cota calculada; si existen datos observados, calibre el valor."
            )
        else:
            title = "K de expansión · guía práctica"
            body = (
                "Use K para representar la pérdida adicional cuando disminuye la carga cinética y el flujo se expande entre ST.\n\n"
                "• Expansión gradual y cauce relativamente uniforme: K ≈ 0,30 (valor general recomendado).\n"
                "• Expansión apreciable o cambio geométrico brusco: K ≈ 0,50.\n"
                "• Expansión muy abrupta/estructura: pueden requerirse valores mayores, con justificación.\n\n"
                "La expansión suele producir más pérdida que la contracción. Compruebe la geometría de las ST y, si hay observaciones, calibre K."
            )
        QMessageBox.information(self, title, body)

    def _set_velocity_distribution_state(self, enabled, source="profile"):
        enabled = bool(enabled)
        if getattr(self, "_syncing_velocity_distribution", False):
            return
        self._syncing_velocity_distribution = True
        try:
            if source != "profile":
                self.velocity_distribution_check.blockSignals(True)
                self.velocity_distribution_check.setChecked(enabled)
                self.velocity_distribution_check.blockSignals(False)
            if source != "3d":
                self.perspective_velocity_distribution_check.blockSignals(True)
                self.perspective_velocity_distribution_check.setChecked(enabled)
                self.perspective_velocity_distribution_check.blockSignals(False)
            self.velocity_map_check.setVisible(enabled)
            self.velocity_profile_check.setVisible(enabled)
            self.plot.set_velocity_distribution_enabled(enabled)
            self.perspective_3d.set_show_velocity_distribution(enabled)
            if enabled and self._profile_sections:
                self._display_profile_section(self._profile_section_index)
            self._sync_qgis_water_visibility()
        finally:
            self._syncing_velocity_distribution = False

    def _toggle_velocity_distribution(self, enabled):
        self._set_velocity_distribution_state(enabled, source="profile")

    def _toggle_3d_velocity_distribution(self, enabled):
        self._set_velocity_distribution_state(enabled, source="3d")

    @staticmethod
    def _profile_station_description(section):
        signed_distance = float(section.get("signed_m", 0.0))
        if abs(signed_distance) <= 1e-9:
            return "{} · punto de estudio".format(section.get("id", "ST0"))
        direction = "aguas arriba" if signed_distance < 0 else "aguas abajo"
        return "{} · {:.2f} m {}".format(
            section.get("id", "ST"), abs(signed_distance), direction
        ).replace(".", ",")

    def _set_profile_sections(self, sections, crs, initial_id=None):
        """Install STs while preserving the section the user is currently viewing."""
        previous_section = None
        if getattr(self, "_profile_sections", None):
            previous_index = max(0, min(
                int(getattr(self, "_profile_section_index", 0)),
                len(self._profile_sections) - 1,
            ))
            previous_section = self._profile_sections[previous_index]

        self._profile_sections = sorted(
            list(sections or []),
            key=lambda section: float(section.get("signed_m", 0.0)),
        )
        self._profile_crs = crs

        target_id = str(initial_id) if initial_id is not None else (
            str(previous_section.get("id", "")) if previous_section else "ST0"
        )
        exact_index = next(
            (
                index
                for index, section in enumerate(self._profile_sections)
                if str(section.get("id", "")) == target_id
            ),
            None,
        )
        if exact_index is not None:
            self._profile_section_index = exact_index
        elif previous_section is not None and self._profile_sections:
            # If number/direction/equidistance removes the previous ID, keep the
            # nearest hydraulic location instead of jumping arbitrarily to ST0.
            previous_abscissa = float(
                previous_section.get(
                    "abscissa_m", previous_section.get("longitudinal_m", 0.0)
                )
            )
            self._profile_section_index = min(
                range(len(self._profile_sections)),
                key=lambda index: abs(
                    float(
                        self._profile_sections[index].get(
                            "abscissa_m",
                            self._profile_sections[index].get("longitudinal_m", 0.0),
                        )
                    ) - previous_abscissa
                ),
            )
        else:
            self._profile_section_index = next(
                (
                    index
                    for index, section in enumerate(self._profile_sections)
                    if str(section.get("id", "")) == "ST0"
                ),
                0,
            )

        self.profile_neighbor_previews.set_sections(
            self._profile_sections, self._profile_section_index
        )
        self._display_profile_section(self._profile_section_index)

    def _display_profile_section(self, index):
        if not self._profile_sections:
            self.plot.set_results([])
            self.plot.set_preview_results([])
            self.profile_neighbor_previews.set_sections([], None)
            self.profile_station_label.setText("Sin resultados")
            self.upstream_profile_button.setEnabled(False)
            self.downstream_profile_button.setEnabled(False)
            return
        self._profile_section_index = max(
            0, min(int(index), len(self._profile_sections) - 1)
        )
        section = self._profile_sections[self._profile_section_index]
        # The right-hand mini profiles always follow the currently displayed ST.
        self.profile_neighbor_previews.set_sections(
            self._profile_sections, self._profile_section_index
        )
        result = section.get("result") or {}
        self.plot.set_results(
            section.get("profile") or [],
            result.get("water_level"),
            result.get("wet") or [],
            result.get("depth"),
            result.get("bed_elevation"),
            result.get("bed_x"),
        )
        discharge = float(result.get("discharge", 0.0) or 0.0)
        if discharge <= 0.0:
            if self.last_results and isinstance(self.last_results, dict):
                discharge = float((self.last_results.get("metadata") or {}).get("discharge", 0.0) or 0.0)
                if discharge <= 0.0:
                    discharge = float((self.last_results.get("results") or {}).get("discharge", 0.0) or 0.0)
        if discharge <= 0.0:
            discharge = float(self.discharge.value())
        manning_n = float(section.get("manning_n", self.manning.value()))
        distribution = self._velocity_distribution_1d(
            section.get("profile") or [], result, discharge, manning_n
        )
        result["velocity_distribution"] = distribution
        self.plot.set_velocity_distribution(distribution)
        self.plot.set_velocity_distribution_enabled(self.velocity_distribution_check.isChecked())
        self.plot.set_velocity_map_enabled(self.velocity_map_check.isChecked())
        self.plot.set_velocity_profile_enabled(self.velocity_profile_check.isChecked())
        self.plot.set_preview_results([])
        self._setup_profile_sync(
            section.get("profile") or [],
            section.get("map_points") or [],
            self._profile_crs,
            section.get("id", "ST"),
        )
        self.profile_station_label.setText(
            "{} · {}/{}".format(
                self._profile_station_description(section),
                self._profile_section_index + 1,
                len(self._profile_sections),
            )
        )
        self.upstream_profile_button.setEnabled(self._profile_section_index > 0)
        self.downstream_profile_button.setEnabled(
            self._profile_section_index < len(self._profile_sections) - 1
        )
        tab_index = self.view_tabs.indexOf(self.profile_tab)
        if tab_index >= 0:
            self.view_tabs.setTabText(tab_index, "Perfil Transversal")

    def _show_upstream_profile(self):
        self._display_profile_section(self._profile_section_index - 1)

    def _show_downstream_profile(self):
        self._display_profile_section(self._profile_section_index + 1)

    def _setup_auto_recalculation(self):
        """Keep hydraulic results reactive without launching overlapping/partial runs."""
        self._auto_timer = QTimer(self)
        self._auto_timer.setSingleShot(True)
        self._auto_timer.setInterval(self._auto_debounce_ms)
        self._auto_timer.timeout.connect(self._auto_recalculate)

        # Numeric widgets only emit valueChanged for values accepted by Qt, so they
        # are safe to debounce aggressively. Repeated clicks simply restart the timer.
        widgets = (
            self.section_width, self.sample_spacing, self.slope_reach,
            self.discharge, self.water_level_input, self.manning, self.slope_ratio,
            self.multi_spacing, self.multi_count, self.k_contraction, self.k_expansion,
        )
        for widget in widgets:
            widget.valueChanged.connect(self._schedule_auto_recalculation)
        for combo in (
            self.outlet_mode, self.hydraulic_prediction_mode, self.calculation_mode,
            self.multi_direction, self.multi_manning_mode,
        ):
            combo.currentIndexChanged.connect(self._schedule_auto_recalculation)
        self.manual_slope.toggled.connect(self._schedule_auto_recalculation)
        self.multi_manning_table.itemChanged.connect(self._schedule_auto_recalculation)

        # Paths can be pasted/typed. textChanged makes the dialog genuinely reactive,
        # while _auto_inputs_ready() prevents incomplete paths from producing errors.
        for edit in (self.dem_path, self.network_path, self.outlet_path):
            edit.textChanged.connect(self._schedule_auto_recalculation)

        # Graph controls are visual-only, but their equivalent QGIS water layers are
        # kept in sync immediately when applicable.
        self.surface_free_check.toggled.connect(self._sync_qgis_water_visibility)
        self.longitudinal_water_check.toggled.connect(self._sync_qgis_water_visibility)

    def _setup_manual_drainage_generation(self):
        """Keep drainage generation explicit and controlled by its push button."""
        self.dem_path.editingFinished.connect(self._mark_drainage_inputs_changed)
        self.output_directory.editingFinished.connect(self._mark_drainage_inputs_changed)

    @classmethod
    def _usable_drainage_dataset(cls, path):
        layer = cls._layer_from_path(path, QgsVectorLayer, QgsWkbTypes.LineGeometry)
        return layer is not None and layer.crs().isValid() and layer.featureCount() != 0

    def _set_drainage_generation_status(self, message, color="#555555"):
        self.drainage_generation_status.setText(str(message))
        self.drainage_generation_status.setStyleSheet("QLabel {color:%s;}" % color)

    @staticmethod
    def _decimal_comma_html(value):
        """Localise decimal numbers without altering dots in file extensions."""
        return re.sub(r"(?<=\d)\.(?=\d)", ",", str(value))

    def _set_status_html(self, value):
        compact = re.sub(r"\s*<br\s*/?>\s*", " ", str(value), flags=re.IGNORECASE)
        compact = re.sub(r"\s{2,}", " ", compact).strip()
        self.status.setHtml(self._decimal_comma_html(compact))
        QTimer.singleShot(0, self._fit_status_height)

    def _mark_drainage_inputs_changed(self, *_args):
        if self._drainage_generation_running:
            return
        self._set_drainage_generation_status(
            "Compruebe que la red de drenaje corresponde al MDT actual.", "#7a5600"
        )

    def _sync_hydraulics_directory_display(self, *_args):
        """Show the exact final folder derived from the visible Tool-01 root."""
        if not hasattr(self, "hydraulics_directory_display"):
            return
        expected = self._hydraulics_directory_from_work_directory(
            self.output_directory.text()
        )
        if self._normalized_local_path(
            self.hydraulics_directory_display.text()
        ) != self._normalized_local_path(expected):
            self.hydraulics_directory_display.setText(expected)
        self._fit_path_edit(self.hydraulics_directory_display)

    def _generate_network_clicked(self):
        if self._drainage_task is not None:
            return
        dem = self._normalized_local_path(self.dem_path.text())
        if not dem or not os.path.isfile(dem):
            self._set_drainage_generation_status("Seleccione un MDT local válido.", "#a10f20")
            return
        try:
            folder = tempfile.mkdtemp(prefix="Red_D8_", dir=self._hydraulics_output_directory(create=True))
        except OSError as error:
            self._set_drainage_generation_status(str(error), "#a10f20")
            return
        task = _DrainageTask(self, dem, folder)
        self._drainage_task = task
        self._drainage_generation_running = True
        self._auto_timer.stop()
        self._controls_panel.setEnabled(False)
        self.run_button.setEnabled(False)
        self._set_drainage_generation_status("Generando la red D8…", "#075f79")
        task.progressChanged.connect(self._on_integrated_drainage_progress)
        if not QgsApplication.taskManager().addTask(task):
            task.error = "QGIS no pudo iniciar la generación de la red."
            self._drainage_finished(task, False)

    def _drainage_finished(self, task, success):
        self._drainage_task = None
        self._drainage_generation_running = False
        self._controls_panel.setEnabled(True)
        self.run_button.setEnabled(True)
        if not success or not self._usable_drainage_dataset(task.output):
            self._set_drainage_generation_status(task.error or "Red no generada o tarea cancelada.", "#a10f20")
            return
        self.network_path.setText(str(task.output))
        self._show_integrated_drainage_in_qgis(task.output)
        self._set_drainage_generation_status("Red D8 generada. Seleccione el punto de estudio.", "#176b32")

    def _on_integrated_drainage_progress(self, progress):
        if not self._drainage_generation_running:
            return
        try:
            percent = max(0, min(100, int(round(float(progress)))))
        except (TypeError, ValueError):
            return
        self._set_drainage_generation_status(
            "Generando la red de drenaje… {} %".format(percent), "#075f79"
        )

    def _show_integrated_drainage_in_qgis(self, output_vector):
        project = QgsProject.instance()
        layer = self._layer_from_path(output_vector, QgsVectorLayer, QgsWkbTypes.LineGeometry)
        if layer is None or project.mapLayer(layer.id()) is not None:
            return
        layer.setName("HidroCAUMAX · Red de drenaje del sector")
        layer.setCustomProperty(OWNER, "network")
        register_layer(project, layer, False)
        _hydraulic_group(project.layerTreeRoot()).addLayer(layer)
        self._update_drainage_scale_style()

    def _schedule_auto_recalculation(self, *_args):
        """Queue one latest-state calculation; never lose edits made during a run."""
        if self._auto_timer is None:
            return
        self._auto_pending = True
        if self._run_in_progress or self._drainage_generation_running or not self.isVisible():
            return
        self._auto_timer.start(self._auto_debounce_ms)

    def _auto_inputs_ready(self):
        """Return (ready, message) without opening transient/partial inputs in QGIS."""
        dem_path = self._normalized_local_path(self.dem_path.text())
        network_path = self._normalized_local_path(self.network_path.text())
        if not dem_path or not os.path.isfile(dem_path):
            return False, "Seleccione un MDT externo válido."
        if not network_path or not self._usable_drainage_dataset(network_path):
            return False, "Seleccione una red de drenaje o genere una nueva con el MDT."
        if self.hydraulic_prediction_mode.currentIndex() == 0 and self.discharge.value() <= 0:
            return False, "Indique un caudal positivo o seleccione el cálculo a partir de la cota del agua."
        if self._outlet_uses_map_pick():
            if self._closure_point is None:
                return False, "Seleccione en QGIS el punto de estudio sobre la red."
        else:
            outlet_path = self._normalized_local_path(self.outlet_path.text())
            if self._layer_from_path(outlet_path, QgsVectorLayer, QgsWkbTypes.PointGeometry) is None:
                return False, "Seleccione un punto válido para el punto de estudio."

        # During in-place editing a Manning cell can briefly be blank or contain a
        # decimal separator only. Defer silently until the value is complete.
        if self.calculation_mode.currentIndex() == 1 and self.multi_manning_mode.currentIndex() == 1:
            for id_item, _abscissa_item, n_item in self._iter_multi_manning_cells():
                if id_item is None or n_item is None or not id_item.text():
                    continue
                raw = n_item.text().strip().replace(",", ".")
                try:
                    value = float(raw)
                except (TypeError, ValueError):
                    return False, "Complete la rugosidad Manning de {}.".format(id_item.text())
                if not (0.005 <= value <= 0.300):
                    return False, "La rugosidad Manning de {} debe estar entre 0,005 y 0,300.".format(id_item.text())
        return True, ""

    def _auto_recalculate(self):
        if self._run_in_progress or self._drainage_generation_running or not self.isVisible():
            return
        ready, reason = self._auto_inputs_ready()
        if not ready:
            self._auto_pending = True
            # Do not destroy the last valid result or show a modal error while the
            # user is still editing. A neutral waiting message is sufficient.
            self._set_status_html(
                '<span style="color:#7a5600"><b>Actualización automática en espera.</b></span><br>{}'.format(
                    html.escape(reason)
                )
            )
            return
        self._auto_pending = False
        self._execute_run(automatic=True)

    def _resume_pending_auto_recalculation(self):
        if (
            self._auto_pending
            and self._auto_timer is not None
            and not self._run_in_progress
            and not self._drainage_generation_running
            and self.isVisible()
        ):
            self._auto_timer.start(self._auto_debounce_ms)

    def _sync_qgis_water_visibility(self, *_args):
        """Mirror water visibility controls in the hydraulic result layers in QGIS."""
        project = QgsProject.instance()
        root = project.layerTreeRoot()
        show_water = bool(self.longitudinal_water_check.isChecked())
        show_surface = bool(self.surface_free_check.isChecked()) and show_water
        show_velocity = bool(
            self.velocity_distribution_check.isChecked()
            or self.perspective_velocity_distribution_check.isChecked()
        )
        water_names = {
            "Espejo de agua en la sección": show_water,
            "Espejos de agua por ST": show_water,
            "Superficie de agua entre ST": show_surface and not show_velocity,
            "Espejos de agua por ST — Velocidad": show_velocity,
        }
        changed = False
        for layer in project.mapLayers().values():
            if layer.customProperty(OWNER, "") != "result":
                continue
            desired = water_names.get((layer.name() or "").strip())
            if desired is None:
                continue
            node = root.findLayer(layer.id())
            if node is not None:
                node.setItemVisibilityChecked(bool(desired))
                layer.triggerRepaint()
                changed = True
        if changed:
            try:
                self.iface.mapCanvas().refresh()
            except Exception:
                pass

    def _automatic_preview_directory(self, root):
        base = os.path.join(root, "Vista_previa_automatica")
        os.makedirs(base, exist_ok=True)
        path = tempfile.mkdtemp(prefix="run_", dir=base)
        self._preview_paths.append(path)
        return path

    def _prune_automatic_preview_directories(self, root, keep_path, keep=6):
        # Never scan or delete other sessions' directories.
        while len(self._preview_paths) > keep:
            path = self._preview_paths.pop(0)
            if path != keep_path and not any(
                os.path.dirname(self._clean_layer_source(layer)) == path
                for layer in QgsProject.instance().mapLayers().values()
            ):
                shutil.rmtree(path, ignore_errors=True)

    def _update_hydraulic_mode(self):
        inverse = self.hydraulic_prediction_mode.currentIndex() == 1
        self.discharge.setEnabled(not inverse)
        self.water_level_input_label.setVisible(inverse)
        self.water_level_input.setVisible(inverse)
        self.water_level_input.setEnabled(inverse)
        QTimer.singleShot(0, self._align_status_with_multiple_section)
        QTimer.singleShot(0, self._fit_dialog_height_to_contents)
        if inverse and self.last_results:
            result = self.last_results.get("results")
            if result and "water_level" in result:
                self.water_level_input.blockSignals(True)
                try:
                    self.water_level_input.setValue(float(result["water_level"]))
                finally:
                    self.water_level_input.blockSignals(False)

    def _update_outlet_mode(self):
        click_mode = self._outlet_uses_map_pick()
        file_mode = not click_mode
        self.outlet_file_label.setVisible(file_mode)
        self.outlet_file_row.setVisible(file_mode)
        self.outlet_file_row.setEnabled(file_mode)
        self.outlet_path.setEnabled(file_mode)
        self.pick_outlet_button.setEnabled(click_mode)
        self.pick_outlet_icon.setEnabled(click_mode)
        self.picked_outlet_label.setEnabled(click_mode)
        QTimer.singleShot(0, self._fit_dialog_height_to_contents)

    def _outlet_uses_map_pick(self):
        return str(self.outlet_mode.currentData()) == "map"

    def _network_path_changed(self, *_args):
        if self._closure_point is not None:
            self._closure_point = None
            self._closure_point_crs = None
            self.picked_outlet_label.setText("La red ha cambiado: vuelva a seleccionar el punto en QGIS.")
        self._schedule_auto_recalculation()

    def _teardown_closure_pick(self):
        canvas = self.iface.mapCanvas()
        if self._closure_map_tool is not None:
            try:
                self._closure_map_tool.canvasClicked.disconnect(self._on_closure_canvas_clicked)
            except Exception:
                pass
            try:
                if canvas.mapTool() is self._closure_map_tool:
                    canvas.unsetMapTool(self._closure_map_tool)
                    if self._closure_previous_map_tool is not None and not sip.isdeleted(self._closure_previous_map_tool):
                        canvas.setMapTool(self._closure_previous_map_tool)
            except Exception:
                pass
        self._closure_map_tool = None
        self._closure_previous_map_tool = None

    def _activate_closure_pick(self):
        network = self._layer_from_path(self.network_path.text(), QgsVectorLayer, QgsWkbTypes.LineGeometry)
        if network is None:
            QMessageBox.warning(self, "13. Hidráulica", "Indique primero una Red de drenaje Sector válida.")
            return
        self._show_integrated_drainage_in_qgis(self.network_path.text())
        self._teardown_closure_pick()
        canvas = self.iface.mapCanvas()
        self._closure_previous_map_tool = canvas.mapTool()
        self._closure_map_tool = QgsMapToolEmitPoint(canvas)
        self._closure_map_tool.canvasClicked.connect(self._on_closure_canvas_clicked)
        canvas.setMapTool(self._closure_map_tool)
        self._set_status_html(
            '<span style="color:#075f79"><b>Selección del punto de estudio activa.</b></span><br>'
            'Pique aproximadamente sobre la red de drenaje; el punto se ajustará exactamente a la línea más próxima.'
        )

    def _on_closure_canvas_clicked(self, point, button):
        if button != Qt.LeftButton:
            return
        try:
            network = self._layer_from_path(self.network_path.text(), QgsVectorLayer, QgsWkbTypes.LineGeometry)
            if network is None:
                raise HydraulicComputationError("La Red de drenaje Sector no es válida.")
            canvas_crs = self.iface.mapCanvas().mapSettings().destinationCrs()
            network_point = QgsPointXY(point)
            if canvas_crs.isValid() and network.crs().isValid() and canvas_crs != network.crs():
                network_point = QgsCoordinateTransform(
                    canvas_crs, network.crs(), QgsProject.instance()
                ).transform(network_point)
            _line_geom, _chainage, snapped, _tangent, _normal = self._nearest_line_part(network, network_point)
            self._closure_point = QgsPointXY(snapped)
            self._closure_point_crs = network.crs()
            self.picked_outlet_label.setText(
                "Punto ajustado: X={:.3f} · Y={:.3f}".format(snapped.x(), snapped.y()).replace(".", ",")
            )
            self._show_closure_marker(snapped, network.crs())
            self._teardown_closure_pick()
            self._schedule_auto_recalculation()
        except Exception as exc:  # pylint: disable=broad-except
            self._set_status_html('<span style="color:#a10f20"><b>{}</b></span>'.format(html.escape(str(exc))))

    def _show_closure_marker(self, point, crs):
        project = QgsProject.instance()
        if self._closure_marker_layer is not None:
            try:
                project.removeMapLayer(self._closure_marker_layer.id())
            except Exception:
                pass
        authid = crs.authid() if crs is not None and crs.isValid() else "EPSG:25830"
        layer = QgsVectorLayer("Point?crs={}".format(authid), "Punto de estudio ajustado en mapa", "memory")
        feature = QgsFeature(layer.fields())
        feature.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(point)))
        layer.dataProvider().addFeature(feature)
        layer.updateExtents()
        layer.setRenderer(QgsSingleSymbolRenderer(QgsMarkerSymbol.createSimple({
            "name": "cross2", "color": "255,230,0,255", "outline_color": "200,20,20,255", "size": "5.5"
        })))
        layer.setCustomProperty(OWNER, "marker")
        register_layer(project, layer, False)
        group = _hydraulic_group(project.layerTreeRoot())
        node = group.insertLayer(0, layer)
        node.setItemVisibilityChecked(True)
        node.setExpanded(False)
        self._closure_marker_layer = layer

    def _setup_drainage_scale_style(self):
        canvas = self.iface.mapCanvas()
        try:
            canvas.scaleChanged.disconnect(self._update_drainage_scale_style)
        except Exception:
            pass
        try:
            canvas.scaleChanged.connect(self._update_drainage_scale_style)
        except Exception:
            pass
        self._update_drainage_scale_style()

    def _update_drainage_scale_style(self, *_args):
        project = QgsProject.instance()
        canvas = self.iface.mapCanvas()
        try:
            scale = float(canvas.scale())
        except Exception:
            scale = 10000.0
        if scale <= 1000:
            width = 1.8
        elif scale <= 5000:
            width = 1.45
        elif scale <= 25000:
            width = 1.10
        elif scale <= 100000:
            width = 0.82
        else:
            width = 0.62
        target_path = os.path.normcase(os.path.normpath(self.network_path.text().strip()))
        for layer in project.mapLayers().values():
            if not isinstance(layer, QgsVectorLayer):
                continue
            if QgsWkbTypes.geometryType(layer.wkbType()) != QgsWkbTypes.LineGeometry:
                continue
            source = os.path.normcase(os.path.normpath(str(layer.source() or "").split("|", 1)[0]))
            if layer.customProperty(OWNER, "") != "network" or source != target_path:
                continue
            symbol = QgsLineSymbol.createSimple({"color": "0,255,255", "width": "{:.3f}".format(width)})
            layer.setRenderer(QgsSingleSymbolRenderer(symbol))
            layer.triggerRepaint()


    def _teardown_sync_interaction(self):
        canvas = self.iface.mapCanvas()
        if self._sync_map_tool is not None:
            try:
                self._sync_map_tool.canvasClicked.disconnect(self._on_canvas_profile_clicked)
            except Exception:
                pass
            try:
                if canvas.mapTool() is self._sync_map_tool:
                    canvas.unsetMapTool(self._sync_map_tool)
                    if self._previous_map_tool is not None and not sip.isdeleted(self._previous_map_tool):
                        canvas.setMapTool(self._previous_map_tool)
            except Exception:
                pass
        self._sync_map_tool = None
        self._previous_map_tool = None

    def _setup_profile_sync(self, profile, map_points, crs, section_id="ST0"):
        """Expose the currently displayed ST vertices and link them to the plot."""
        self._teardown_sync_interaction()
        previous_layer = self._sync_layer
        if previous_layer is not None:
            try:
                QgsProject.instance().removeMapLayer(previous_layer.id())
            except Exception:
                pass
        self._sync_profile = list(profile or [])
        self._sync_map_points = list(map_points or [])
        self._sync_crs = crs
        self._sync_layer = None
        if not self._sync_profile or len(self._sync_profile) != len(self._sync_map_points):
            return

        project = QgsProject.instance()
        root = project.layerTreeRoot()
        group = _hydraulic_group(root)
        authid = crs.authid() if crs is not None and crs.isValid() else "EPSG:25830"
        layer = QgsVectorLayer(
            "Point?crs={}".format(authid),
            "Puntos de geometría {}".format(section_id),
            "memory",
        )
        provider = layer.dataProvider()
        provider.addAttributes([
            QgsField("indice", QVariant.Int),
            QgsField("dist_m", QVariant.Double, "", 18, 3),
            QgsField("cota_m", QVariant.Double, "", 18, 3),
        ])
        layer.updateFields()
        features = []
        for index, ((distance, elevation), point) in enumerate(zip(self._sync_profile, self._sync_map_points)):
            feature = QgsFeature(layer.fields())
            feature.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(point)))
            feature.setAttributes([int(index), float(distance), float(elevation)])
            features.append(feature)
        provider.addFeatures(features)
        layer.updateExtents()
        symbol = QgsMarkerSymbol.createSimple({
            "name": "circle",
            "color": "255,255,255,210",
            "outline_color": "110,0,20,255",
            "outline_width": "0.65",
            "size": "3.2",
        })
        layer.setRenderer(QgsSingleSymbolRenderer(symbol))
        layer.setCustomProperty(OWNER, "profile")
        register_layer(project, layer, False)
        node = group.insertLayer(0, layer)
        node.setItemVisibilityChecked(True)
        node.setExpanded(False)
        layer.selectionChanged.connect(self._on_sync_layer_selection_changed)
        layer.triggerRepaint()
        self._sync_layer = layer

        canvas = self.iface.mapCanvas()
        self._previous_map_tool = canvas.mapTool()
        self._sync_map_tool = QgsMapToolEmitPoint(canvas)
        self._sync_map_tool.canvasClicked.connect(self._on_canvas_profile_clicked)
        canvas.setMapTool(self._sync_map_tool)

    def _select_profile_point(self, index):
        if self._sync_layer is None or not self._sync_layer.isValid() or not self._sync_profile:
            return
        index = max(0, min(int(index), len(self._sync_profile) - 1))
        self.plot.set_selected_index(index)
        feature = next((f for f in self._sync_layer.getFeatures() if int(f["indice"]) == index), None)
        if feature is None:
            return
        self._sync_guard = True
        try:
            self._sync_layer.selectByIds([feature.id()])
        finally:
            self._sync_guard = False
        canvas = self.iface.mapCanvas()
        try:
            if hasattr(canvas, "flashFeatureIds"):
                canvas.flashFeatureIds(self._sync_layer, [feature.id()])
        except Exception:
            pass
        canvas.refresh()

    def _on_plot_point_clicked(self, index):
        self._select_profile_point(index)

    def _on_sync_layer_selection_changed(self, selected, _deselected, _clear_and_select):
        if self._sync_guard or not selected or self._sync_layer is None:
            return
        feature = self._sync_layer.getFeature(int(next(iter(selected))))
        if feature.isValid():
            self._select_profile_point(int(feature["indice"]))

    def _on_canvas_profile_clicked(self, point, button):
        if button != Qt.LeftButton or not self._sync_map_points or self._sync_layer is None:
            return
        canvas = self.iface.mapCanvas()
        canvas_crs = canvas.mapSettings().destinationCrs()
        transform = None
        if self._sync_crs is not None and self._sync_crs.isValid() and canvas_crs.isValid() and self._sync_crs != canvas_crs:
            transform = QgsCoordinateTransform(self._sync_crs, canvas_crs, QgsProject.instance())
        nearest_index = None
        nearest_d2 = None
        for index, raw_point in enumerate(self._sync_map_points):
            candidate = QgsPointXY(raw_point)
            if transform is not None:
                try:
                    candidate = transform.transform(candidate)
                except Exception:
                    continue
            d2 = (candidate.x() - point.x()) ** 2 + (candidate.y() - point.y()) ** 2
            if nearest_d2 is None or d2 < nearest_d2:
                nearest_index = index
                nearest_d2 = d2
        tolerance = max(1e-12, float(canvas.mapUnitsPerPixel()) * 14.0)
        if nearest_index is not None and nearest_d2 is not None and nearest_d2 <= tolerance * tolerance:
            self._select_profile_point(nearest_index)

    def _clear_qgis_flow_bands(self):
        if self._qgis_flow_timer is not None:
            self._qgis_flow_timer.stop()
        canvas = self.iface.mapCanvas()
        for band in self._qgis_flow_bands:
            try:
                band.reset(QgsWkbTypes.LineGeometry)
                band.hide()
                canvas.scene().removeItem(band)
            except Exception:  # pylint: disable=broad-except
                pass
            try:
                band.deleteLater()
            except Exception:  # pylint: disable=broad-except
                pass
        self._qgis_flow_bands = []

    def _prepare_qgis_flow_animation(self, sections, crs):
        """Prepare moving streamline traces on the QGIS canvas.

        Motion is parameterized by travel time (L/V), so faster hydraulic reaches
        are crossed more quickly without changing any computed result.
        """
        self._clear_qgis_flow_bands()
        self._qgis_flow_path = []
        self._qgis_flow_times = []
        ordered = sorted(
            (s for s in (sections or []) if s.get("center") is not None and s.get("result")),
            key=lambda s: float(s.get("abscissa_m", 0.0)),
            reverse=True,  # upstream -> downstream, ending at abscissa 0 m
        )
        if len(ordered) < 2:
            return
        canvas = self.iface.mapCanvas()
        destination_crs = canvas.mapSettings().destinationCrs()
        transform = None
        try:
            if crs is not None and crs.isValid() and destination_crs.isValid() and crs != destination_crs:
                transform = QgsCoordinateTransform(crs, destination_crs, QgsProject.instance())
        except Exception:  # pylint: disable=broad-except
            transform = None

        source_points = [QgsPointXY(section["center"]) for section in ordered]
        display_points = []
        for point in source_points:
            try:
                display_points.append(transform.transform(point) if transform is not None else QgsPointXY(point))
            except Exception:  # pylint: disable=broad-except
                display_points.append(QgsPointXY(point))

        cumulative = [0.0]
        for index in range(len(ordered) - 1):
            a, b = source_points[index], source_points[index + 1]
            distance = max(1e-6, math.hypot(float(b.x()) - float(a.x()), float(b.y()) - float(a.y())))
            velocity = max(
                0.05,
                0.5 * (
                    float(ordered[index]["result"].get("velocity", 0.0))
                    + float(ordered[index + 1]["result"].get("velocity", 0.0))
                ),
            )
            cumulative.append(cumulative[-1] + distance / velocity)
        total_time = cumulative[-1]
        if total_time <= 1e-9:
            return
        self._qgis_flow_path = display_points
        self._qgis_flow_times = [value / total_time for value in cumulative]
        self._qgis_flow_phase = 0.0
        self._qgis_flow_crs = destination_crs
        if self.qgis_flow_animation_check.isChecked():
            self._toggle_qgis_flow_animation(True)

    def _qgis_flow_point(self, phase):
        if len(self._qgis_flow_path) < 2 or len(self._qgis_flow_times) != len(self._qgis_flow_path):
            return None
        phase = max(0.0, min(1.0, float(phase)))
        for index in range(len(self._qgis_flow_times) - 1):
            t0, t1 = self._qgis_flow_times[index], self._qgis_flow_times[index + 1]
            if t0 <= phase <= t1 or index == len(self._qgis_flow_times) - 2:
                ratio = 0.0 if abs(t1 - t0) <= 1e-12 else (phase - t0) / (t1 - t0)
                ratio = max(0.0, min(1.0, ratio))
                p0, p1 = self._qgis_flow_path[index], self._qgis_flow_path[index + 1]
                return QgsPointXY(
                    float(p0.x()) + ratio * (float(p1.x()) - float(p0.x())),
                    float(p0.y()) + ratio * (float(p1.y()) - float(p0.y())),
                )
        return QgsPointXY(self._qgis_flow_path[-1])

    def _toggle_qgis_flow_animation(self, enabled):
        enabled = bool(enabled)
        if not enabled:
            self._clear_qgis_flow_bands()
            return
        if len(self._qgis_flow_path) < 2:
            return
        if not self._qgis_flow_bands:
            canvas = self.iface.mapCanvas()
            for _index in range(11):
                band = QgsRubberBand(canvas, QgsWkbTypes.LineGeometry)
                band.setColor(QColor(20, 188, 224, 225))
                band.setWidth(3)
                self._qgis_flow_bands.append(band)
        if self._qgis_flow_timer is None:
            self._qgis_flow_timer = QTimer(self)
            self._qgis_flow_timer.setInterval(75)
            self._qgis_flow_timer.timeout.connect(self._advance_qgis_flow_animation)
        self._qgis_flow_timer.start()
        self._advance_qgis_flow_animation()

    def _advance_qgis_flow_animation(self):
        if not self.qgis_flow_animation_check.isChecked() or len(self._qgis_flow_path) < 2:
            return
        self._qgis_flow_phase = (self._qgis_flow_phase + 0.012) % 1.0
        for index, band in enumerate(self._qgis_flow_bands):
            head_phase = (self._qgis_flow_phase + index / max(1.0, float(len(self._qgis_flow_bands)))) % 1.0
            tail_phase = head_phase - 0.018
            band.reset(QgsWkbTypes.LineGeometry)
            if tail_phase < 0.0:
                continue
            tail = self._qgis_flow_point(tail_phase)
            head = self._qgis_flow_point(head_phase)
            if tail is None or head is None:
                continue
            band.addPoint(tail, False)
            band.addPoint(head, True)
            band.show()

    def done(self, result):
        # QDialog also reaches done() on Esc, bypassing closeEvent().
        if self._drainage_task is not None:
            self._drainage_task.cancel()
            self._drainage_task = None
        try:
            self.iface.mapCanvas().scaleChanged.disconnect(self._update_drainage_scale_style)
        except Exception:
            pass
        if self._auto_timer is not None:
            self._auto_timer.stop()
        self._clear_qgis_flow_bands()
        self._teardown_closure_pick()
        self._teardown_sync_interaction()
        super().done(result)

    def _on_mixed_regime_toggled(self, enabled):
        self._mixed_regime_enabled = bool(enabled)
        if hasattr(self, "mixed_regime_button"):
            self.mixed_regime_button.setText("Régimen mixto + resalto · ON" if enabled else "Régimen mixto + resalto")
            self.mixed_regime_button.setStyleSheet(
                "QPushButton {background:#cceeff; border:1px solid #4e9fbe; border-radius:4px; padding:1px 7px; font-weight:600;}"
                if enabled else ""
            )
        self._schedule_auto_recalculation()

    def _show_mixed_regime_settings(self):
        """Advanced jump settings in a separate dialog, keeping Tool 13 compact."""
        dialog = QDialog(self)
        dialog.setWindowTitle("Régimen mixto · resalto hidráulico")
        dialog.setModal(True)
        layout = QVBoxLayout(dialog)
        layout.setContentsMargins(10, 10, 10, 10)
        note = QLabel(
            "El modo automático propaga ramas supercrítica y subcrítica y localiza el resalto "
            "mediante conservación de cantidad de movimiento en la geometría real de las ST. "
            "La posición forzada es útil cuando existe evidencia de campo o una estructura conocida.",
            dialog,
        )
        note.setWordWrap(True)
        layout.addWidget(note)
        form = QFormLayout()
        mode = QComboBox(dialog)
        mode.addItem("Automático · cantidad de movimiento", "auto")
        mode.addItem("Forzar posición aproximada", "forced")
        current_mode = str(self._mixed_regime_config.get("mode", "auto"))
        mode.setCurrentIndex(1 if current_mode == "forced" else 0)
        tol = QDoubleSpinBox(dialog)
        tol.setRange(1.0, 30.0); tol.setDecimals(1); tol.setSuffix(" %")
        tol.setValue(100.0 * float(self._mixed_regime_config.get("momentum_tolerance", 0.08)))
        fr_super = QDoubleSpinBox(dialog)
        fr_super.setRange(1.001, 5.0); fr_super.setDecimals(3)
        fr_super.setValue(float(self._mixed_regime_config.get("fr_super_min", 1.05)))
        fr_sub = QDoubleSpinBox(dialog)
        fr_sub.setRange(0.05, 0.999); fr_sub.setDecimals(3)
        fr_sub.setValue(float(self._mixed_regime_config.get("fr_sub_max", 0.95)))
        forced = QDoubleSpinBox(dialog)
        forced.setRange(0.0, 1000000.0); forced.setDecimals(2); forced.setSuffix(" m")
        forced.setValue(float(self._mixed_regime_config.get("forced_abscissa", 0.0)))
        length_factor = QDoubleSpinBox(dialog)
        length_factor.setRange(3.0, 10.0); length_factor.setDecimals(1)
        length_factor.setValue(float(self._mixed_regime_config.get("jump_length_factor", 6.0)))
        submerged = QCheckBox("Admitir resalto sumergido", dialog)
        submerged.setChecked(bool(self._mixed_regime_config.get("allow_submerged", True)))
        form.addRow("Modo:", mode)
        form.addRow("Tolerancia de cierre de momento:", tol)
        form.addRow("Fr supercrítico mínimo:", fr_super)
        form.addRow("Fr subcrítico máximo:", fr_sub)
        form.addRow("Abscisa forzada:", forced)
        form.addRow("L ≈ factor · (y₂-y₁):", length_factor)
        form.addRow("", submerged)
        layout.addLayout(form)
        forced.setEnabled(mode.currentData() == "forced")
        mode.currentIndexChanged.connect(lambda _i: forced.setEnabled(mode.currentData() == "forced"))
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        cancel = QPushButton("Cancelar", dialog)
        apply_button = QPushButton("Aplicar", dialog)
        apply_button.setDefault(True)
        cancel.clicked.connect(dialog.reject)
        apply_button.clicked.connect(dialog.accept)
        buttons.addWidget(cancel); buttons.addWidget(apply_button)
        layout.addLayout(buttons)
        if dialog.exec_() != QDialog.Accepted:
            return
        self._mixed_regime_config.update({
            "mode": str(mode.currentData()),
            "momentum_tolerance": float(tol.value()) / 100.0,
            "fr_super_min": float(fr_super.value()),
            "fr_sub_max": float(fr_sub.value()),
            "forced_abscissa": float(forced.value()),
            "jump_length_factor": float(length_factor.value()),
            "allow_submerged": submerged.isChecked(),
        })
        self._schedule_auto_recalculation()

    def _update_multi_controls(self):
        enabled = self.calculation_mode.currentIndex() == 1
        self.multi_direction.setEnabled(enabled)
        self.multi_spacing.setEnabled(enabled)
        self.multi_count.setEnabled(enabled)
        self.multi_manning_mode.setEnabled(enabled)
        self.minor_losses_box.setEnabled(enabled)
        if hasattr(self, "mixed_regime_button"):
            self.mixed_regime_button.setEnabled(enabled)
            self.mixed_regime_settings_button.setEnabled(enabled)
        self.k_contraction.setEnabled(enabled)
        self.k_expansion.setEnabled(enabled)
        self._update_multi_manning_controls()
        # In ST básica the Manning value in Cálculos hidráulicos is the operative n.
        # In multiple mode it acts as the common/default value and can be overridden per ST.
        self.manning.setToolTip(
            "Rugosidad Manning de la ST básica" if not enabled else
            "Rugosidad común y valor inicial para las ST múltiples"
        )
        self.run_button.setText("Informe")
        QTimer.singleShot(0, self._align_status_with_multiple_section)
        QTimer.singleShot(0, self._fit_dialog_height_to_contents)

    def _multi_section_ids(self):
        distances = self._signed_station_distances(
            self.multi_direction.currentText(), int(self.multi_count.value()), float(self.multi_spacing.value())
        )
        spacing = max(1e-9, float(self.multi_spacing.value()))
        ids = []
        for signed_distance in distances:
            if abs(float(signed_distance)) <= 1e-9:
                ids.append("ST0")
            elif signed_distance < 0:
                ids.append("ST_Up{:02d}".format(int(round(abs(float(signed_distance)) / spacing))))
            else:
                ids.append("ST_Dw{:02d}".format(int(round(abs(float(signed_distance)) / spacing))))
        return ids

    def _multi_manning_table_rows(self):
        """Split the abscissa-ordered ST list into two parallel table blocks."""
        abscissae = self._multi_section_abscissa_by_id()
        section_ids = sorted(
            self._multi_section_ids(),
            key=lambda section_id: float(abscissae.get(section_id, 0.0)),
        )
        split = int(math.ceil(len(section_ids) / 2.0))
        left = section_ids[:split]
        right = section_ids[split:]
        return [
            (
                left[row] if row < len(left) else None,
                right[row] if row < len(right) else None,
            )
            for row in range(split)
        ]

    def _multi_section_abscissa_by_id(self):
        """Planned longitudinal abscissa with 0 m at the downstream-most ST."""
        distances = self._signed_station_distances(
            self.multi_direction.currentText(),
            int(self.multi_count.value()),
            float(self.multi_spacing.value()),
        )
        ids = self._multi_section_ids()
        downstream_signed = max(float(distance) for distance in distances) if distances else 0.0
        return {
            section_id: downstream_signed - float(signed_distance)
            for section_id, signed_distance in zip(ids, distances)
        }

    @staticmethod
    def _multi_manning_column_groups():
        return ((0, 1, 2), (3, 4, 5))

    def _iter_multi_manning_cells(self):
        """Yield (id_item, abscissa_item, n_item) from both compact blocks."""
        for row in range(self.multi_manning_table.rowCount()):
            for id_col, abscissa_col, n_col in self._multi_manning_column_groups():
                yield (
                    self.multi_manning_table.item(row, id_col),
                    self.multi_manning_table.item(row, abscissa_col),
                    self.multi_manning_table.item(row, n_col),
                )

    def _fit_multi_manning_column_widths(self):
        """Size both ST/abscissa/Manning blocks identically."""
        sample_n = ("{:.4f}".format(float(self.manning.maximum()))).replace(".", ",")
        base_n_width = self.multi_manning_table.fontMetrics().horizontalAdvance(sample_n) + 18
        # User-requested +110% width => 210% of the previous n-Manning width.
        n_width = int(round(base_n_width * 2.10))
        header_abs = "Abscisa (m)"
        sample_abs = "99999,99"
        abs_width = max(
            self.multi_manning_table.fontMetrics().horizontalAdvance(header_abs) + 16,
            self.multi_manning_table.fontMetrics().horizontalAdvance(sample_abs) + 12,
        )
        for id_col, abscissa_col, n_col in self._multi_manning_column_groups():
            self.multi_manning_table.resizeColumnToContents(id_col)
            self.multi_manning_table.setColumnWidth(abscissa_col, abs_width)
            self.multi_manning_table.setColumnWidth(n_col, n_width)

    def _fit_multi_manning_table_height(self):
        rows = min(6, max(1, self.multi_manning_table.rowCount()))
        row_height = max(20, self.multi_manning_table.verticalHeader().defaultSectionSize())
        target = self.multi_manning_table.horizontalHeader().height() + rows * row_height + 6
        target = max(92, min(168, int(target)))
        self.multi_manning_table.setFixedHeight(target)

    def _refresh_multi_manning_table(self, *_args):
        previous = {}
        for id_item, _abscissa_item, n_item in self._iter_multi_manning_cells():
            if id_item is not None and n_item is not None and id_item.text():
                try:
                    previous[id_item.text()] = float(n_item.text().replace(",", "."))
                except ValueError:
                    pass
        common_n = float(self.manning.value())
        abscissae = self._multi_section_abscissa_by_id()
        compact_rows = self._multi_manning_table_rows()
        self.multi_manning_table.blockSignals(True)
        try:
            self.multi_manning_table.clearContents()
            self.multi_manning_table.setRowCount(len(compact_rows))
            for row, pair in enumerate(compact_rows):
                for block_index, section_id in enumerate(pair):
                    if not section_id:
                        continue
                    id_col, abscissa_col, n_col = self._multi_manning_column_groups()[block_index]
                    id_item = QTableWidgetItem(section_id)
                    id_item.setFlags(id_item.flags() & ~Qt.ItemIsEditable)
                    if section_id == "ST0":
                        id_font = id_item.font()
                        id_font.setBold(True)
                        id_item.setFont(id_font)
                    self.multi_manning_table.setItem(row, id_col, id_item)
                    abscissa_item = QTableWidgetItem(
                        ("{:.2f}".format(float(abscissae.get(section_id, 0.0)))).replace(".", ",")
                    )
                    abscissa_item.setFlags(abscissa_item.flags() & ~Qt.ItemIsEditable)
                    self.multi_manning_table.setItem(row, abscissa_col, abscissa_item)
                    n_value = previous.get(section_id, common_n)
                    self.multi_manning_table.setItem(
                        row, n_col, QTableWidgetItem(("{:.4f}".format(n_value)).replace(".", ","))
                    )
            self._fit_multi_manning_column_widths()
            self._fit_multi_manning_table_height()
        finally:
            self.multi_manning_table.blockSignals(False)
        self._update_multi_manning_controls()

    def _refresh_multi_manning_defaults(self, *_args):
        if self.multi_manning_mode.currentIndex() != 0:
            return
        common_n = float(self.manning.value())
        self.multi_manning_table.blockSignals(True)
        try:
            for id_item, _abscissa_item, n_item in self._iter_multi_manning_cells():
                if id_item is not None and id_item.text() and n_item is not None:
                    n_item.setText(("{:.4f}".format(common_n)).replace(".", ","))
        finally:
            self.multi_manning_table.blockSignals(False)

    def _update_multi_manning_controls(self, *_args):
        enabled = self.calculation_mode.currentIndex() == 1 and self.multi_manning_mode.currentIndex() == 1
        self.multi_manning_table.setEnabled(enabled)
        self.multi_manning_table.setVisible(self.calculation_mode.currentIndex() == 1)

    def _manning_by_section_id(self):
        common_n = float(self.manning.value())
        values = {section_id: common_n for section_id in self._multi_section_ids()}
        if self.multi_manning_mode.currentIndex() != 1:
            return values
        for id_item, _abscissa_item, n_item in self._iter_multi_manning_cells():
            if id_item is None or n_item is None or not id_item.text():
                continue
            try:
                value = float(n_item.text().strip().replace(",", "."))
            except ValueError as exc:
                raise HydraulicComputationError(
                    "Rugosidad Manning no válida en {}.".format(id_item.text())
                ) from exc
            if not (0.005 <= value <= 0.300):
                raise HydraulicComputationError(
                    "La rugosidad Manning de {} debe estar entre 0,005 y 0,300.".format(id_item.text())
                )
            values[id_item.text()] = value
        return values

    def _browse_output(self):
        path = QFileDialog.getExistingDirectory(
            self,
            "Directorio de trabajo de HidroCAUMAX",
            self.output_directory.text().strip() or str(results_root()),
        )
        if path:
            self.output_directory.setText(path)
            self._fit_path_edit(self.output_directory)
            self._mark_drainage_inputs_changed()

    def _open_output_folder(self):
        path = self._hydraulics_output_directory(create=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(path))

    def _file_path_row(self, parent, line_edit, kind):
        row = QWidget(parent)
        layout = QHBoxLayout(row)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        browse = QPushButton("…", row)
        browse.setMaximumWidth(42)
        browse.setToolTip("Seleccionar fichero")
        browse.clicked.connect(lambda _checked=False, k=kind: self._browse_input(k))
        layout.addWidget(line_edit, 1)
        choose = QPushButton("QGIS", row)
        choose.setToolTip("Elegir una capa del proyecto")
        choose.clicked.connect(lambda: self._choose_layer(line_edit, kind))
        layout.addWidget(choose)
        layout.addWidget(browse)
        return row

    def _fit_path_edit(self, line_edit):
        line_edit.setMinimumWidth(140)
        line_edit.setToolTip(line_edit.text().strip())

    @staticmethod
    def _set_input_layer(field, layer):
        if isinstance(layer, QgsRasterLayer):
            field.setText(HydraulicDialog._clean_layer_source(layer))
        else:
            field.setText("QGIS:" + layer.id())
            field.setCursorPosition(0)
            field.setToolTip(layer.name())

    def _choose_layer(self, field, kind):
        menu = QMenu(self)
        choices = {}
        for layer in QgsProject.instance().mapLayers().values():
            if not layer.isValid():
                continue
            if kind == "dem":
                if not isinstance(layer, QgsRasterLayer) or not os.path.isfile(self._clean_layer_source(layer)):
                    continue
            elif not isinstance(layer, QgsVectorLayer) or layer.geometryType() != (
                    QgsWkbTypes.LineGeometry if kind == "network" else QgsWkbTypes.PointGeometry):
                continue
            choices[menu.addAction(layer.name())] = layer.id()
        if not choices:
            self._set_drainage_generation_status("No hay capas compatibles en el proyecto.", "#7a5600")
            return
        selected = menu.exec_(field.mapToGlobal(field.rect().bottomLeft()))
        if selected in choices:
            layer = QgsProject.instance().mapLayer(choices[selected])
            if layer is not None:
                self._set_input_layer(field, layer)

    def _fit_topography_paths(self):
        for line_edit in (
            self.dem_path,
            self.output_directory,
            self.outlet_path,
        ):
            self._fit_path_edit(line_edit)

    def _browse_input(self, kind):
        specs = {
            "dem": (self.dem_path, "Seleccionar MDT Sector", "Ráster (*.tif *.tiff *.vrt);;Todos los ficheros (*.*)"),
            "outlet": (self.outlet_path, "Seleccionar punto de estudio", "Vector (*.shp *.gpkg *.geojson);;Todos los ficheros (*.*)"),
            "network": (self.network_path, "Seleccionar red de drenaje", "Vector (*.shp *.gpkg *.geojson);;Todos los ficheros (*.*)"),
        }
        line_edit, title, file_filter = specs[kind]
        current = line_edit.text().strip()
        start_dir = os.path.dirname(current) if current else ""
        path, _selected = QFileDialog.getOpenFileName(self, title, start_dir, file_filter)
        if path:
            line_edit.setText(os.path.normpath(path))
            self._fit_path_edit(line_edit)
            if kind == "dem":
                self._mark_drainage_inputs_changed()
            else:
                self._schedule_auto_recalculation()

    @staticmethod
    def _clean_layer_source(layer):
        source = layer.source() or ""
        # Shapefiles and rasters are plain paths. Provider options (e.g. GPKG)
        # are intentionally removed here because this field represents a file path.
        return source.split("|", 1)[0]

    def _refresh_layers(self):
        """Prefer the D8 layers published by HidroCAUMAX, including in-memory networks."""
        for layer in QgsProject.instance().mapLayers().values():
            if not layer.isValid():
                continue
            role = layer.customProperty("HidroCAUMAX/drainage_role", "")
            if role == "dem" and isinstance(layer, QgsRasterLayer):
                self._set_input_layer(self.dem_path, layer)
            elif role == "network" and isinstance(layer, QgsVectorLayer):
                self._set_input_layer(self.network_path, layer)
            elif role == "closure" and isinstance(layer, QgsVectorLayer):
                self._set_input_layer(self.outlet_path, layer)

    @staticmethod
    def _normalized_local_path(path):
        """Normalize a path copied from a widget without changing its target."""
        value = str(path or "").replace("\ufeff", "").replace("\u200b", "").strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
            value = value[1:-1].strip()
        if not value:
            return ""
        return os.path.normpath(os.path.expandvars(os.path.expanduser(value)))

    @classmethod
    def _layer_from_path_detailed(
        cls,
        path,
        expected_type,
        expected_geometry=None,
        label="fichero",
    ):
        """Return a valid layer and a precise error for one local input path."""
        normalized_path = cls._normalized_local_path(path)
        if not normalized_path:
            return None, "La ruta de {} está vacía.".format(label)

        target = os.path.normcase(os.path.abspath(normalized_path))

        if normalized_path.startswith("QGIS:"):
            layer = QgsProject.instance().mapLayer(normalized_path[5:])
            if (isinstance(layer, expected_type) and layer.isValid() and layer.crs().isValid()
                    and (expected_geometry is None or layer.geometryType() == expected_geometry)):
                return layer, ""
            return None, "Seleccione de nuevo la capa de {}.".format(label)

        # Reuse an OGR layer when Windows has its companion files open.
        for candidate in QgsProject.instance().mapLayers().values():
            if not isinstance(candidate, expected_type) or not candidate.isValid():
                continue
            source = cls._normalized_local_path(cls._clean_layer_source(candidate))
            if not source:
                continue
            if os.path.normcase(os.path.abspath(source)) != target:
                continue
            if (
                expected_geometry is not None
                and candidate.geometryType() != expected_geometry
            ):
                return None, (
                    "{} existe y está cargada, pero no es una capa lineal. Ruta: {}"
                ).format(label, normalized_path)
            return candidate, ""

        if not os.path.isfile(normalized_path):
            return None, "No existe el fichero de {}: {}".format(
                label, normalized_path
            )

        if expected_type is QgsVectorLayer and normalized_path.lower().endswith(".shp"):
            stem = os.path.splitext(normalized_path)[0]
            missing = [
                stem + extension
                for extension in (".shx", ".dbf")
                if not os.path.isfile(stem + extension)
            ]
            if missing:
                return None, (
                    "El shapefile de {} está incompleto; faltan: {}"
                ).format(label, ", ".join(os.path.basename(item) for item in missing))

        name = os.path.splitext(os.path.basename(normalized_path))[0]
        try:
            if expected_type is QgsRasterLayer:
                layer = QgsRasterLayer(normalized_path, name, "gdal")
            else:
                layer = QgsVectorLayer(normalized_path, name, "ogr")
        except Exception as exc:  # pylint: disable=broad-except
            return None, "No se pudo abrir {}: {} ({})".format(
                label, normalized_path, exc
            )

        if not isinstance(layer, expected_type) or not layer.isValid():
            provider_error = ""
            try:
                provider_error = str(layer.error().summary() or "").strip()
            except Exception:  # pylint: disable=broad-except
                provider_error = ""
            detail = " Detalle de QGIS: {}".format(provider_error) if provider_error else ""
            return None, "QGIS no puede abrir {} en la ruta {}.{}".format(
                label, normalized_path, detail
            )

        if expected_geometry is not None and layer.geometryType() != expected_geometry:
            return None, "{} no contiene geometría lineal: {}".format(
                label, normalized_path
            )
        return layer, ""

    @classmethod
    def _layer_from_path(cls, path, expected_type, expected_geometry=None):
        layer, _error = cls._layer_from_path_detailed(
            path,
            expected_type,
            expected_geometry,
        )
        return layer

    @staticmethod
    def _first_point(layer):
        selected = layer.selectedFeatures()
        features = selected or list(layer.getFeatures())
        if not features:
            raise HydraulicComputationError("La capa del punto de estudio no contiene puntos.")
        geom = features[0].geometry()
        if geom.isEmpty():
            raise HydraulicComputationError("La geometría del punto de cierre está vacía.")
        if geom.isMultipart():
            points = geom.asMultiPoint()
            if not points:
                raise HydraulicComputationError("No se pudo leer el punto de cierre.")
            return QgsPointXY(points[0])
        return QgsPointXY(geom.asPoint())

    @staticmethod
    def _parts(geometry):
        if geometry.isMultipart():
            return [part for part in geometry.asMultiPolyline() if len(part) >= 2]
        part = geometry.asPolyline()
        return [part] if len(part) >= 2 else []

    @classmethod
    def _nearest_line_part(cls, network, point_in_network_crs):
        point_geom = QgsGeometry.fromPointXY(point_in_network_crs)
        best = None
        for feature in network.getFeatures():
            for part in cls._parts(feature.geometry()):
                line_geom = QgsGeometry.fromPolylineXY([QgsPointXY(p) for p in part])
                distance = line_geom.distance(point_geom)
                if best is None or distance < best[0]:
                    best = (distance, line_geom, feature.id())
        if best is None:
            raise HydraulicComputationError("La capa de drenaje no contiene líneas válidas.")
        line_geom = best[1]
        chainage = line_geom.lineLocatePoint(point_geom)
        if chainage < 0:
            raise HydraulicComputationError("No se pudo proyectar el punto sobre la red de drenaje.")
        snapped_geom = line_geom.interpolate(chainage)
        snapped = QgsPointXY(snapped_geom.asPoint())
        delta = min(5.0, max(0.5, line_geom.length() * 0.01))
        p1 = QgsPointXY(line_geom.interpolate(max(0.0, chainage - delta)).asPoint())
        p2 = QgsPointXY(line_geom.interpolate(min(line_geom.length(), chainage + delta)).asPoint())
        dx, dy = p2.x() - p1.x(), p2.y() - p1.y()
        norm = math.hypot(dx, dy)
        if norm <= 1e-9:
            raise HydraulicComputationError("No se pudo determinar la dirección local del cauce.")
        tangent = (dx / norm, dy / norm)
        normal = (-tangent[1], tangent[0])
        return line_geom, chainage, snapped, tangent, normal

    @staticmethod
    def _azimuth_deg(vector):
        """Azimuth clockwise from north for an (east, north) unit vector."""
        return (math.degrees(math.atan2(float(vector[0]), float(vector[1]))) + 360.0) % 360.0

    @classmethod
    def _flow_aligned_orientation(cls, dem, source_crs, line_geom, chainage, fallback_tangent, *, directed_d8=False):
        """Return downstream flow tangent and its exact transverse normal.

        The local channel axis is sampled on both sides of the closure point.  DEM
        elevations orient that local axis from higher to lower ground, making the
        result independent of the digitising direction of the drainage line.  If
        DEM values are unavailable or effectively level, the geometric local
        tangent is retained; the section remains exactly orthogonal in every case.
        """
        if directed_d8:
            return fallback_tangent, (-fallback_tangent[1], fallback_tangent[0]), "Sentido aguas abajo de la red D8 de la cuenca."
        length = float(line_geom.length())
        if length <= 1e-9:
            raise HydraulicComputationError("No se pudo determinar la dirección local del flujo.")

        delta = min(10.0, max(1.0, length * 0.01))
        s1 = max(0.0, float(chainage) - delta)
        s2 = min(length, float(chainage) + delta)
        if s2 - s1 <= 1e-6:
            tangent = (float(fallback_tangent[0]), float(fallback_tangent[1]))
            normal = (-tangent[1], tangent[0])
            return tangent, normal, "Dirección local geométrica (sin tramo suficiente para orientar con MDT)."

        p1 = QgsPointXY(line_geom.interpolate(s1).asPoint())
        p2 = QgsPointXY(line_geom.interpolate(s2).asPoint())
        dx, dy = p2.x() - p1.x(), p2.y() - p1.y()
        norm = math.hypot(dx, dy)
        if norm <= 1e-9:
            tangent = (float(fallback_tangent[0]), float(fallback_tangent[1]))
        else:
            tangent = (dx / norm, dy / norm)

        z1 = cls._sample_dem(dem, p1, source_crs)
        z2 = cls._sample_dem(dem, p2, source_crs)
        note = "Dirección local de flujo orientada por el MDT."
        if z1 is not None and z2 is not None and abs(float(z1) - float(z2)) > 1e-3:
            # p1 -> p2 is downstream only when elevation decreases in that sense.
            if float(z2) > float(z1):
                tangent = (-tangent[0], -tangent[1])
        else:
            note = "Dirección local geométrica; MDT sin desnivel suficiente para resolver el sentido aguas abajo."

        tnorm = math.hypot(tangent[0], tangent[1])
        if tnorm <= 1e-9:
            raise HydraulicComputationError("No se pudo determinar la dirección local del flujo.")
        tangent = (tangent[0] / tnorm, tangent[1] / tnorm)
        normal = (-tangent[1], tangent[0])
        # Numerical invariant: ST and flow vector must be perpendicular.
        if abs(tangent[0] * normal[0] + tangent[1] * normal[1]) > 1e-10:
            raise HydraulicComputationError("No se pudo construir una ST perpendicular a la dirección del flujo.")
        return tangent, normal, note

    @staticmethod
    def _sample_dem(dem, point, source_crs):
        sample_point = QgsPointXY(point)
        if source_crs != dem.crs():
            transform = QgsCoordinateTransform(source_crs, dem.crs(), QgsProject.instance())
            sample_point = transform.transform(sample_point)
        value, ok = dem.dataProvider().sample(sample_point, 1)
        if not ok or value is None or not math.isfinite(float(value)):
            return None
        return float(value)

    @staticmethod
    def _dem_resolution_m(dem):
        """Return the representative native DEM cell size when map units are metres."""
        try:
            if dem is not None and dem.isValid() and dem.crs().mapUnits() == QgsUnitTypes.DistanceMeters:
                dx = abs(float(dem.rasterUnitsPerPixelX()))
                dy = abs(float(dem.rasterUnitsPerPixelY()))
                values = [value for value in (dx, dy) if math.isfinite(value) and value > 1e-9]
                if values:
                    return max(values)
        except Exception:
            pass
        return 0.0

    def _sync_sample_spacing_to_dem(self, *_args):
        """Use MDT Sector resolution as the default transverse sampling interval."""
        try:
            path = self._normalized_local_path(self.dem_path.text())
            if not path or not os.path.isfile(path):
                return
            dem = QgsRasterLayer(path, "MDT Sector · resolución", "gdal")
            resolution = self._dem_resolution_m(dem)
            if resolution <= 1e-9:
                return
            previous = self.sample_spacing.blockSignals(True)
            self.sample_spacing.setValue(max(self.sample_spacing.minimum(), min(self.sample_spacing.maximum(), resolution)))
            self.sample_spacing.blockSignals(previous)
            self.sample_spacing.setToolTip(
                "Resolución del MDT Sector: {:.3f} m. Este es el valor automático. "
                "Puede indicar una equidistancia menor y el corte se densificará por interpolación.".format(resolution)
            )
        except Exception:
            pass

    @classmethod
    def _profile(cls, dem, source_crs, center, normal, width, spacing):
        """Cut a total-width ST centred on the drainage point.

        The requested spacing controls the represented geometry. When it is finer
        than the native MDT cell size, elevations are linearly interpolated from a
        native-resolution cut; this adds geometric sampling without pretending the
        raster contains new measured detail.
        """
        requested_spacing = max(1e-9, float(spacing))
        width = float(width)
        half = width / 2.0
        dem_spacing = cls._dem_resolution_m(dem)

        def point_at(distance):
            offset = float(distance) - half
            return QgsPointXY(
                center.x() + normal[0] * offset,
                center.y() + normal[1] * offset,
            )

        def sampled_profile(step):
            count = max(2, int(math.ceil(width / max(1e-9, float(step)))))
            actual = width / count
            profile = []
            points = []
            for index in range(count + 1):
                distance = index * actual
                point = point_at(distance)
                elevation = cls._sample_dem(dem, point, source_crs)
                profile.append((distance, float(elevation) if elevation is not None else float("nan")))
                points.append(point)
            return profile, points

        # First cut: never denser than the native grid when the user requests a
        # sub-cell interval. This is the source geometry for interpolation.
        source_step = dem_spacing if dem_spacing > 1e-9 and requested_spacing < dem_spacing else requested_spacing
        source_profile, _source_points = sampled_profile(source_step)

        valid = [index for index, (_x, z) in enumerate(source_profile) if math.isfinite(z)]
        if len(valid) < max(5, int(len(source_profile) * 0.65)):
            raise HydraulicComputationError(
                "El MDT no cubre suficientemente la sección transversal. Aumente o reduzca su longitud."
            )
        for index, (x, z) in enumerate(source_profile):
            if math.isfinite(z):
                continue
            left = next((j for j in range(index - 1, -1, -1) if math.isfinite(source_profile[j][1])), None)
            right = next((j for j in range(index + 1, len(source_profile)) if math.isfinite(source_profile[j][1])), None)
            if left is None or right is None:
                raise HydraulicComputationError("La sección sale fuera del MDT en uno de sus extremos.")
            x1, z1 = source_profile[left]
            x2, z2 = source_profile[right]
            source_profile[index] = (x, z1 + (z2 - z1) * (x - x1) / max(1e-9, x2 - x1))

        # If the user requested a finer interval, densify the cut by linear
        # interpolation of the native-resolution terrain profile.
        if requested_spacing + 1e-9 < source_step:
            count = max(2, int(math.ceil(width / requested_spacing)))
            actual = width / count
            profile = []
            map_points = []
            source_x = [float(p[0]) for p in source_profile]
            source_z = [float(p[1]) for p in source_profile]
            j = 0
            for index in range(count + 1):
                distance = index * actual
                while j + 1 < len(source_x) - 1 and source_x[j + 1] < distance:
                    j += 1
                x1, x2 = source_x[j], source_x[min(j + 1, len(source_x) - 1)]
                z1, z2 = source_z[j], source_z[min(j + 1, len(source_z) - 1)]
                ratio = 0.0 if abs(x2 - x1) <= 1e-12 else (distance - x1) / (x2 - x1)
                elevation = z1 + (z2 - z1) * ratio
                profile.append((distance, elevation))
                map_points.append(point_at(distance))
        else:
            profile = source_profile
            map_points = [point_at(distance) for distance, _z in profile]

        # Explicit invariant requested by the UI: 0 m is the left end, total
        # width is exact, and the drainage point lies at width/2.
        origin = float(profile[0][0])
        if abs(origin) > 1e-12:
            profile = [(float(x) - origin, float(z)) for x, z in profile]
        return profile, map_points

    @classmethod
    def _automatic_slope(cls, dem, source_crs, line_geom, chainage, reach):
        half = min(reach / 2.0, max(1.0, line_geom.length() / 2.0))
        start = max(0.0, chainage - half)
        end = min(line_geom.length(), chainage + half)
        if end - start < 2.0:
            raise HydraulicComputationError("El tramo de red disponible es demasiado corto para calcular la pendiente.")
        p1 = QgsPointXY(line_geom.interpolate(start).asPoint())
        p2 = QgsPointXY(line_geom.interpolate(end).asPoint())
        z1 = cls._sample_dem(dem, p1, source_crs)
        z2 = cls._sample_dem(dem, p2, source_crs)
        if z1 is None or z2 is None:
            raise HydraulicComputationError("No se pudo muestrear el MDT para calcular la pendiente longitudinal.")
        slope = abs(z1 - z2) / (end - start)
        if slope <= 1e-7:
            raise HydraulicComputationError(
                "La pendiente automática resulta prácticamente nula; active la pendiente indicada."
            )
        return slope, z1, z2, end - start

    @staticmethod
    def _level_crossing_x(x0, z0, x1, z1, water_level):
        """Return the water-level crossing inside one profile segment.

        The elevation increment is deliberately kept signed.  Using ``max`` on
        ``z1 - z0`` corrupts descending (left-bank) segments because a negative
        denominator is replaced by a tiny positive number, producing coordinates
        many orders of magnitude outside the section and ultimately overflowing Qt.
        """
        dz = float(z1) - float(z0)
        if abs(dz) <= 1e-12:
            # A true wet/dry transition cannot occur on a perfectly horizontal
            # segment; choose the nearest endpoint as a safe numerical fallback.
            return float(x0 if abs(water_level - z0) <= abs(water_level - z1) else x1)
        ratio = (float(water_level) - float(z0)) / dz
        ratio = min(1.0, max(0.0, ratio))
        return float(x0) + ratio * (float(x1) - float(x0))

    @classmethod
    def _wetted_profile(cls, profile, water_level, bed_index):
        below = [z < water_level for _x, z in profile]
        if not below[bed_index]:
            return [], True
        left = bed_index
        while left > 0 and below[left - 1]:
            left -= 1
        right = bed_index
        while right < len(profile) - 1 and below[right + 1]:
            right += 1
        points = []
        overflow = left == 0 or right == len(profile) - 1
        if left > 0:
            x0, z0 = profile[left - 1]
            x1, z1 = profile[left]
            crossing_x = cls._level_crossing_x(x0, z0, x1, z1, water_level)
            points.append((crossing_x, water_level))
        else:
            points.append(profile[left])
        points.extend(profile[left : right + 1])
        if right < len(profile) - 1:
            x0, z0 = profile[right]
            x1, z1 = profile[right + 1]
            crossing_x = cls._level_crossing_x(x0, z0, x1, z1, water_level)
            points.append((crossing_x, water_level))
        elif points[-1] != profile[right]:
            points.append(profile[right])
        return points, overflow

    @classmethod
    def _hydraulic_properties(cls, profile, water_level, bed_index):
        wet, overflow = cls._wetted_profile(profile, water_level, bed_index)
        if len(wet) < 2:
            return None
        area = 0.0
        perimeter = 0.0
        for (x1, z1), (x2, z2) in zip(wet[:-1], wet[1:]):
            dx = abs(x2 - x1)
            d1 = max(0.0, water_level - z1)
            d2 = max(0.0, water_level - z2)
            area += 0.5 * (d1 + d2) * dx
            perimeter += math.hypot(dx, z2 - z1)
        profile_min_x = min(x for x, _z in profile)
        profile_max_x = max(x for x, _z in profile)
        profile_width = profile_max_x - profile_min_x
        tolerance = max(1e-6, profile_width * 1e-9)
        if any((not math.isfinite(x)) or x < profile_min_x - tolerance or x > profile_max_x + tolerance for x, _z in wet):
            raise HydraulicComputationError(
                "La geometría mojada calculada sale fuera de la sección transversal. Revise el MDT y la sección."
            )
        top_width = max(0.0, wet[-1][0] - wet[0][0])
        if (not math.isfinite(top_width)) or top_width > profile_width + tolerance:
            raise HydraulicComputationError(
                "La anchura mojada calculada no es físicamente compatible con la longitud de la sección."
            )
        radius = area / perimeter if perimeter > 0 else 0.0
        if not all(math.isfinite(value) and value >= 0.0 for value in (area, perimeter, radius)):
            raise HydraulicComputationError(
                "La geometría hidráulica contiene valores no válidos. Revise el perfil transversal."
            )
        return {
            "area": area,
            "perimeter": perimeter,
            "radius": radius,
            "top_width": top_width,
            "wet": wet,
            "overflow": overflow,
        }

    @classmethod
    def _velocity_distribution_1d(cls, profile, result, discharge, manning_n, max_slices=36):
        """HEC-RAS-style 1D flow distribution by vertical slices.

        The global 1D solution remains authoritative. Each slice receives a
        conveyance from its *real bed perimeter only* (imaginary vertical slice
        boundaries are not wetted perimeter), then all slice discharges are
        scaled by one common factor so their sum is exactly the simulated Q.
        """
        wet = [(float(x), float(z)) for x, z in (result.get("wet") or [])]
        if len(wet) < 2:
            return []
        water_level = float(result.get("water_level", 0.0))
        discharge = float(discharge)
        manning_n = max(1e-9, float(manning_n))
        x_left, x_right = float(wet[0][0]), float(wet[-1][0])
        width = x_right - x_left
        if width <= 1e-9 or discharge <= 0.0:
            return []
        # Follow the terrain resolution where possible, capped to a readable
        # number of slices (HEC-RAS itself uses a finite slice discretisation).
        slice_count = max(8, min(int(max_slices), max(8, len(wet) - 1)))
        dx_slice = width / float(slice_count)

        def interp_on_segment(xa, za, xb, zb, x):
            if abs(xb - xa) <= 1e-12:
                return 0.5 * (za + zb)
            t = (x - xa) / (xb - xa)
            return za + t * (zb - za)

        cells = []
        for index in range(slice_count):
            a = x_left + index * dx_slice
            b = x_right if index == slice_count - 1 else x_left + (index + 1) * dx_slice
            area = 0.0
            perimeter = 0.0
            bed_points = []
            for (xa, za), (xb, zb) in zip(wet[:-1], wet[1:]):
                seg_lo, seg_hi = min(xa, xb), max(xa, xb)
                ca, cb = max(a, seg_lo), min(b, seg_hi)
                if cb <= ca + 1e-12:
                    continue
                zca = interp_on_segment(xa, za, xb, zb, ca)
                zcb = interp_on_segment(xa, za, xb, zb, cb)
                d1 = max(0.0, water_level - zca)
                d2 = max(0.0, water_level - zcb)
                area += 0.5 * (d1 + d2) * (cb - ca)
                perimeter += math.hypot(cb - ca, zcb - zca)
                if not bed_points or abs(bed_points[-1][0] - ca) > 1e-9:
                    bed_points.append((ca, zca))
                else:
                    bed_points[-1] = (ca, zca)
                bed_points.append((cb, zcb))
            if area <= 1e-12 or perimeter <= 1e-12 or len(bed_points) < 2:
                continue
            radius = area / perimeter
            conveyance = (1.0 / manning_n) * area * radius ** (2.0 / 3.0)
            cells.append({
                "index": index, "x0": a, "x1": b, "area": area,
                "perimeter": perimeter, "radius": radius, "conveyance": conveyance,
                "bed_points": bed_points, "manning_n": manning_n,
            })
        total_k = sum(float(cell["conveyance"]) for cell in cells)
        if total_k <= 1e-12:
            return []
        # Exact discharge closure: Q_i = Q * K_i / ΣK_i. This is algebraically
        # equivalent to applying one common correction to all preliminary slices.
        running_q = 0.0
        for index, cell in enumerate(cells):
            if index == len(cells) - 1:
                qi = discharge - running_q
            else:
                qi = discharge * float(cell["conveyance"]) / total_k
                running_q += qi
            cell["discharge"] = qi
            cell["velocity"] = qi / max(1e-12, float(cell["area"]))
            cell["flow_pct"] = 100.0 * qi / discharge
        closure = sum(float(cell["discharge"]) for cell in cells)
        error = closure - discharge
        for cell in cells:
            cell["closure_error"] = error
        return cells

    @classmethod
    def _solve_manning(cls, profile, discharge, manning_n, slope):
        # The channel is the enclosed trough associated with the drainage-line
        # crossing, not necessarily the absolute minimum of a very long cut.
        bed_index = cls._section_bed_index(profile)
        bed = float(profile[bed_index][1])
        high = cls._section_bank_limit(profile, bed_index) - 1e-4
        if high <= bed + 1e-3:
            raise HydraulicComputationError(
                "No se identifican dos márgenes más altas que el talweg junto al punto de estudio. "
                "Revise el MDT y que la ST corte transversalmente el cauce."
            )

        def capacity(level):
            props = cls._hydraulic_properties(profile, level, bed_index)
            if not props or props["area"] <= 0 or props["radius"] <= 0:
                return 0.0, props
            q = (1.0 / manning_n) * props["area"] * props["radius"] ** (2.0 / 3.0) * math.sqrt(slope)
            return q, props

        max_q, max_props = capacity(high)
        if max_q < discharge:
            raise HydraulicComputationError(
                "El caudal solicitado ({:.3f} m³/s) supera la capacidad contenida por la sección antes de sus extremos "
                "({:.3f} m³/s). Amplíe la sección o revise caudal, rugosidad y pendiente.".format(discharge, max_q)
            )
        low = bed + 1e-5
        props = max_props
        for _ in range(90):
            mid = 0.5 * (low + high)
            q_mid, props = capacity(mid)
            if q_mid < discharge:
                low = mid
            else:
                high = mid
        water_level = 0.5 * (low + high)
        _q, props = capacity(water_level)
        depth = water_level - bed
        velocity = discharge / props["area"]
        hydraulic_depth = props["area"] / max(1e-9, props["top_width"])
        froude = velocity / math.sqrt(9.80665 * max(1e-9, hydraulic_depth))
        shear_stress = 1000.0 * 9.80665 * props["radius"] * float(slope)
        stream_power = shear_stress * velocity
        return {
            **props,
            "water_level": water_level,
            "bed_elevation": bed,
            "bed_x": float(profile[bed_index][0]),
            "depth": depth,
            "velocity": velocity,
            "froude": froude,
            "regime": "subcrítico" if froude < 0.95 else ("crítico" if froude <= 1.05 else "supercrítico"),
        }

    @classmethod
    def _solve_discharge_for_level(cls, profile, water_level, manning_n, slope):
        """Invert Manning: compute Q associated with an absolute water-surface elevation."""
        bed_index = cls._section_bed_index(profile)
        bed = float(profile[bed_index][1])
        water_level = float(water_level)
        if water_level <= bed + 1e-6:
            raise HydraulicComputationError(
                "La cota de agua indicada debe ser superior a la cota del fondo/talweg ({:.3f} m).".format(bed)
            )
        props = cls._hydraulic_properties(profile, water_level, bed_index)
        if not props or props["area"] <= 0.0 or props["radius"] <= 0.0:
            raise HydraulicComputationError("La cota de agua indicada no genera una geometría mojada válida.")
        if props.get("overflow"):
            raise HydraulicComputationError(
                "La cota de agua indicada alcanza un extremo de la ST. Amplíe la longitud de la sección para contener la lámina."
            )
        discharge = (1.0 / float(manning_n)) * props["area"] * props["radius"] ** (2.0 / 3.0) * math.sqrt(float(slope))
        if not math.isfinite(discharge) or discharge <= 0.0:
            raise HydraulicComputationError("No se pudo obtener un caudal Manning válido para la cota indicada.")
        velocity = discharge / props["area"]
        hydraulic_depth = props["area"] / max(1e-9, props["top_width"])
        froude = velocity / math.sqrt(9.80665 * max(1e-9, hydraulic_depth))
        return {
            **props,
            "water_level": water_level,
            "bed_elevation": bed,
            "bed_x": float(profile[bed_index][0]),
            "depth": water_level - bed,
            "velocity": velocity,
            "froude": froude,
            "regime": "subcrítico" if froude < 0.95 else ("crítico" if froude <= 1.05 else "supercrítico"),
            "friction_slope": float(slope),
            "energy_head": water_level + velocity * velocity / (2.0 * 9.80665),
            "discharge": discharge,
        }

    @staticmethod
    def _section_bed_index(profile):
        """Return the enclosed talweg most plausibly linked to the network crossing.

        The drainage line crosses the ST near its geometric centre. A long cut may
        continue beyond a bank and encounter a lower field, hollow or second
        channel; treating that remote absolute minimum as the study channel causes
        the false "section does not enclose the channel" warning.
        """
        if not profile:
            raise HydraulicComputationError("La sección transversal no contiene puntos válidos.")
        if len(profile) < 3:
            return min(range(len(profile)), key=lambda i: float(profile[i][1]))
        xs = [float(point[0]) for point in profile]
        zs = [float(point[1]) for point in profile]
        centre = 0.5 * (xs[0] + xs[-1])
        width = max(1e-9, xs[-1] - xs[0])
        elevation_span = max(zs) - min(zs)
        relief_tolerance = max(1e-4, elevation_span * 1e-6)
        candidates = []
        for index in range(1, len(profile) - 1):
            elevation = zs[index]
            is_local_minimum = (
                elevation <= zs[index - 1]
                and elevation <= zs[index + 1]
                and (elevation < zs[index - 1] or elevation < zs[index + 1])
            )
            if not is_local_minimum:
                continue
            left_crest = max(zs[:index])
            right_crest = max(zs[index + 1 :])
            relief = min(left_crest, right_crest) - elevation
            if relief > relief_tolerance:
                candidates.append((index, relief))
        if candidates:
            maximum_relief = max(relief for _index, relief in candidates)
            central = [
                item for item in candidates
                if abs(xs[item[0]] - centre) <= width * 0.40
            ]
            candidates = central or candidates
            return min(
                candidates,
                key=lambda item: (
                    abs(xs[item[0]] - centre) / width
                    - 0.20 * item[1] / max(maximum_relief, relief_tolerance),
                    zs[item[0]],
                ),
            )[0]
        # Smooth/monotonic profiles may contain no strict local minimum. Exclude
        # the outer 10 % first so a low endpoint beyond a bank cannot become the
        # talweg merely because the requested cut is long.
        central_indices = [
            index for index, x_value in enumerate(xs)
            if abs(x_value - centre) <= width * 0.40
        ]
        search = central_indices or list(range(len(profile)))
        return min(search, key=lambda index: zs[index])

    @staticmethod
    def _section_bank_limit(profile, bed_index):
        """Highest contained water level from the real crests on both sides."""
        if bed_index <= 0 or bed_index >= len(profile) - 1:
            return float(profile[bed_index][1])
        left_crest = max(float(z) for _x, z in profile[:bed_index])
        right_crest = max(float(z) for _x, z in profile[bed_index + 1 :])
        return min(left_crest, right_crest)

    @classmethod
    def _result_at_level(cls, profile, water_level, discharge, manning_n):
        bed_index = cls._section_bed_index(profile)
        bed = float(profile[bed_index][1])
        props = cls._hydraulic_properties(profile, float(water_level), bed_index)
        if not props or props["overflow"] or props["area"] <= 0 or props["radius"] <= 0 or props["top_width"] <= 0:
            return None
        velocity = float(discharge) / props["area"]
        hydraulic_depth = props["area"] / max(1e-9, props["top_width"])
        froude = velocity / math.sqrt(9.80665 * max(1e-9, hydraulic_depth))
        friction_slope = (float(manning_n) * float(discharge) / (props["area"] * props["radius"] ** (2.0 / 3.0))) ** 2
        shear_stress = 1000.0 * 9.80665 * props["radius"] * friction_slope
        stream_power = shear_stress * velocity
        return {
            **props,
            "water_level": float(water_level),
            "bed_elevation": bed,
            "bed_x": float(profile[bed_index][0]),
            "depth": float(water_level) - bed,
            "velocity": velocity,
            "froude": froude,
            "regime": "subcrítico" if froude < 0.95 else ("crítico" if froude <= 1.05 else "supercrítico"),
            "friction_slope": friction_slope,
            "energy_head": float(water_level) + velocity * velocity / (2.0 * 9.80665),
            "shear_stress": shear_stress,
            "stream_power": stream_power,
        }

    @classmethod
    def _with_energy_terms(cls, profile, result, discharge, manning_n):
        recalculated = cls._result_at_level(profile, result["water_level"], discharge, manning_n)
        if recalculated is None:
            raise HydraulicComputationError("No se pudo evaluar la energía hidráulica en una sección calculada.")
        recalculated["step_method"] = result.get("step_method", "Manning local")
        return recalculated

    @classmethod
    def _momentum_function(cls, result, discharge):
        del cls
        return momentum_function(result, discharge)

    @classmethod
    def _conjugate_subcritical_result(cls, profile, super_result, discharge, manning_n):
        """Return the subcritical conjugate state using momentum conservation.

        The calculation uses the full sampled cross-section rather than the
        rectangular Bélanger equation. It therefore remains meaningful for the
        irregular natural sections produced from the DEM.
        """
        if super_result is None or float(super_result.get("froude", 0.0)) <= 1.0:
            return None
        target_momentum = cls._momentum_function(super_result, discharge)
        bed_index = cls._section_bed_index(profile)
        low = max(float(super_result["water_level"]) + 1e-4, float(profile[bed_index][1]) + 1e-4)
        high = cls._section_bank_limit(profile, bed_index) - 1e-4
        if high <= low + 1e-5:
            return None

        samples = []
        for index in range(321):
            level = low + (high - low) * index / 320.0
            result = cls._result_at_level(profile, level, discharge, manning_n)
            if result is None or float(result.get("froude", 99.0)) >= 1.0:
                continue
            residual = cls._momentum_function(result, discharge) - target_momentum
            if math.isfinite(residual):
                samples.append((level, residual, result))
        if len(samples) < 2:
            return None

        brackets = []
        for first, second in zip(samples[:-1], samples[1:]):
            if first[1] == 0.0:
                brackets.append((first[0], first[0]))
            elif first[1] * second[1] < 0.0:
                brackets.append((first[0], second[0]))
        if not brackets:
            nearest = min(samples, key=lambda item: abs(item[1]))
            relative = abs(nearest[1]) / max(1e-9, abs(target_momentum))
            if relative > 0.015:
                return None
            result = nearest[2]
            result["momentum_function"] = cls._momentum_function(result, discharge)
            result["momentum_mismatch"] = relative
            return result

        a, b = brackets[-1]  # subcritical root, highest-depth admissible branch
        if abs(a - b) <= 1e-12:
            result = cls._result_at_level(profile, a, discharge, manning_n)
        else:
            fa = cls._momentum_function(cls._result_at_level(profile, a, discharge, manning_n), discharge) - target_momentum
            for _ in range(75):
                mid = 0.5 * (a + b)
                mid_result = cls._result_at_level(profile, mid, discharge, manning_n)
                if mid_result is None:
                    break
                fm = cls._momentum_function(mid_result, discharge) - target_momentum
                if fa * fm <= 0.0:
                    b = mid
                else:
                    a, fa = mid, fm
            result = cls._result_at_level(profile, 0.5 * (a + b), discharge, manning_n)
        if result is None:
            return None
        result["momentum_function"] = cls._momentum_function(result, discharge)
        result["momentum_mismatch"] = abs(result["momentum_function"] - target_momentum) / max(1e-9, abs(target_momentum))
        return result

    @staticmethod
    def _hydraulic_jump_classification(froude):
        return classify_jump(froude)

    @classmethod
    def _solve_regime_branch(
        cls, sections, discharge, start_index, direction, preferred_regime,
        k_contraction=0.10, k_expansion=0.30,
    ):
        """Propagate one forced hydraulic branch without mutating section results."""
        count = len(sections)
        results = [None] * count
        start_section = sections[start_index]
        start_n = float(start_section.get("manning_n", 0.035))
        start = cls._with_energy_terms(
            start_section["profile"], start_section["normal_result"], discharge, start_n
        )
        if start.get("regime") != preferred_regime:
            return results
        start["step_method"] = "Contorno rama {} · Manning local".format(preferred_regime)
        results[start_index] = start

        if direction == "downstream":
            indices = range(start_index + 1, count)
            neighbour_offset = -1
            step_direction = "downstream"
        else:
            indices = range(start_index - 1, -1, -1)
            neighbour_offset = 1
            step_direction = "upstream"
        for index in indices:
            known = results[index + neighbour_offset]
            if known is None:
                break
            distance = abs(
                float(sections[index]["longitudinal_m"])
                - float(sections[index + neighbour_offset]["longitudinal_m"])
            )
            target_n = float(sections[index].get("manning_n", 0.035))
            result = cls._standard_step_target(
                known,
                sections[index]["profile"],
                sections[index]["normal_result"],
                discharge,
                target_n,
                distance,
                step_direction,
                k_contraction,
                k_expansion,
                preferred_regime=preferred_regime,
            )
            if result.get("regime") != preferred_regime:
                break
            result["step_method"] = "Rama {} · {}".format(preferred_regime, result.get("step_method", "Paso estándar"))
            results[index] = result
        return results

    @classmethod
    def _solve_mixed_profile_with_jump(
        cls,
        sections,
        discharge,
        k_contraction=0.10,
        k_expansion=0.30,
        mode="auto",
        momentum_tolerance=0.08,
        fr_super_min=1.05,
        fr_sub_max=0.95,
        forced_abscissa=0.0,
        jump_length_factor=6.0,
        allow_submerged=True,
    ):
        """Solve steady mixed flow with an explicit hydraulic-jump closure.

        Automatic mode intersects a downstream-propagated supercritical branch
        with an upstream-propagated subcritical branch by comparing the actual
        tailwater depth with the conjugate depth obtained from the natural-section
        momentum function. Forced mode imposes the approximate jump abscissa and
        creates the downstream branch from the conjugate state at the nearest ST.
        """
        if len(sections) < 2 or mode == "off":
            solved = cls._solve_longitudinal_profile(
                sections, discharge, k_contraction=k_contraction, k_expansion=k_expansion
            )
            return solved, None

        super_branch = cls._solve_regime_branch(
            sections, discharge, 0, "downstream", "supercrítico", k_contraction, k_expansion
        )
        if super_branch[0] is None:
            solved = cls._solve_longitudinal_profile(
                sections, discharge, k_contraction=k_contraction, k_expansion=k_expansion
            )
            return solved, None

        sub_branch = cls._solve_regime_branch(
            sections, discharge, len(sections) - 1, "upstream", "subcrítico", k_contraction, k_expansion
        )

        event = None
        chosen_index = None
        jump_abscissa = None
        conjugates = [None] * len(sections)
        residuals = [None] * len(sections)

        if mode == "forced":
            max_abscissa = max(float(section.get("abscissa_m", 0.0)) for section in sections)
            jump_abscissa = max(0.0, min(max_abscissa, float(forced_abscissa)))
            eligible = [
                index for index, result in enumerate(super_branch)
                if result is not None and float(result.get("froude", 0.0)) >= float(fr_super_min)
            ]
            if eligible:
                chosen_index = min(
                    eligible,
                    key=lambda index: abs(float(sections[index].get("abscissa_m", 0.0)) - jump_abscissa),
                )
                conjugates[chosen_index] = cls._conjugate_subcritical_result(
                    sections[chosen_index]["profile"], super_branch[chosen_index], discharge,
                    float(sections[chosen_index].get("manning_n", 0.035)),
                )
                if conjugates[chosen_index] is not None:
                    # Build a subcritical branch downstream from the imposed jump.
                    sub_branch = [None] * len(sections)
                    conjugate = conjugates[chosen_index]
                    conjugate["step_method"] = "Resalto forzado · calado conjugado"
                    sub_branch[chosen_index] = conjugate
                    for index in range(chosen_index + 1, len(sections)):
                        known = sub_branch[index - 1]
                        distance = abs(float(sections[index]["longitudinal_m"]) - float(sections[index - 1]["longitudinal_m"]))
                        target_n = float(sections[index].get("manning_n", 0.035))
                        result = cls._standard_step_target(
                            known, sections[index]["profile"], sections[index]["normal_result"], discharge,
                            target_n, distance, "downstream", k_contraction, k_expansion,
                            preferred_regime="subcrítico",
                        )
                        if result.get("regime") != "subcrítico":
                            break
                        result["step_method"] = "Rama subcrítica · {}".format(result.get("step_method", "Paso estándar"))
                        sub_branch[index] = result
        else:
            candidates = []
            for index, super_result in enumerate(super_branch):
                sub_result = sub_branch[index] if index < len(sub_branch) else None
                if super_result is None or sub_result is None:
                    continue
                if float(super_result.get("froude", 0.0)) < float(fr_super_min):
                    continue
                if float(sub_result.get("froude", 99.0)) > float(fr_sub_max):
                    continue
                conjugate = cls._conjugate_subcritical_result(
                    sections[index]["profile"], super_result, discharge,
                    float(sections[index].get("manning_n", 0.035)),
                )
                conjugates[index] = conjugate
                if conjugate is None:
                    continue
                residual = float(sub_result["depth"]) - float(conjugate["depth"])
                residuals[index] = residual
                mismatch = abs(residual) / max(1e-9, float(conjugate["depth"]))
                candidates.append((index, mismatch, residual))

            # Prefer a true sign crossing of tailwater minus conjugate depth.
            for first, second in zip(candidates[:-1], candidates[1:]):
                i0, _m0, r0 = first
                i1, _m1, r1 = second
                if i1 != i0 + 1:
                    continue
                if r0 == 0.0 or r0 * r1 <= 0.0:
                    fraction = 0.0 if abs(r1 - r0) <= 1e-12 else max(0.0, min(1.0, -r0 / (r1 - r0)))
                    a0 = float(sections[i0].get("abscissa_m", 0.0))
                    a1 = float(sections[i1].get("abscissa_m", 0.0))
                    jump_abscissa = a0 + fraction * (a1 - a0)
                    chosen_index = i0 if fraction < 0.5 else i1
                    break
            if chosen_index is None and candidates:
                best = min(candidates, key=lambda item: item[1])
                limit = float(momentum_tolerance)
                if best[1] <= limit:
                    chosen_index = best[0]
                    jump_abscissa = float(sections[chosen_index].get("abscissa_m", 0.0))
                elif allow_submerged and best[2] > 0.0 and best[1] <= max(0.25, limit * 2.5):
                    chosen_index = best[0]
                    jump_abscissa = float(sections[chosen_index].get("abscissa_m", 0.0))

        if chosen_index is None or conjugates[chosen_index] is None:
            solved = cls._solve_longitudinal_profile(
                sections, discharge, k_contraction=k_contraction, k_expansion=k_expansion
            )
            return solved, None

        pre = super_branch[chosen_index]
        post_conjugate = conjugates[chosen_index]
        actual_tail = sub_branch[chosen_index] if sub_branch[chosen_index] is not None else post_conjugate
        y1 = float(pre["depth"])
        y2 = float(post_conjugate["depth"])
        v1 = float(pre["velocity"])
        v2 = float(post_conjugate["velocity"])
        specific_energy_loss = jump_energy_loss(y1, v1, y2, v2)
        submergence_ratio = float(actual_tail.get("depth", y2)) / max(1e-9, y2)
        jump_type = cls._hydraulic_jump_classification(pre.get("froude", 0.0))
        submerged = bool(allow_submerged and submergence_ratio > 1.08)
        if submerged:
            jump_type = "{} sumergido".format(jump_type)
        length = max(0.0, float(jump_length_factor) * max(0.0, y2 - y1))
        bed_elevation = float(pre.get("bed_elevation", 0.0))
        event = {
            "mode": mode,
            "abscissa_m": float(jump_abscissa if jump_abscissa is not None else sections[chosen_index].get("abscissa_m", 0.0)),
            "section_id": str(sections[chosen_index].get("id", "ST")),
            "pre_depth_m": y1,
            "post_depth_m": y2,
            "pre_water_level_m": bed_elevation + y1,
            "post_water_level_m": bed_elevation + y2,
            "pre_velocity_ms": v1,
            "post_velocity_ms": v2,
            "pre_froude": float(pre.get("froude", 0.0)),
            "post_froude": float(post_conjugate.get("froude", 0.0)),
            "energy_loss_m": specific_energy_loss,
            "length_m": length,
            "submergence_ratio": submergence_ratio,
            "classification": jump_type,
            "momentum_pre_m3": cls._momentum_function(pre, discharge),
            "momentum_post_m3": cls._momentum_function(post_conjugate, discharge),
            "momentum_error_pct": 100.0 * abs(
                cls._momentum_function(post_conjugate, discharge) - cls._momentum_function(pre, discharge)
            ) / max(1e-9, abs(cls._momentum_function(pre, discharge))),
        }

        # Compose the physical profile: supercritical upstream of the jump,
        # subcritical downstream. A discontinuity between neighbouring STs is the
        # 1D representation of the rapidly-varied zone.
        for index, section in enumerate(sections):
            abscissa = float(section.get("abscissa_m", 0.0))
            if abscissa > event["abscissa_m"] + 1e-9 and super_branch[index] is not None:
                section["result"] = super_branch[index]
                section["jump_side"] = "aguas arriba del resalto"
            elif sub_branch[index] is not None:
                section["result"] = sub_branch[index]
                section["jump_side"] = "aguas abajo del resalto"
            elif super_branch[index] is not None:
                section["result"] = super_branch[index]
                section["jump_side"] = "rama supercrítica"
            else:
                section["result"] = section["normal_result"]
                section["jump_side"] = "respaldo local"
            section["boundary_condition"] = index in (0, len(sections) - 1)
            section["water_map"] = cls._water_map_points(
                section["center"], section["normal"], section["profile"], section["result"]
            )
        if chosen_index < len(sections):
            sections[chosen_index]["jump_marker"] = "resalto"
        if chosen_index + 1 < len(sections):
            sections[chosen_index + 1]["jump_marker"] = "resalto"
        return sections, event

    @classmethod
    def _standard_step_target(cls, known_result, target_profile, target_normal, discharge, manning_n, distance, direction, k_contraction=0.10, k_expansion=0.30, preferred_regime=None):
        """Solve one standard-step reach from a known section to its neighbour.

        ``direction`` is ``upstream`` when the target is upstream of the known
        section, otherwise ``downstream``. Absolute water-surface elevations are
        used, so the sampled bed geometry already supplies the longitudinal datum.
        """
        distance = max(1e-6, float(distance))
        known = known_result
        known_head = float(known["energy_head"])
        known_sf = float(known["friction_slope"])
        bed_index = cls._section_bed_index(target_profile)
        low = float(target_profile[bed_index][1]) + 1e-5
        high = cls._section_bank_limit(target_profile, bed_index) - 1e-4
        if high <= low + 1e-5:
            fallback = cls._with_energy_terms(target_profile, target_normal, discharge, manning_n)
            fallback["step_method"] = "Manning local (respaldo)"
            fallback["step_warning"] = "Sección sin rango suficiente para paso estándar."
            return fallback

        def residual(level):
            result = cls._result_at_level(target_profile, level, discharge, manning_n)
            if result is None:
                return None, None
            hf = 0.5 * (known_sf + result["friction_slope"]) * distance
            known_vh = float(known.get("velocity", 0.0)) ** 2 / (2.0 * 9.80665)
            target_vh = float(result.get("velocity", 0.0)) ** 2 / (2.0 * 9.80665)
            # Along the physical flow direction, increasing velocity head is a
            # contraction and decreasing velocity head is an expansion.
            delta_vh_flow = (known_vh - target_vh) if direction == "upstream" else (target_vh - known_vh)
            loss_coefficient = float(k_contraction) if delta_vh_flow >= 0.0 else float(k_expansion)
            hm = max(0.0, loss_coefficient) * abs(delta_vh_flow)
            result["minor_loss_head"] = hm
            result["minor_loss_coefficient"] = loss_coefficient
            if direction == "upstream":
                value = result["energy_head"] - known_head - hf - hm
            else:
                value = known_head - result["energy_head"] - hf - hm
            return value, result

        samples = []
        # Dense enough to detect both subcritical and supercritical branches.
        for index in range(281):
            level = low + (high - low) * index / 280.0
            value, result = residual(level)
            if value is not None and math.isfinite(value):
                samples.append((level, value, result))

        brackets = []
        for a, b in zip(samples[:-1], samples[1:]):
            if a[1] == 0.0:
                brackets.append((a[0], a[0]))
            elif a[1] * b[1] < 0.0:
                brackets.append((a[0], b[0]))
        if samples and samples[-1][1] == 0.0:
            brackets.append((samples[-1][0], samples[-1][0]))

        roots = []
        for a, b in brackets:
            if abs(b - a) <= 1e-12:
                _value, result = residual(a)
                if result is not None:
                    roots.append(result)
                continue
            fa, _ra = residual(a)
            fb, _rb = residual(b)
            if fa is None or fb is None:
                continue
            for _ in range(70):
                mid = 0.5 * (a + b)
                fm, _rm = residual(mid)
                if fm is None:
                    break
                if fa * fm <= 0.0:
                    b, fb = mid, fm
                else:
                    a, fa = mid, fm
            _value, result = residual(0.5 * (a + b))
            if result is not None:
                roots.append(result)

        if not roots:
            fallback = cls._with_energy_terms(target_profile, target_normal, discharge, manning_n)
            fallback["step_method"] = "Manning local (respaldo)"
            fallback["step_warning"] = "No se encontró una solución de paso estándar contenida entre ambas márgenes."
            return fallback

        normal_wse = float(target_normal["water_level"])
        preferred_regime = preferred_regime or known.get("regime", target_normal.get("regime"))
        same_regime = [r for r in roots if r.get("regime") == preferred_regime]
        candidates = same_regime or roots
        result = min(candidates, key=lambda r: abs(float(r["water_level"]) - normal_wse))
        result["step_method"] = "Paso estándar"
        return result

    @staticmethod
    def _local_geometric_tangent(line_geom, chainage):
        length = float(line_geom.length())
        delta = min(8.0, max(0.5, length * 0.01))
        s1 = max(0.0, float(chainage) - delta)
        s2 = min(length, float(chainage) + delta)
        p1 = QgsPointXY(line_geom.interpolate(s1).asPoint())
        p2 = QgsPointXY(line_geom.interpolate(s2).asPoint())
        dx, dy = p2.x() - p1.x(), p2.y() - p1.y()
        norm = math.hypot(dx, dy)
        if norm <= 1e-9:
            raise HydraulicComputationError("No se pudo determinar la tangente local de la red en una ST.")
        return (dx / norm, dy / norm)

    @staticmethod
    def _downstream_chainage_sign(flow_tangent, geometric_tangent):
        """Return the chainage sign that maps the UI's hydraulic directions correctly.

        ``signed_m`` is defined throughout the multiple-ST UI as negative upstream
        and positive downstream.  The drainage vector delivered by the internal
        Whitebox/CAUMAX chain is traversed in the opposite stationing sense to the
        local flow vector used by this dialog.  Earlier releases applied the raw
        dot-product sign and therefore the selector labels were reversed in QGIS:
        choosing *Aguas arriba* generated the physical downstream stations and
        vice versa.

        Keep the logical convention (negative = ST_Up, positive = ST_Dw) and only
        correct the conversion from signed hydraulic distance to line chainage.
        This preserves ST names, abscissae, longitudinal ordering and solver logic.
        """
        dot = (
            float(flow_tangent[0]) * float(geometric_tangent[0])
            + float(flow_tangent[1]) * float(geometric_tangent[1])
        )
        return 1.0 if dot >= 0.0 else -1.0

    @staticmethod
    def _signed_station_distances(direction_text, count, spacing):
        count = int(count)
        spacing = float(spacing)
        upstream = [-spacing * i for i in range(count, 0, -1)]
        downstream = [spacing * i for i in range(1, count + 1)]
        if direction_text == "Aguas arriba":
            return upstream + [0.0]
        if direction_text == "Aguas abajo":
            return [0.0] + downstream
        return upstream + [0.0] + downstream

    @classmethod
    def _validate_station_extent(cls, line_geom, chainage, downstream_sign, direction_text, count, spacing):
        length = float(line_geom.length())
        if downstream_sign > 0:
            available_up = float(chainage)
            available_down = length - float(chainage)
        else:
            available_up = length - float(chainage)
            available_down = float(chainage)
        required = float(count) * float(spacing)
        problems = []
        if direction_text in ("Aguas arriba", "Aguas arriba y aguas abajo") and required > available_up + 1e-6:
            problems.append("aguas arriba: disponibles {:.1f} m (máximo {} ST con esta equidistancia)".format(available_up, int(available_up // float(spacing))))
        if direction_text in ("Aguas abajo", "Aguas arriba y aguas abajo") and required > available_down + 1e-6:
            problems.append("aguas abajo: disponibles {:.1f} m (máximo {} ST con esta equidistancia)".format(available_down, int(available_down // float(spacing))))
        if problems:
            raise HydraulicComputationError(
                "El tramo lineal de drenaje que contiene el punto de estudio no tiene longitud suficiente para las ST solicitadas; "
                + "; ".join(problems)
                + ". Reduzca número/equidistancia o utilice una geometría de cauce continua más larga."
            )

    @classmethod
    def _water_map_points(cls, center, normal, profile, result):
        center_abscissa = 0.5 * (float(profile[0][0]) + float(profile[-1][0]))
        left = cls._map_point(center, normal, float(result["wet"][0][0]) - center_abscissa)
        right = cls._map_point(center, normal, float(result["wet"][-1][0]) - center_abscissa)
        return [left, right]

    @classmethod
    def _build_multiple_sections(
        cls,
        dem,
        network_crs,
        line_geom,
        base_chainage,
        base_geometric_tangent,
        base_flow_tangent,
        width,
        sample_spacing,
        slope_reach,
        manual_slope,
        discharge,
        manning_n,
        direction_text,
        count,
        station_spacing,
        manning_by_id=None,
        directed_d8=False,
    ):
        downstream_sign = cls._downstream_chainage_sign(base_flow_tangent, base_geometric_tangent)
        cls._validate_station_extent(line_geom, base_chainage, downstream_sign, direction_text, count, station_spacing)
        signed_distances = cls._signed_station_distances(direction_text, count, station_spacing)
        sections = []
        min_signed = min(signed_distances)
        max_signed = max(signed_distances)
        for signed_distance in signed_distances:
            station_chainage = float(base_chainage) + downstream_sign * float(signed_distance)
            center = QgsPointXY(line_geom.interpolate(station_chainage).asPoint())
            geometric_tangent = cls._local_geometric_tangent(line_geom, station_chainage)
            flow_tangent, normal, flow_note = cls._flow_aligned_orientation(
                dem, network_crs, line_geom, station_chainage, geometric_tangent, directed_d8=directed_d8
            )
            profile, map_points = cls._profile(dem, network_crs, center, normal, width, sample_spacing)
            if manual_slope is not None:
                slope = float(manual_slope)
                slope_note = "Pendiente indicada por el usuario."
            else:
                slope, z1, z2, used_reach = cls._automatic_slope(
                    dem, network_crs, line_geom, station_chainage, slope_reach
                )
                slope_note = "Pendiente local automática: Δz={:.3f} m en {:.1f} m.".format(abs(z1 - z2), used_reach)
            if abs(signed_distance) <= 1e-9:
                section_id = "ST0"
            elif signed_distance < 0:
                section_id = "ST_Up{:02d}".format(int(round(abs(signed_distance) / station_spacing)))
            else:
                section_id = "ST_Dw{:02d}".format(int(round(abs(signed_distance) / station_spacing)))
            section_n = float((manning_by_id or {}).get(section_id, manning_n))
            normal_result = cls._solve_manning(profile, discharge, section_n, slope)
            normal_result = cls._with_energy_terms(profile, normal_result, discharge, section_n)
            normal_result["step_method"] = "Manning local"
            sections.append({
                "id": section_id,
                "signed_m": float(signed_distance),
                "longitudinal_m": float(signed_distance - min_signed),
                "abscissa_m": float(max_signed - signed_distance),
                "chainage": station_chainage,
                "center": center,
                "flow_tangent": flow_tangent,
                "normal": normal,
                "profile": profile,
                "map_points": map_points,
                "slope": slope,
                "manning_n": section_n,
                "slope_note": slope_note,
                "flow_note": flow_note,
                "normal_result": normal_result,
                "result": normal_result,
            })
        sections.sort(key=lambda s: s["signed_m"])
        return sections

    @classmethod
    def _solve_longitudinal_profile(cls, sections, discharge, manning_n=None, boundary_index=None, k_contraction=0.10, k_expansion=0.30):
        """Solve a 1D steady gradually-varied profile by standard step.

        Friction in every section uses that section's own Manning n. The boundary
        section is selected explicitly when supplied; otherwise the hydraulic
        regime chooses a physically coherent default: downstream for subcritical
        flow and upstream for supercritical flow.
        """
        if len(sections) < 2:
            return sections
        if boundary_index is None:
            zero_index = next((i for i, section in enumerate(sections) if section["id"] == "ST0"), 0)
            reference = sections[zero_index]["normal_result"]
            if float(reference.get("froude", 0.0)) > 1.05:
                boundary_index = 0
                boundary_reason = "Condición de contorno aguas arriba (régimen supercrítico)"
            else:
                boundary_index = len(sections) - 1
                boundary_reason = "Condición de contorno aguas abajo (régimen subcrítico)"
        else:
            boundary_index = max(0, min(int(boundary_index), len(sections) - 1))
            boundary_reason = "Condición de contorno indicada"

        boundary_section = sections[boundary_index]
        boundary_n = float(boundary_section.get("manning_n", manning_n or 0.035))
        original_boundary = boundary_section["normal_result"]
        boundary = cls._with_energy_terms(
            boundary_section["profile"], original_boundary, discharge, boundary_n
        )
        boundary["step_method"] = original_boundary.get("step_method", boundary_reason)
        if boundary["step_method"] == "Manning local":
            boundary["step_method"] = boundary_reason + " · Manning local"
        boundary_section["result"] = boundary

        for index in range(boundary_index - 1, -1, -1):
            known = sections[index + 1]["result"]
            distance = sections[index + 1]["longitudinal_m"] - sections[index]["longitudinal_m"]
            target_n = float(sections[index].get("manning_n", manning_n or 0.035))
            sections[index]["result"] = cls._standard_step_target(
                known, sections[index]["profile"], sections[index]["normal_result"],
                discharge, target_n, distance, "upstream", k_contraction, k_expansion
            )
        for index in range(boundary_index + 1, len(sections)):
            known = sections[index - 1]["result"]
            distance = sections[index]["longitudinal_m"] - sections[index - 1]["longitudinal_m"]
            target_n = float(sections[index].get("manning_n", manning_n or 0.035))
            sections[index]["result"] = cls._standard_step_target(
                known, sections[index]["profile"], sections[index]["normal_result"],
                discharge, target_n, distance, "downstream", k_contraction, k_expansion
            )

        for section in sections:
            section["boundary_condition"] = (section is boundary_section)
            section["water_map"] = cls._water_map_points(
                section["center"], section["normal"], section["profile"], section["result"]
            )
        return sections

    @staticmethod
    def _finalize_shapefile_crs(path, crs):
        """Persist and verify the CRS sidecars of a generated shapefile."""
        if crs is None or not crs.isValid():
            raise HydraulicComputationError(
                "No se puede guardar {} porque el CRS de referencia no es válido.".format(path)
            )
        wkt = crs.toWkt()
        if not wkt:
            raise HydraulicComputationError(
                "No se pudo obtener ni reconstruir la definición del CRS para {}.".format(path)
            )
        stem = os.path.splitext(path)[0]
        try:
            for extension in (".prj", ".qpj"):
                with open(stem + extension, "w", encoding="utf-8", newline="") as handle:
                    handle.write(wkt)
            with open(stem + ".cpg", "w", encoding="ascii", newline="") as handle:
                handle.write("UTF-8")
        except OSError as exc:
            raise HydraulicComputationError(
                "No se pudieron guardar los archivos de CRS de {}: {}".format(path, exc)
            ) from exc

        saved = QgsVectorLayer(path, "Comprobación CRS hidráulica", "ogr")
        if not saved.isValid():
            raise HydraulicComputationError(
                "QGIS no puede abrir la salida vectorial recién creada: {}".format(path)
            )
        if not saved.crs().isValid():
            raise HydraulicComputationError(
                "La salida vectorial sigue sin un CRS válido después de escribir "
                "sus archivos .prj/.qpj: {}".format(path)
            )
        saved = None

    @classmethod
    def _write_vector(cls, geometry_type, crs, feature_geometry, fields_values, path):
        layer = QgsVectorLayer("{}?crs={}".format(geometry_type, crs.authid()), os.path.splitext(os.path.basename(path))[0], "memory")
        layer.setCrs(crs)
        if not layer.isValid() or not layer.crs().isValid():
            raise HydraulicComputationError(
                "No se pudo crear la capa temporal con un CRS válido para {}.".format(path)
            )
        provider = layer.dataProvider()
        fields = []
        for name, value in fields_values.items():
            qtype = QVariant.Double if isinstance(value, float) else (QVariant.Int if isinstance(value, int) else QVariant.String)
            fields.append(QgsField(name[:10], qtype, "", 254) if qtype == QVariant.String else QgsField(name[:10], qtype))
        provider.addAttributes(fields)
        layer.updateFields()
        feature = QgsFeature(layer.fields())
        feature.setGeometry(feature_geometry)
        for name, value in fields_values.items():
            feature[name[:10]] = value
        provider.addFeature(feature)
        options = QgsVectorFileWriter.SaveVectorOptions()
        options.driverName = "ESRI Shapefile"
        options.fileEncoding = "UTF-8"
        result = QgsVectorFileWriter.writeAsVectorFormatV3(
            layer, path, QgsProject.instance().transformContext(), options
        )
        if result[0] != QgsVectorFileWriter.NoError:
            raise HydraulicComputationError("No se pudo guardar {}: {}".format(path, result[1]))
        layer = None
        cls._finalize_shapefile_crs(path, crs)
        return path

    @classmethod
    def _write_features(cls, geometry_type, crs, records, path):
        """Write many features sharing a compact attribute schema to a shapefile."""
        if not records:
            raise HydraulicComputationError("No hay entidades para guardar en {}.".format(path))
        layer = QgsVectorLayer(
            "{}?crs={}".format(geometry_type, crs.authid()),
            os.path.splitext(os.path.basename(path))[0],
            "memory",
        )
        layer.setCrs(crs)
        if not layer.isValid() or not layer.crs().isValid():
            raise HydraulicComputationError(
                "No se pudo crear la capa temporal con un CRS válido para {}.".format(path)
            )
        provider = layer.dataProvider()
        field_order = list(records[0][1].keys())
        fields = []
        for name in field_order:
            value = records[0][1][name]
            qtype = QVariant.Double if isinstance(value, float) else (QVariant.Int if isinstance(value, int) else QVariant.String)
            fields.append(QgsField(name[:10], qtype, "", 254) if qtype == QVariant.String else QgsField(name[:10], qtype))
        provider.addAttributes(fields)
        layer.updateFields()
        features = []
        for geometry, values in records:
            feature = QgsFeature(layer.fields())
            feature.setGeometry(geometry)
            for name in field_order:
                feature[name[:10]] = values.get(name)
            features.append(feature)
        provider.addFeatures(features)
        options = QgsVectorFileWriter.SaveVectorOptions()
        options.driverName = "ESRI Shapefile"
        options.fileEncoding = "UTF-8"
        result = QgsVectorFileWriter.writeAsVectorFormatV3(
            layer, path, QgsProject.instance().transformContext(), options
        )
        if result[0] != QgsVectorFileWriter.NoError:
            raise HydraulicComputationError("No se pudo guardar {}: {}".format(path, result[1]))
        layer = None
        cls._finalize_shapefile_crs(path, crs)
        return path

    @classmethod
    def _save_multi_outputs(cls, output_dir, crs, sections, metadata):
        os.makedirs(output_dir, exist_ok=True)
        section_path = os.path.join(output_dir, "Secciones_transversales_multiples.shp")
        water_path = os.path.join(output_dir, "Espejos_agua_secciones.shp")
        point_path = os.path.join(output_dir, "Resultados_ST.shp")
        axis_path = os.path.join(output_dir, "Eje_hidraulico_tramo.shp")
        surface_path = os.path.join(output_dir, "Superficie_agua_tramo.shp")
        velocity_surface_path = os.path.join(output_dir, "Espejos_agua_ST_velocidad.shp")

        def attrs(section):
            result = section["result"]
            return {
                "ST": section["id"],
                "dist_m": float(section["longitudinal_m"]),
                "absc_m": float(section.get("abscissa_m", section["longitudinal_m"])),
                "Q_m3s": float(metadata["discharge"]),
                "n_Manning": float(section.get("manning_n", metadata["manning"])),
                "S_local": float(section["slope"]),
                "WSE_m": float(result["water_level"]),
                "calado_m": float(result["depth"]),
                "ancho_m": float(result["top_width"]),
                "area_m2": float(result["area"]),
                "vel_ms": float(result["velocity"]),
                "Froude": float(result["froude"]),
                "tau_Nm2": float(result.get("shear_stress", 0.0)),
                "omega_Wm2": float(result.get("stream_power", 0.0)),
                "metodo": str(result.get("step_method", "")),
            }

        section_records = []
        water_records = []
        point_records = []
        for section in sections:
            points = section["map_points"]
            section_geom = QgsGeometry.fromPolylineXY([QgsPointXY(points[0]), QgsPointXY(points[-1])])
            water_geom = QgsGeometry.fromPolylineXY([QgsPointXY(section["water_map"][0]), QgsPointXY(section["water_map"][1])])
            values = attrs(section)
            section_records.append((section_geom, values))
            water_records.append((water_geom, values))
            point_records.append((QgsGeometry.fromPointXY(section["center"]), values))
        cls._write_features("LineString", crs, section_records, section_path)
        cls._write_features("LineString", crs, water_records, water_path)
        cls._write_features("Point", crs, point_records, point_path)

        axis_values = {
            "n_ST": int(len(sections)),
            "Q_m3s": float(metadata["discharge"]),
            "n_Manning": float(metadata["manning"]),
            "long_m": float(sections[-1]["longitudinal_m"] - sections[0]["longitudinal_m"]),
        }
        cls._write_vector(
            "LineString",
            crs,
            QgsGeometry.fromPolylineXY([QgsPointXY(s["center"]) for s in sections]),
            axis_values,
            axis_path,
        )

        surface_records = []
        for a, b in zip(sections[:-1], sections[1:]):
            polygon = [
                QgsPointXY(a["water_map"][0]),
                QgsPointXY(a["water_map"][1]),
                QgsPointXY(b["water_map"][1]),
                QgsPointXY(b["water_map"][0]),
                QgsPointXY(a["water_map"][0]),
            ]
            values = {
                "ST_ini": a["id"],
                "ST_fin": b["id"],
                "WSE_ini": float(a["result"]["water_level"]),
                "WSE_fin": float(b["result"]["water_level"]),
            }
            surface_records.append((QgsGeometry.fromPolygonXY([polygon]), values))
        if surface_records:
            cls._write_features("Polygon", crs, surface_records, surface_path)

        # Persistent plan-view velocity map. Common fractional bands are joined
        # between consecutive water mirrors so the layer remains legible in QGIS.
        velocity_records = []
        ordered_sections = sorted(sections, key=lambda s: float(s.get("signed_m", 0.0)))
        band_count = 24
        def _point_on_water(section, fraction):
            banks = list(section.get("water_map") or [])
            if len(banks) < 2:
                return None
            f = max(0.0, min(1.0, float(fraction)))
            return QgsPointXY(
                float(banks[0].x()) + f * (float(banks[1].x()) - float(banks[0].x())),
                float(banks[0].y()) + f * (float(banks[1].y()) - float(banks[0].y())),
            )
        def _cell_at_fraction(section, fraction):
            cells = list(((section.get("result") or {}).get("velocity_distribution") or []))
            if not cells:
                return None
            left = float(cells[0].get("x0", 0.0)); right = float(cells[-1].get("x1", left))
            target = left + max(0.0, min(1.0, float(fraction))) * max(1e-12, right-left)
            for cell in cells:
                if float(cell.get("x0", target))-1e-9 <= target <= float(cell.get("x1", target))+1e-9:
                    return cell
            return cells[-1]
        for first, second in zip(ordered_sections[:-1], ordered_sections[1:]):
            if not ((first.get("result") or {}).get("velocity_distribution") and (second.get("result") or {}).get("velocity_distribution")):
                continue
            for band in range(band_count):
                f0 = band / float(band_count); f1 = (band + 1) / float(band_count); fm = 0.5 * (f0 + f1)
                p00, p01 = _point_on_water(first, f0), _point_on_water(first, f1)
                p10, p11 = _point_on_water(second, f0), _point_on_water(second, f1)
                c0, c1 = _cell_at_fraction(first, fm), _cell_at_fraction(second, fm)
                if None in (p00, p01, p10, p11) or c0 is None or c1 is None:
                    continue
                velocity = 0.5 * (float(c0.get("velocity", 0.0)) + float(c1.get("velocity", 0.0)))
                flow_pct = 0.5 * (float(c0.get("flow_pct", 0.0)) + float(c1.get("flow_pct", 0.0)))
                polygon = [p00, p01, p11, p10, p00]
                velocity_records.append((QgsGeometry.fromPolygonXY([polygon]), {
                    "ST_ini": first.get("id", ""), "ST_fin": second.get("id", ""),
                    "frac_ini": f0, "frac_fin": f1, "V_ms": velocity, "Q_pct": flow_pct,
                }))
        if velocity_records:
            cls._write_features("Polygon", crs, velocity_records, velocity_surface_path)

        long_csv = os.path.join(output_dir, "Perfil_longitudinal_ST.csv")
        with open(long_csv, "w", newline="", encoding="utf-8-sig") as handle:
            writer = csv.writer(handle, delimiter=";")
            writer.writerow((
                "ST", "distancia_longitudinal_m", "abscisado_desde_aguas_abajo_m", "cota_fondo_m", "cota_agua_m", "calado_m",
                "pendiente_local_m_m", "Manning_n", "Q_m3s", "area_m2", "ancho_m", "velocidad_m_s",
                "Froude", "linea_energia_m", "tension_cortante_N_m2", "potencia_unitaria_W_m2", "metodo",
            ))
            for section in sections:
                result = section["result"]
                writer.writerow((
                    section["id"],
                    "{:.3f}".format(section["longitudinal_m"]),
                    "{:.3f}".format(float(section.get("abscissa_m", section["longitudinal_m"]))),
                    "{:.3f}".format(result["bed_elevation"]),
                    "{:.3f}".format(result["water_level"]),
                    "{:.3f}".format(result["depth"]),
                    "{:.6f}".format(section["slope"]),
                    "{:.4f}".format(float(section.get("manning_n", metadata["manning"]))),
                    "{:.3f}".format(metadata["discharge"]),
                    "{:.3f}".format(result["area"]),
                    "{:.3f}".format(result["top_width"]),
                    "{:.3f}".format(result["velocity"]),
                    "{:.3f}".format(result["froude"]),
                    "{:.3f}".format(result.get("energy_head", result["water_level"])),
                    "{:.3f}".format(result.get("shear_stress", 0.0)),
                    "{:.3f}".format(result.get("stream_power", 0.0)),
                    result.get("step_method", ""),
                ))

        transverse_csv = os.path.join(output_dir, "Perfiles_transversales_ST.csv")
        with open(transverse_csv, "w", newline="", encoding="utf-8-sig") as handle:
            writer = csv.writer(handle, delimiter=";")
            writer.writerow(("ST", "distancia_longitudinal_m", "abscisado_desde_aguas_abajo_m", "abscisa_ST_m", "cota_terreno_m", "cota_agua_m", "profundidad_m"))
            for section in sections:
                wse = float(section["result"]["water_level"])
                for x, z in section["profile"]:
                    writer.writerow((
                        section["id"],
                        "{:.3f}".format(section["longitudinal_m"]),
                        "{:.3f}".format(float(section.get("abscissa_m", section["longitudinal_m"]))),
                        "{:.3f}".format(x),
                        "{:.3f}".format(z),
                        "{:.3f}".format(wse),
                        "{:.3f}".format(max(0.0, wse - z)),
                    ))
        paths = {
            "sections": section_path,
            "water_lines": water_path,
            "points": point_path,
            "axis": axis_path,
            "longitudinal_csv": long_csv,
            "transverse_csv": transverse_csv,
        }
        if surface_records:
            paths["water_surface"] = surface_path
        if velocity_records:
            paths["velocity_surface"] = velocity_surface_path
        return paths

    @staticmethod
    def _style_and_load_multiple(iface, paths):
        project = QgsProject.instance()
        canvas = iface.mapCanvas()
        specs = []
        if paths.get("velocity_surface"):
            specs.append((paths["velocity_surface"], "Espejos de agua por ST — Velocidad", "velocity"))
        if paths.get("water_surface"):
            specs.append((paths["water_surface"], "Superficie de agua entre ST", "surface"))
        specs.extend((
            (paths["axis"], "Eje hidráulico del tramo", "axis"),
            (paths["points"], "Resultados hidráulicos por ST", "point"),
            (paths["sections"], "Secciones transversales múltiples", "section"),
            (paths["water_lines"], "Espejos de agua por ST", "water"),
        ))

        # Open and style every new provider before touching the currently visible
        # result group. If any file is not readable, the previous valid result stays.
        loaded = []
        for path, name, kind in specs:
            layer = QgsVectorLayer(path, name, "ogr")
            if not layer.isValid():
                raise HydraulicComputationError(
                    "QGIS no pudo abrir la capa hidráulica recién calculada: {}".format(path)
                )
            if kind == "velocity":
                idx = layer.fields().indexFromName("V_ms")
                values = [float(feature["V_ms"]) for feature in layer.getFeatures()] if idx >= 0 else []
                vmin = min(values) if values else 0.0
                vmax = max(values) if values else 1.0
                if vmax <= vmin + 1e-12:
                    vmax = vmin + 1.0
                ranges = []
                for class_index in range(7):
                    lower = vmin + (vmax-vmin) * class_index / 7.0
                    upper = vmin + (vmax-vmin) * (class_index+1) / 7.0
                    mid = 0.5 * (lower + upper)
                    color = Perspective3DWidget._velocity_color(mid, vmin, vmax, 205)
                    symbol = QgsFillSymbol.createSimple({
                        "color": "{},{},{},{}".format(color.red(), color.green(), color.blue(), color.alpha()),
                        "outline_color": "255,255,255,45", "outline_width": "0.08",
                    })
                    ranges.append(QgsRendererRange(lower, upper, symbol, "{:.2f}–{:.2f} m/s".format(lower, upper)))
                layer.setRenderer(QgsGraduatedSymbolRenderer("V_ms", ranges))
                symbol = None
            elif kind == "surface":
                symbol = QgsFillSymbol.createSimple({
                    "color": "25,156,214,70",
                    "outline_color": "0,139,196,150",
                    "outline_width": "0.35",
                })
            elif kind == "water":
                symbol = QgsLineSymbol.createSimple({"color": "0,174,239", "width": "2.0"})
            elif kind == "section":
                symbol = QgsLineSymbol.createSimple({"color": "204,45,145", "width": "1.0", "line_style": "dash"})
            elif kind == "axis":
                symbol = QgsLineSymbol.createSimple({"color": "42,74,86", "width": "1.3", "line_style": "dot"})
            else:
                symbol = QgsMarkerSymbol.createSimple({
                    "name": "circle", "color": "255,190,0", "outline_color": "92,49,0",
                    "outline_width": "0.6", "size": "4.2"
                })
            if kind != "velocity":
                layer.setRenderer(QgsSingleSymbolRenderer(symbol))
            loaded.append((layer, kind))

        group = _replace_results(project)
        group.setExpanded(True)
        for layer, _kind in loaded:
            layer.setCustomProperty(OWNER, "result")
            register_layer(project, layer, False)
        # Insert in a readable top-to-bottom order: water lines, ST, points, axis, surface.
        order_rank = {"velocity": -1, "water": 0, "section": 1, "point": 2, "axis": 3, "surface": 4}
        for layer, kind in sorted(loaded, key=lambda item: order_rank[item[1]], reverse=True):
            node = group.insertLayer(0, layer)
            node.setExpanded(False)
            node.setItemVisibilityChecked(kind != "velocity")
            layer.triggerRepaint()
        if loaded:
            canvas.refresh()

    @staticmethod
    def _svg_longitudinal(sections):
        width, height = 960, 390
        left, top, right, bottom = 72, 30, 26, 52
        display_sections = sorted(
            sections,
            key=lambda section: float(section.get("abscissa_m", section.get("longitudinal_m", 0.0))),
        )
        xs = [float(s.get("abscissa_m", s["longitudinal_m"])) for s in display_sections]
        bed = [float(s["result"]["bed_elevation"]) for s in display_sections]
        water = [float(s["result"]["water_level"]) for s in display_sections]
        x_min, x_max = 0.0, max(xs)
        z_min = min(bed + water) - 0.5
        z_max = max(bed + water) + 0.5
        pw, ph = width - left - right, height - top - bottom
        px = lambda x: left + (x - x_min) / max(1e-9, x_max - x_min) * pw
        py = lambda z: top + (z_max - z) / max(1e-9, z_max - z_min) * ph
        bed_points = " ".join("{:.1f},{:.1f}".format(px(x), py(z)) for x, z in zip(xs, bed))
        water_points = " ".join("{:.1f},{:.1f}".format(px(x), py(z)) for x, z in zip(xs, water))
        grid = []
        labels = []
        station_labels = []
        for i in range(6):
            y = top + i * ph / 5.0
            z = z_max - i * (z_max - z_min) / 5.0
            grid.append('<line x1="{}" y1="{:.1f}" x2="{}" y2="{:.1f}" class="grid"/>'.format(left, y, left + pw, y))
            labels.append('<text x="{}" y="{:.1f}" text-anchor="end" class="tick">{}</text>'.format(left - 10, y + 4, "{:.2f}".format(z).replace(".", ",")))
        for i in range(6):
            x = left + i * pw / 5.0
            d = x_min + i * (x_max - x_min) / 5.0
            grid.append('<line x1="{:.1f}" y1="{}" x2="{:.1f}" y2="{}" class="grid"/>'.format(x, top, x, top + ph))
            labels.append('<text x="{:.1f}" y="{}" text-anchor="middle" class="tick">{}</text>'.format(x, top + ph + 22, "{:.1f}".format(d).replace(".", ",")))
        for index, section in enumerate(display_sections):
            x = px(float(section.get("abscissa_m", section["longitudinal_m"])))
            y = py(float(section["result"]["water_level"]))
            station_labels.append(
                '<circle cx="{:.1f}" cy="{:.1f}" r="3.5" class="station"/><text x="{:.1f}" y="{:.1f}" class="stlabel">{}</text>'.format(
                    x, y, x + 5, y - 8 if index % 2 == 0 else y + 18, html.escape(str(section.get("id", "ST")))
                )
            )
        return """<svg viewBox="0 0 {w} {h}" role="img" aria-label="Perfil hidráulico longitudinal">
<style>.grid{{stroke:#d9e3e8;stroke-width:1;stroke-dasharray:4 4}}.tick{{font:13px Arial;fill:#445b66}}.axis{{font:14px Arial;fill:#263f4a;font-weight:bold}}.station{{fill:#d9f3ff;stroke:#0078a8;stroke-width:1.2}}.stlabel{{font:12px Arial;fill:#045f83;font-weight:bold}}</style>
<rect width="100%" height="100%" rx="10" fill="#fbfdff" stroke="#aebfc8"/>{grid}{labels}
<polyline points="{bed}" fill="none" stroke="#59432f" stroke-width="3"/>
<polyline points="{water}" fill="none" stroke="#008fc5" stroke-width="3"/>{stations}
<text x="{cx:.1f}" y="{h2}" text-anchor="middle" class="axis">Abscisado (m)</text>
<text x="18" y="{cy:.1f}" text-anchor="middle" class="axis" transform="rotate(-90 18 {cy:.1f})">Cota (m)</text></svg>""".format(
            w=width, h=height, grid="".join(grid), labels="".join(labels), bed=bed_points, water=water_points,
            stations="".join(station_labels), cx=left + pw / 2, h2=height - 12, cy=top + ph / 2,
        )

    @classmethod
    def _write_multi_report(cls, output_dir, sections, metadata, paths):
        """Write a self-contained interactive HTML report for the multiple-ST run."""
        report = os.path.join(output_dir, "13. Hidraulica - Informe interactivo.html")
        ordered = sorted(
            list(sections or []),
            key=lambda section: float(section.get("abscissa_m", section.get("longitudinal_m", 0.0))),
        )
        fallback_count = sum(
            1 for section in ordered
            if "respaldo" in str((section.get("result") or {}).get("step_method", ""))
        )
        centers = [section.get("center") for section in ordered if section.get("center") is not None]
        origin_x = sum(float(point.x()) for point in centers) / max(1, len(centers))
        origin_y = sum(float(point.y()) for point in centers) / max(1, len(centers))

        report_sections = []
        for section in ordered:
            result = section.get("result") or {}
            center = section.get("center")
            normal = section.get("normal") or (0.0, 1.0)
            profile = [[float(x), float(z)] for x, z in (section.get("profile") or [])]
            wet = [[float(x), float(z)] for x, z in (result.get("wet") or [])]
            report_sections.append({
                "id": str(section.get("id", "ST")),
                "abscissa": float(section.get("abscissa_m", section.get("longitudinal_m", 0.0))),
                "signed": float(section.get("signed_m", 0.0)),
                "center": [
                    float(center.x()) - origin_x if center is not None else 0.0,
                    float(center.y()) - origin_y if center is not None else 0.0,
                ],
                "normal": [float(normal[0]), float(normal[1])],
                "profile": profile,
                "wet": wet,
                "manning": float(section.get("manning_n", metadata.get("manning", 0.035))),
                "slope": float(section.get("slope", 0.0)),
                "bed": float(result.get("bed_elevation", 0.0)),
                "water": float(result.get("water_level", 0.0)),
                "depth": float(result.get("depth", 0.0)),
                "velocity": float(result.get("velocity", 0.0)),
                "froude": float(result.get("froude", 0.0)),
                "shear": float(result.get("shear_stress", 0.0)),
                "regime": str(result.get("regime", "")),
                "method": str(result.get("step_method", "")),
                "condition": str(section.get("jump_side", "")),
                "boundary": bool(section.get("boundary_condition", False)),
                "jumpMarker": bool(section.get("jump_marker")),
            })

        jump_event = metadata.get("jump_event") or None
        boundary = next((section for section in ordered if section.get("boundary_condition")), None)
        boundary_text = (
            "{} · {}".format(boundary.get("id", "ST"), (boundary.get("result") or {}).get("step_method", ""))
            if boundary else "Automática"
        )

        velocities = [float((section.get("result") or {}).get("velocity", 0.0)) for section in ordered]
        depths = [float((section.get("result") or {}).get("depth", 0.0)) for section in ordered]
        froudes = [float((section.get("result") or {}).get("froude", 0.0)) for section in ordered]
        stresses = [float((section.get("result") or {}).get("shear_stress", 0.0)) for section in ordered]
        interpretation = []
        if ordered:
            max_velocity_index = max(range(len(ordered)), key=lambda i: velocities[i])
            max_depth_index = max(range(len(ordered)), key=lambda i: depths[i])
            max_stress_index = max(range(len(ordered)), key=lambda i: stresses[i])
            super_count = sum(1 for value in froudes if value > 1.05)
            sub_count = sum(1 for value in froudes if value < 0.95)
            critical_count = len(froudes) - super_count - sub_count
            interpretation.append(
                "Régimen por ST: {} subcríticas, {} próximas a crítico y {} supercríticas.".format(
                    sub_count, critical_count, super_count
                )
            )
            interpretation.append(
                "Mayor velocidad media en {}: {:.3f} m/s; mayor calado en {}: {:.3f} m.".format(
                    ordered[max_velocity_index].get("id", "ST"), velocities[max_velocity_index],
                    ordered[max_depth_index].get("id", "ST"), depths[max_depth_index],
                )
            )
            interpretation.append(
                "La mayor tensión tractiva relativa del tramo aparece en {} ({:.2f} N/m²); conviene revisar allí la estabilidad de lecho/márgenes antes de convertir este indicador en una clasificación de riesgo.".format(
                    ordered[max_stress_index].get("id", "ST"), stresses[max_stress_index]
                )
            )
        if jump_event:
            interpretation.append(
                "Se detecta un resalto hidráulico {} en la abscisa {:.2f} m: y₁={:.3f} m, y₂={:.3f} m, Fr₁={:.2f}, pérdida de energía={:.3f} m y longitud estimada≈{:.2f} m. Es una zona prioritaria para revisar erosión, revestimientos, estructuras y sensibilidad a la condición aguas abajo.".format(
                    jump_event.get("classification", ""), float(jump_event.get("abscissa_m", 0.0)),
                    float(jump_event.get("pre_depth_m", 0.0)), float(jump_event.get("post_depth_m", 0.0)),
                    float(jump_event.get("pre_froude", 0.0)), float(jump_event.get("energy_loss_m", 0.0)),
                    float(jump_event.get("length_m", 0.0)),
                )
            )
        elif metadata.get("mixed_regime"):
            interpretation.append(
                "El régimen mixto está activo, pero no se ha encontrado un resalto hidráulico que satisfaga los criterios configurados y el cierre de cantidad de movimiento."
            )
        else:
            interpretation.append("El cálculo se ha ejecutado con el régimen mixto desactivado, mediante el esquema RGV/paso estándar vigente.")
        if fallback_count:
            interpretation.append(
                "{} ST han necesitado Manning local como respaldo al paso estándar. Conviene revisar geometría, equidistancia, contornos y posibles transiciones bruscas antes de interpretar esas secciones como una solución RGV robusta.".format(fallback_count)
            )
        else:
            interpretation.append("No se han utilizado respaldos Manning locales en las ST del perfil calculado.")

        payload = {
            "sections": report_sections,
            "jump": jump_event,
            "metadata": metadata,
            "boundary": boundary_text,
            "interpretation": interpretation,
            "fallbackCount": fallback_count,
        }
        payload_json = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")

        file_rows = "".join(
            '<tr><td>{}</td><td><a href="{}">{}</a></td></tr>'.format(
                html.escape(str(key)),
                QUrl.fromLocalFile(os.fspath(value) if isinstance(value, os.PathLike) else str(value)).toString(),
                html.escape(os.fspath(value) if isinstance(value, os.PathLike) else str(value)),
            )
            for key, value in paths.items()
            if value not in (None, "")
        )
        interpretation_html = "".join("<li>{}</li>".format(html.escape(text)) for text in interpretation)
        jump_badge = (
            "Resalto {} · {:.2f} m".format(jump_event.get("classification", "detectado"), float(jump_event.get("abscissa_m", 0.0)))
            if jump_event else ("Régimen mixto activo · sin resalto" if metadata.get("mixed_regime") else "RGV convencional")
        )

        document = r'''<!doctype html>
<html lang="es"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>13. Hidráulica · Informe interactivo</title>
<style>
:root{--ink:#153340;--muted:#607985;--panel:#fff;--line:#c9d8df;--accent:#078cad;--cyan:#19a7d5;--brown:#795d43;--soft:#edf6f9;--warn:#fff4d8;--jump:#b33b68}
*{box-sizing:border-box}body{margin:0;font-family:Inter,Segoe UI,Arial,sans-serif;background:#eaf2f5;color:var(--ink)}
header{background:linear-gradient(135deg,#073d50,#087c9b);color:white;padding:20px 24px}h1{margin:0 0 6px;font-size:25px}header p{margin:0;opacity:.9}.wrap{max-width:1500px;margin:auto;padding:14px}.grid{display:grid;grid-template-columns:repeat(12,1fr);gap:12px}.card{background:var(--panel);border:1px solid var(--line);border-radius:12px;padding:13px;box-shadow:0 1px 3px #16374712}.span12{grid-column:span 12}.span6{grid-column:span 6}.span4{grid-column:span 4}
.metrics{display:flex;flex-wrap:wrap;gap:8px;margin-top:10px}.chip{background:#e4f5fa;border:1px solid #9ed5e5;border-radius:999px;padding:6px 10px;font-size:13px}.chip.jump{background:#fdeaf1;border-color:#e1a2ba;color:#7b2445}h2{font-size:17px;margin:0 0 10px}.sub{font-size:12px;color:var(--muted);margin-top:-5px;margin-bottom:8px}.controls{display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin-bottom:7px}select,input,button{font:inherit;border:1px solid #aebfc8;border-radius:7px;background:#fff;padding:5px 8px;color:var(--ink)}button{cursor:pointer}button:hover{background:#eef8fb}canvas{display:block;width:100%;height:360px;border:1px solid #d4e0e5;border-radius:9px;background:#fbfdfe;touch-action:none}.smallcanvas{height:330px}
table{width:100%;border-collapse:collapse;font-size:12px}th,td{border:1px solid #d1dde2;padding:6px 7px;text-align:left}th{background:#eff6f8;position:sticky;top:0}.tablewrap{max-height:430px;overflow:auto;border-radius:8px}.config td:first-child{font-weight:600;width:43%}.interpret{background:#f8fcfd}.interpret li{margin:7px 0;line-height:1.4}.jumpbox{background:#fff0f5;border:1px solid #e5a7bf}.warning{background:var(--warn);border:1px solid #e0c36c;border-radius:9px;padding:10px;font-size:12px;line-height:1.4}.tooltip{position:fixed;pointer-events:none;z-index:50;background:#102f3c;color:#fff;border-radius:7px;padding:7px 9px;font-size:12px;display:none;max-width:300px;box-shadow:0 4px 18px #0004}.legend{display:flex;gap:12px;font-size:12px;color:var(--muted);flex-wrap:wrap}.sw{display:inline-block;width:14px;height:4px;margin-right:4px;vertical-align:middle}.files a{color:#006f91;word-break:break-all}.muted{color:var(--muted)}
@media(max-width:950px){.span6,.span4{grid-column:span 12}canvas{height:310px}}
</style></head><body>
<header><h1>13. Hidráulica · Informe interactivo</h1><p>Simulación 1D con ST múltiples · generado __GENERATED__</p><div class="metrics"><span class="chip">Q = __Q__ m³/s</span><span class="chip">__NST__ ST</span><span class="chip">__BOUNDARY__</span><span class="chip jump">__JUMP_BADGE__</span></div></header>
<div class="wrap"><div class="grid">
<section class="card span4"><h2>Configuración de la simulación</h2><table class="config"><tbody id="configBody"></tbody></table></section>
<section class="card span4 interpret"><h2>Interpretación práctica</h2><ul>__INTERPRETATION__</ul><div class="warning">La interpretación es automática y comparativa. No sustituye la revisión de geometría, condiciones de contorno, estructuras, datos de campo ni un modelo 2D cuando existan efectos claramente bidimensionales.</div></section>
<section class="card span4 __JUMP_CLASS__"><h2>Régimen y resalto</h2><div id="jumpSummary"></div></section>
<section class="card span12"><h2>Perfil Transversal</h2><div class="sub">Selector de ST · rueda = zoom · arrastrar = desplazamiento · doble clic = encuadre completo</div><div class="controls"><label>ST <select id="sectionSelect"></select></label><button id="trReset">Restablecer vista</button><span id="trMetrics" class="muted"></span></div><canvas id="trCanvas" class="smallcanvas"></canvas></section>
<section class="card span12"><h2>Perfil longitudinal</h2><div class="sub">Abscisa desde aguas abajo · rueda = zoom horizontal · arrastrar = desplazamiento · pase el ratón por una ST</div><div class="controls"><label><input type="checkbox" id="showBed" checked> Fondo / Talweg</label><label><input type="checkbox" id="showWater" checked> Lámina de agua</label><button id="longReset">Restablecer vista</button></div><canvas id="longCanvas"></canvas><div class="legend"><span><i class="sw" style="background:#795d43"></i>Fondo</span><span><i class="sw" style="background:#19a7d5"></i>Lámina de agua</span><span><i class="sw" style="background:#b33b68"></i>Resalto</span></div></section>
<section class="card span12"><h2>Vista 3D interactiva</h2><div class="sub">Arrastrar = girar · rueda = zoom · el terreno y la superficie libre proceden de las ST calculadas</div><div class="controls"><label><input type="checkbox" id="webWater" checked> Superficie libre</label><button id="threeReset">Restablecer 3D</button><span id="threeInfo" class="muted"></span></div><canvas id="threeCanvas"></canvas></section>
<section class="card span12"><h2>Resultados hidráulicos por ST</h2><div class="controls"><input id="tableFilter" placeholder="Filtrar ST o condición…"></div><div class="tablewrap"><table><thead><tr><th>ST</th><th>Abscisa (m)</th><th>n Manning</th><th>Fondo (m)</th><th>Agua (m)</th><th>Calado (m)</th><th>Velocidad (m/s)</th><th>Froude</th><th>Pendiente (m/m)</th><th>τ (N/m²)</th><th>Régimen</th><th>Método / condición</th></tr></thead><tbody id="resultsBody"></tbody></table></div></section>
<section class="card span12 files"><h2>Archivos generados</h2><table><thead><tr><th>Producto</th><th>Ruta</th></tr></thead><tbody>__FILES__</tbody></table></section>
</div></div><div id="tooltip" class="tooltip"></div>
<script id="payload" type="application/json">__PAYLOAD__</script>
<script>
(()=>{'use strict';
const P=JSON.parse(document.getElementById('payload').textContent), S=P.sections||[], J=P.jump||null, M=P.metadata||{};
const $=id=>document.getElementById(id), tip=$('tooltip');
const fmt=(v,d=2)=>Number(v).toLocaleString('es-ES',{minimumFractionDigits:d,maximumFractionDigits:d});
function showTip(e,html){tip.innerHTML=html;tip.style.display='block';tip.style.left=(e.clientX+14)+'px';tip.style.top=(e.clientY+14)+'px'}function hideTip(){tip.style.display='none'}
function fitCanvas(c){const dpr=Math.max(1,window.devicePixelRatio||1),r=c.getBoundingClientRect();const w=Math.max(280,Math.round(r.width)),h=Math.max(220,Math.round(r.height));if(c.width!==Math.round(w*dpr)||c.height!==Math.round(h*dpr)){c.width=Math.round(w*dpr);c.height=Math.round(h*dpr)}const ctx=c.getContext('2d');ctx.setTransform(dpr,0,0,dpr,0,0);return {ctx,w,h}}
function line(ctx,pts,color,width=2){if(!pts.length)return;ctx.beginPath();ctx.moveTo(pts[0][0],pts[0][1]);for(let i=1;i<pts.length;i++)ctx.lineTo(pts[i][0],pts[i][1]);ctx.strokeStyle=color;ctx.lineWidth=width;ctx.stroke()}
function axes(ctx,w,h,L,T,R,B,xmin,xmax,ymin,ymax,xLabel,yLabel){ctx.strokeStyle='#d8e3e8';ctx.lineWidth=1;ctx.font='12px Segoe UI';ctx.fillStyle='#526873';ctx.textAlign='right';ctx.textBaseline='middle';for(let i=0;i<=5;i++){const y=T+(h-T-B)*i/5,z=ymax-(ymax-ymin)*i/5;ctx.beginPath();ctx.moveTo(L,y);ctx.lineTo(w-R,y);ctx.stroke();ctx.fillText(fmt(z,2),L-9,y)}ctx.textAlign='center';ctx.textBaseline='top';for(let i=0;i<=5;i++){const x=L+(w-L-R)*i/5,v=xmin+(xmax-xmin)*i/5;ctx.beginPath();ctx.moveTo(x,T);ctx.lineTo(x,h-B);ctx.stroke();ctx.fillText(fmt(v,1),x,h-B+8)}ctx.strokeStyle='#344b57';ctx.lineWidth=1.5;ctx.beginPath();ctx.moveTo(L,T);ctx.lineTo(L,h-B);ctx.lineTo(w-R,h-B);ctx.stroke();ctx.fillStyle='#2d4651';ctx.font='600 13px Segoe UI';ctx.fillText(xLabel,L+(w-L-R)/2,h-21);ctx.save();ctx.translate(16,T+(h-T-B)/2);ctx.rotate(-Math.PI/2);ctx.fillText(yLabel,0,0);ctx.restore()}
// Configuration
const cfg=[['Dirección de ST',M.direction||''],['ST adicionales por sentido',M.count??''],['Equidistancia',fmt(M.spacing||0,2)+' m'],['Anchura corte ST',fmt(M.section_width||0,1)+' m'],['Muestreo transversal',fmt(M.sample_spacing||0,2)+' m'],['Manning',M.manning_mode==='individual'?'Individual por ST':'Común '+fmt(M.manning||0,4)],['K contracción / expansión',fmt(M.k_contraction||0,2)+' / '+fmt(M.k_expansion||0,2)],['Condición de contorno',P.boundary||''],['Régimen mixto',M.mixed_regime?'Activado':'Desactivado'],['Modo resalto',M.mixed_regime?(M.jump_mode==='forced'?'Posición forzada':'Automático · cantidad de movimiento'):'—']];$('configBody').innerHTML=cfg.map(r=>'<tr><td>'+r[0]+'</td><td>'+r[1]+'</td></tr>').join('');
if(J){$('jumpSummary').innerHTML='<p><b>Resalto '+J.classification+'</b></p><table class="config"><tr><td>Abscisa</td><td>'+fmt(J.abscissa_m,2)+' m</td></tr><tr><td>Calados conjugados</td><td>'+fmt(J.pre_depth_m,3)+' → '+fmt(J.post_depth_m,3)+' m</td></tr><tr><td>Froude</td><td>'+fmt(J.pre_froude,2)+' → '+fmt(J.post_froude,2)+'</td></tr><tr><td>Pérdida de energía</td><td>'+fmt(J.energy_loss_m,3)+' m</td></tr><tr><td>Longitud estimada</td><td>'+fmt(J.length_m,2)+' m</td></tr><tr><td>Cierre de momento</td><td>'+fmt(J.momentum_error_pct,2)+' %</td></tr></table>'}else{$('jumpSummary').innerHTML='<p>'+(M.mixed_regime?'Régimen mixto activo. No se detectó un resalto físicamente admisible con los criterios configurados.':'Régimen mixto desactivado.')+'</p>'}
// Table
const tbody=$('resultsBody');function tableRows(filter=''){const f=filter.trim().toLowerCase();tbody.innerHTML=S.filter(s=>!f||(s.id+' '+s.regime+' '+s.method+' '+s.condition).toLowerCase().includes(f)).map(s=>'<tr><td><b>'+s.id+'</b></td><td>'+fmt(s.abscissa,2)+'</td><td>'+fmt(s.manning,4)+'</td><td>'+fmt(s.bed,2)+'</td><td>'+fmt(s.water,2)+'</td><td>'+fmt(s.depth,3)+'</td><td>'+fmt(s.velocity,3)+'</td><td>'+fmt(s.froude,2)+'</td><td>'+fmt(s.slope,5)+'</td><td>'+fmt(s.shear,2)+'</td><td>'+s.regime+'</td><td>'+[s.method,s.condition].filter(Boolean).join(' · ')+'</td></tr>').join('')}tableRows();$('tableFilter').addEventListener('input',e=>tableRows(e.target.value));
// Transverse plot
const sel=$('sectionSelect');S.forEach((s,i)=>{const o=document.createElement('option');o.value=i;o.textContent=s.id+' · '+fmt(s.abscissa,2)+' m';sel.appendChild(o)});let tr={idx:Math.max(0,S.findIndex(s=>s.id==='ST0')),zoom:1,px:0,py:0,drag:false,lx:0,ly:0};if(tr.idx<0)tr.idx=0;sel.value=tr.idx;
function trBounds(s){const xs=s.profile.map(p=>p[0]),zs=s.profile.map(p=>p[1]).concat([s.water]);let xmin=Math.min(...xs),xmax=Math.max(...xs),ymin=Math.min(...zs),ymax=Math.max(...zs),yp=Math.max(.15,(ymax-ymin)*.08);return [xmin,xmax,ymin-yp,ymax+yp]}
function renderTr(){const c=$('trCanvas'),{ctx,w,h}=fitCanvas(c);ctx.clearRect(0,0,w,h);if(!S.length)return;const s=S[tr.idx],b=trBounds(s),cx=(b[0]+b[1])/2+tr.px,cy=(b[2]+b[3])/2+tr.py,dx=(b[1]-b[0])/tr.zoom,dy=(b[3]-b[2])/tr.zoom,xmin=cx-dx/2,xmax=cx+dx/2,ymin=cy-dy/2,ymax=cy+dy/2,L=76,T=16,R=18,B=50;axes(ctx,w,h,L,T,R,B,xmin,xmax,ymin,ymax,'Distancia (m)','Cota (m)');const X=x=>L+(x-xmin)/(xmax-xmin)*(w-L-R),Y=z=>T+(ymax-z)/(ymax-ymin)*(h-T-B);ctx.save();ctx.beginPath();ctx.rect(L,T,w-L-R,h-T-B);ctx.clip();if(s.wet.length>=2){ctx.beginPath();ctx.moveTo(X(s.wet[0][0]),Y(s.water));s.wet.forEach(p=>ctx.lineTo(X(p[0]),Y(p[1])));ctx.lineTo(X(s.wet[s.wet.length-1][0]),Y(s.water));ctx.closePath();ctx.fillStyle='rgba(25,167,213,.32)';ctx.fill();ctx.strokeStyle='#059bc7';ctx.lineWidth=2;ctx.beginPath();ctx.moveTo(X(s.wet[0][0]),Y(s.water));ctx.lineTo(X(s.wet[s.wet.length-1][0]),Y(s.water));ctx.stroke()}line(ctx,s.profile.map(p=>[X(p[0]),Y(p[1])]),'#795d43',2.4);ctx.restore();ctx.fillStyle='#173d4d';ctx.font='600 13px Segoe UI';ctx.textAlign='left';ctx.fillText(s.id+' · Calado '+fmt(s.depth,3)+' m · V '+fmt(s.velocity,3)+' m/s · Fr '+fmt(s.froude,2),L+5,T+16);$('trMetrics').textContent='Abscisa '+fmt(s.abscissa,2)+' m · n '+fmt(s.manning,4)}
sel.addEventListener('change',()=>{tr.idx=Number(sel.value);tr.zoom=1;tr.px=tr.py=0;renderTr()});$('trReset').onclick=()=>{tr.zoom=1;tr.px=tr.py=0;renderTr()};const trC=$('trCanvas');trC.addEventListener('wheel',e=>{e.preventDefault();tr.zoom=Math.max(1,Math.min(30,tr.zoom*Math.exp(-e.deltaY*.0014)));renderTr()},{passive:false});trC.addEventListener('pointerdown',e=>{tr.drag=true;tr.lx=e.clientX;tr.ly=e.clientY;trC.setPointerCapture(e.pointerId)});trC.addEventListener('pointermove',e=>{if(tr.drag){const r=trC.getBoundingClientRect(),s=S[tr.idx],b=trBounds(s),dx=(b[1]-b[0])/tr.zoom,dy=(b[3]-b[2])/tr.zoom;tr.px-=(e.clientX-tr.lx)/r.width*dx;tr.py+=(e.clientY-tr.ly)/r.height*dy;tr.lx=e.clientX;tr.ly=e.clientY;renderTr();hideTip()}else{const s=S[tr.idx],r=trC.getBoundingClientRect(),b=trBounds(s),cx=(b[0]+b[1])/2+tr.px,cy=(b[2]+b[3])/2+tr.py,dx=(b[1]-b[0])/tr.zoom,dy=(b[3]-b[2])/tr.zoom,xmin=cx-dx/2,xmax=cx+dx/2,ymin=cy-dy/2,ymax=cy+dy/2,L=76,T=16,R=18,B=50,X=x=>L+(x-xmin)/(xmax-xmin)*(r.width-L-R),Y=z=>T+(ymax-z)/(ymax-ymin)*(r.height-T-B);let best=null,bd=18;for(const p of s.profile){const d=Math.hypot(e.offsetX-X(p[0]),e.offsetY-Y(p[1]));if(d<bd){bd=d;best=p}}if(best)showTip(e,'<b>'+s.id+'</b><br>Distancia '+fmt(best[0],2)+' m<br>Cota '+fmt(best[1],2)+' m');else hideTip()}});trC.addEventListener('pointerup',()=>tr.drag=false);trC.addEventListener('dblclick',()=>{tr.zoom=1;tr.px=tr.py=0;renderTr()});trC.addEventListener('mouseleave',hideTip);
// Longitudinal
let lg={zoom:1,pan:0,drag:false,lx:0};function longAuto(){const xs=S.map(s=>s.abscissa),zs=S.flatMap(s=>[s.bed,s.water]);return [Math.min(...xs,0),Math.max(...xs,1),Math.min(...zs)-.15,Math.max(...zs)+.15]}
function renderLong(){const c=$('longCanvas'),{ctx,w,h}=fitCanvas(c);ctx.clearRect(0,0,w,h);if(S.length<1)return;const a=longAuto(),full=a[1]-a[0]||1,span=full/lg.zoom,mid=(a[0]+a[1])/2+lg.pan,xmin=mid-span/2,xmax=mid+span/2,ymin=a[2],ymax=a[3],L=82,T=20,R=22,B=52;axes(ctx,w,h,L,T,R,B,xmin,xmax,ymin,ymax,'Abscisa (m)','Cota (m)');const X=x=>L+(x-xmin)/(xmax-xmin)*(w-L-R),Y=z=>T+(ymax-z)/(ymax-ymin)*(h-T-B);ctx.save();ctx.beginPath();ctx.rect(L,T,w-L-R,h-T-B);ctx.clip();if($('showWater').checked&&$('showBed').checked){ctx.beginPath();S.forEach((s,i)=>{const p=[X(s.abscissa),Y(s.water)];i?ctx.lineTo(...p):ctx.moveTo(...p)});for(let i=S.length-1;i>=0;i--)ctx.lineTo(X(S[i].abscissa),Y(S[i].bed));ctx.closePath();ctx.fillStyle='rgba(25,167,213,.20)';ctx.fill()}if($('showBed').checked)line(ctx,S.map(s=>[X(s.abscissa),Y(s.bed)]),'#795d43',2.4);if($('showWater').checked)line(ctx,S.map(s=>[X(s.abscissa),Y(s.water)]),'#079bc8',2.8);if(J){const x=X(J.abscissa_m),half=Math.max(4,(J.length_m||0)/(xmax-xmin)*(w-L-R)/2);ctx.fillStyle='rgba(179,59,104,.14)';ctx.fillRect(x-half,T,half*2,h-T-B);ctx.strokeStyle='#b33b68';ctx.lineWidth=2.4;ctx.beginPath();ctx.moveTo(x,T);ctx.lineTo(x,h-B);ctx.stroke();ctx.fillStyle='#8d2851';ctx.font='600 12px Segoe UI';ctx.fillText('RESALTO HIDRÁULICO',Math.min(w-R-135,x+7),T+16)}S.forEach(s=>{const x=X(s.abscissa),y=Y(s.water);ctx.fillStyle=s.jumpMarker?'#b33b68':'#087fa4';ctx.beginPath();ctx.arc(x,y,s.jumpMarker?5:3.5,0,Math.PI*2);ctx.fill()});ctx.restore()}
$('showBed').onchange=renderLong;$('showWater').onchange=renderLong;$('longReset').onclick=()=>{lg.zoom=1;lg.pan=0;renderLong()};const lc=$('longCanvas');lc.addEventListener('wheel',e=>{e.preventDefault();lg.zoom=Math.max(1,Math.min(25,lg.zoom*Math.exp(-e.deltaY*.0014)));renderLong()},{passive:false});lc.addEventListener('pointerdown',e=>{lg.drag=true;lg.lx=e.clientX;lc.setPointerCapture(e.pointerId)});lc.addEventListener('pointermove',e=>{const r=lc.getBoundingClientRect(),a=longAuto(),full=a[1]-a[0]||1,span=full/lg.zoom,mid=(a[0]+a[1])/2+lg.pan,xmin=mid-span/2,xmax=mid+span/2,L=82,R=22,X=x=>L+(x-xmin)/(xmax-xmin)*(r.width-L-R);if(lg.drag){lg.pan-=(e.clientX-lg.lx)/r.width*span;lg.lx=e.clientX;renderLong();hideTip();return}let best=null,bd=24;S.forEach(s=>{const d=Math.abs(e.offsetX-X(s.abscissa));if(d<bd){bd=d;best=s}});if(best)showTip(e,'<b>'+best.id+'</b><br>Abscisa '+fmt(best.abscissa,2)+' m<br>Agua '+fmt(best.water,2)+' m<br>Calado '+fmt(best.depth,3)+' m<br>V '+fmt(best.velocity,3)+' m/s<br>Fr '+fmt(best.froude,2));else hideTip()});lc.addEventListener('pointerup',()=>lg.drag=false);lc.addEventListener('mouseleave',hideTip);
// Interactive 3D canvas
let th={az:35,el:28,zoom:1,drag:false,lx:0,ly:0};function worldPoint(s,p){const prof=s.profile,mid=prof.length?(prof[0][0]+prof[prof.length-1][0])/2:0,off=p[0]-mid;return [s.center[0]+s.normal[0]*off,s.center[1]+s.normal[1]*off,p[1]]}function waterPoint(s,x){const prof=s.profile,mid=prof.length?(prof[0][0]+prof[prof.length-1][0])/2:0,off=x-mid;return [s.center[0]+s.normal[0]*off,s.center[1]+s.normal[1]*off,s.water]}
function render3(){const c=$('threeCanvas'),{ctx,w,h}=fitCanvas(c);ctx.clearRect(0,0,w,h);if(S.length<1)return;let pts=[];S.forEach(s=>s.profile.forEach(p=>pts.push(worldPoint(s,p))));const mz=pts.reduce((a,p)=>a+p[2],0)/Math.max(1,pts.length),ca=Math.cos(th.az*Math.PI/180),sa=Math.sin(th.az*Math.PI/180),ce=Math.cos(th.el*Math.PI/180),se=Math.sin(th.el*Math.PI/180);function rot(p){const x=p[0],y=p[1],z=(p[2]-mz)*2.0,rx=ca*x-sa*y,ry=sa*x+ca*y,sy=ry*ce-z*se,depth=ry*se+z*ce;return [rx,sy,depth]}const rr=pts.map(rot),xmin=Math.min(...rr.map(p=>p[0])),xmax=Math.max(...rr.map(p=>p[0])),ymin=Math.min(...rr.map(p=>p[1])),ymax=Math.max(...rr.map(p=>p[1])),scale=.86*Math.min(w/Math.max(1,xmax-xmin),h/Math.max(1,ymax-ymin))*th.zoom,cx=w/2,cy=h/2;const proj=p=>{const r=rot(p);return [cx+r[0]*scale,cy+r[1]*scale,r[2]]};let cells=[];for(let r=0;r<S.length-1;r++){const a=S[r],b=S[r+1],n=Math.min(a.profile.length,b.profile.length);for(let i=0;i<n-1;i++){const q=[proj(worldPoint(a,a.profile[i])),proj(worldPoint(a,a.profile[i+1])),proj(worldPoint(b,b.profile[i+1])),proj(worldPoint(b,b.profile[i]))];cells.push({q,depth:q.reduce((v,p)=>v+p[2],0)/4,water:false})}}if($('webWater').checked){for(let r=0;r<S.length-1;r++){const a=S[r],b=S[r+1];if(a.wet.length<2||b.wet.length<2)continue;const q=[proj(waterPoint(a,a.wet[0][0])),proj(waterPoint(a,a.wet[a.wet.length-1][0])),proj(waterPoint(b,b.wet[b.wet.length-1][0])),proj(waterPoint(b,b.wet[0][0]))];cells.push({q,depth:q.reduce((v,p)=>v+p[2],0)/4,water:true})}}cells.sort((a,b)=>a.depth-b.depth);for(const cell of cells){ctx.beginPath();ctx.moveTo(cell.q[0][0],cell.q[0][1]);for(let i=1;i<cell.q.length;i++)ctx.lineTo(cell.q[i][0],cell.q[i][1]);ctx.closePath();ctx.fillStyle=cell.water?'rgba(20,177,218,.48)':'rgba(156,125,91,.32)';ctx.strokeStyle=cell.water?'rgba(0,133,174,.65)':'rgba(111,83,58,.22)';ctx.lineWidth=.7;ctx.fill();ctx.stroke()}S.forEach(s=>{const p=proj([s.center[0],s.center[1],s.water]);ctx.fillStyle='#204754';ctx.font='11px Segoe UI';ctx.fillText(s.id,p[0]+4,p[1]-4)});if(J){let js=S.reduce((best,s)=>Math.abs(s.abscissa-J.abscissa_m)<Math.abs(best.abscissa-J.abscissa_m)?s:best,S[0]),p=proj([js.center[0],js.center[1],(J.pre_water_level_m+J.post_water_level_m)/2]);ctx.strokeStyle='#b33b68';ctx.fillStyle='rgba(255,235,243,.95)';ctx.lineWidth=3;ctx.beginPath();ctx.arc(p[0],p[1],9,0,Math.PI*2);ctx.fill();ctx.stroke();ctx.fillStyle='#8a234d';ctx.font='700 13px Segoe UI';ctx.fillText('RESALTO HIDRÁULICO · '+J.classification,p[0]+13,p[1]-8)}$('threeInfo').textContent='Az '+fmt(th.az,0)+'° · elevación '+fmt(th.el,0)+'° · zoom ×'+fmt(th.zoom,2)}
const tc=$('threeCanvas');tc.addEventListener('pointerdown',e=>{th.drag=true;th.lx=e.clientX;th.ly=e.clientY;tc.setPointerCapture(e.pointerId)});tc.addEventListener('pointermove',e=>{if(!th.drag)return;th.az=(th.az+(e.clientX-th.lx)*.5)%360;th.el=Math.max(-80,Math.min(80,th.el-(e.clientY-th.ly)*.35));th.lx=e.clientX;th.ly=e.clientY;render3()});tc.addEventListener('pointerup',()=>th.drag=false);tc.addEventListener('wheel',e=>{e.preventDefault();th.zoom=Math.max(.2,Math.min(20,th.zoom*Math.exp(-e.deltaY*.0015)));render3()},{passive:false});$('webWater').onchange=render3;$('threeReset').onclick=()=>{th={az:35,el:28,zoom:1,drag:false,lx:0,ly:0};render3()};
function renderAll(){renderTr();renderLong();render3()}window.addEventListener('resize',renderAll);renderAll();
})();
</script></body></html>'''
        replacements = {
            "__GENERATED__": html.escape(str(metadata.get("generated", ""))),
            "__Q__": "{:.3f}".format(float(metadata.get("discharge", 0.0))).replace(".", ","),
            "__NST__": str(len(ordered)),
            "__BOUNDARY__": html.escape(boundary_text),
            "__JUMP_BADGE__": html.escape(jump_badge),
            "__INTERPRETATION__": interpretation_html,
            "__FILES__": file_rows,
            "__PAYLOAD__": payload_json,
            "__JUMP_CLASS__": "jumpbox" if jump_event else "",
        }
        for key, value in replacements.items():
            document = document.replace(key, value)
        os.makedirs(output_dir, exist_ok=True)
        with open(report, "w", encoding="utf-8") as handle:
            handle.write(document)
        return report
    def _show_multi_metrics(self, sections, metadata):
        def value2(value, unit=""):
            text = "{:.2f}".format(float(value)).replace(".", ",")
            return text + ((" " + unit) if unit else "")

        def range_html(values, decimals, unit):
            values = [float(value) for value in values]
            middle = sum(values) / max(1, len(values))
            pattern = "{:.%df}" % int(decimals)

            def formatted(value):
                return pattern.format(float(value)).replace(".", ",")

            safe_unit = html.escape(unit)
            return "{} {} – <b>{} {}</b> – {} {}".format(
                formatted(min(values)), safe_unit,
                formatted(middle), safe_unit,
                formatted(max(values)), safe_unit,
            )

        depths = [s["result"]["depth"] for s in sections]
        waters = [s["result"]["water_level"] for s in sections]
        slopes = [s["slope"] for s in sections]
        rows = [
            ("Número total de ST", str(len(sections)), False),
            ("Longitud del tramo", value2(sections[-1]["longitudinal_m"] - sections[0]["longitudinal_m"], "m"), False),
            ("Calado", range_html(depths, 2, "m"), True),
            ("Cota de agua mínima", value2(min(waters), "m"), False),
            ("Cota de agua máxima", value2(max(waters), "m"), False),
            ("Pendiente local", range_html(slopes, 4, "m/m"), True),
            ("Caudal", value2(metadata["discharge"], "m³/s"), False),
        ]
        jump_event = metadata.get("jump_event") or None
        if metadata.get("mixed_regime"):
            rows.append(("Régimen mixto", "Activo", False))
        if jump_event:
            rows.extend([
                ("Resalto hidráulico", "{} · abscisa {:.2f} m".format(jump_event.get("classification", "detectado"), jump_event.get("abscissa_m", 0.0)).replace(".", ","), False),
                ("Calados conjugados", "{:.3f} m → {:.3f} m".format(jump_event.get("pre_depth_m", 0.0), jump_event.get("post_depth_m", 0.0)).replace(".", ","), False),
                ("Pérdida de energía resalto", "{:.3f} m".format(jump_event.get("energy_loss_m", 0.0)).replace(".", ","), False),
                ("Longitud estimada resalto", "{:.2f} m".format(jump_event.get("length_m", 0.0)).replace(".", ","), False),
            ])
        self.metrics.clearContents()
        self.metrics.setRowCount(len(rows))
        for row, (name, value, rich_value) in enumerate(rows):
            self.metrics.setItem(row, 0, QTableWidgetItem(name))
            if rich_value:
                value_label = QLabel(value, self.metrics)
                value_label.setTextFormat(Qt.RichText)
                value_label.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
                value_label.setContentsMargins(4, 0, 4, 0)
                value_label.setStyleSheet("QLabel {background:transparent;}")
                value_label.setToolTip("Mínimo – medio – máximo")
                self.metrics.setCellWidget(row, 1, value_label)
            else:
                item = QTableWidgetItem(value)
                font = item.font()
                font.setBold(True)
                item.setFont(font)
                self.metrics.setItem(row, 1, item)
        self.metrics.resizeRowsToContents()
        self.metrics.resizeColumnToContents(0)
        self.metrics.horizontalHeader().resizeSection(0, max(240, self.metrics.columnWidth(0) + 14))
        self._fit_metrics_height()

    @staticmethod
    def _map_point(center, normal, distance):
        return QgsPointXY(center.x() + normal[0] * distance, center.y() + normal[1] * distance)

    @classmethod
    def _save_outputs(cls, output_dir, crs, center, normal, profile, results, metadata):
        os.makedirs(output_dir, exist_ok=True)
        section_center_abscissa = 0.5 * (float(profile[0][0]) + float(profile[-1][0]))
        section_start = cls._map_point(center, normal, float(profile[0][0]) - section_center_abscissa)
        section_end = cls._map_point(center, normal, float(profile[-1][0]) - section_center_abscissa)
        section_path = os.path.join(output_dir, "Seccion_transversal_cierre.shp")
        water_line_path = os.path.join(output_dir, "Espejo_agua_seccion.shp")
        outlet_path = os.path.join(output_dir, "Punto_cierre_hidraulica.shp")
        common = {
            "Q_m3s": float(metadata["discharge"]),
            "n_Manning": float(metadata["manning"]),
            "S_m_m": float(metadata["slope"]),
            "WSE_m": float(results["water_level"]),
            "calado_m": float(results["depth"]),
            "ancho_m": float(results["top_width"]),
            "vel_ms": float(results["velocity"]),
            "Froude": float(results["froude"]),
            "az_flujo": float(metadata.get("flow_azimuth", 0.0)),
            "az_ST": float(metadata.get("section_azimuth", 0.0)),
            "ang_ST": float(metadata.get("section_flow_angle", 90.0)),
        }
        cls._write_vector(
            "LineString",
            crs,
            QgsGeometry.fromPolylineXY([section_start, section_end]),
            common,
            section_path,
        )
        wet_left = cls._map_point(center, normal, float(results["wet"][0][0]) - section_center_abscissa)
        wet_right = cls._map_point(center, normal, float(results["wet"][-1][0]) - section_center_abscissa)
        cls._write_vector(
            "LineString",
            crs,
            QgsGeometry.fromPolylineXY([wet_left, wet_right]),
            common,
            water_line_path,
        )
        cls._write_vector(
            "Point",
            crs,
            QgsGeometry.fromPointXY(center),
            common,
            outlet_path,
        )
        csv_path = os.path.join(output_dir, "Perfil_seccion_transversal.csv")
        with open(csv_path, "w", newline="", encoding="utf-8-sig") as handle:
            writer = csv.writer(handle, delimiter=";")
            writer.writerow(("distancia_m", "cota_terreno_m", "cota_agua_m", "profundidad_m"))
            for distance, elevation in profile:
                depth = max(0.0, results["water_level"] - elevation)
                writer.writerow(("{:.3f}".format(distance), "{:.3f}".format(elevation), "{:.3f}".format(results["water_level"]), "{:.3f}".format(depth)))
        return {
            "section": section_path,
            "water_line": water_line_path,
            "outlet": outlet_path,
            "csv": csv_path,
        }

    @staticmethod
    def _style_and_load(iface, paths):
        project = QgsProject.instance()
        canvas = iface.mapCanvas()
        specs = (
            (paths["water_line"], "Espejo de agua en la sección", "water"),
            (paths["section"], "Sección transversal de cierre", "section"),
            (paths["outlet"], "Punto hidráulico de cierre", "point"),
        )
        prepared = []
        for path, name, kind in specs:
            layer = QgsVectorLayer(path, name, "ogr")
            if not layer.isValid():
                raise HydraulicComputationError(
                    "QGIS no pudo abrir la capa hidráulica recién calculada: {}".format(path)
                )
            if kind == "water":
                symbol = QgsLineSymbol.createSimple({"color": "0,174,239", "width": "2.2"})
            elif kind == "section":
                symbol = QgsLineSymbol.createSimple({
                    "color": "204,45,145", "width": "1.1", "line_style": "dash"
                })
            else:
                symbol = QgsMarkerSymbol.createSimple({
                    "name": "diamond", "color": "255,190,0", "outline_color": "92,49,0",
                    "outline_width": "0.8", "size": "5.5"
                })
            layer.setRenderer(QgsSingleSymbolRenderer(symbol))
            prepared.append(layer)

        group = _replace_results(project)
        group.setExpanded(True)
        prepared_by_name = {layer.name(): layer for layer in prepared}
        for _path, name, _kind in reversed(specs):
            layer = prepared_by_name[name]
            layer.setCustomProperty(OWNER, "result")
            register_layer(project, layer, False)
            node = group.insertLayer(0, layer)
            node.setExpanded(False)
            node.setItemVisibilityChecked(True)
            layer.triggerRepaint()
        canvas.refresh()

    @staticmethod
    def _svg_profile(profile, results):
        width, height = 940, 380
        left, top, right, bottom = 70, 28, 25, 52
        xs = [x for x, _z in profile]
        zs = [z for _x, z in profile]
        z_min = min(zs + [results["water_level"]])
        z_max = max(zs + [results["water_level"]])
        pad = max(0.5, (z_max - z_min) * 0.1)
        z_min -= pad
        z_max += pad
        x_min, x_max = min(xs), max(xs)
        pw, ph = width - left - right, height - top - bottom
        px = lambda x: left + (x - x_min) / max(1e-9, x_max - x_min) * pw
        py = lambda z: top + (z_max - z) / max(1e-9, z_max - z_min) * ph
        terrain = " ".join("{:.1f},{:.1f}".format(px(x), py(z)) for x, z in profile)
        wet = results["wet"]
        water_polygon = [(wet[0][0], results["water_level"])] + wet + [(wet[-1][0], results["water_level"])]
        water_points = " ".join("{:.1f},{:.1f}".format(px(x), py(z)) for x, z in water_polygon)
        lines = []
        labels = []
        for i in range(6):
            y = top + i * ph / 5.0
            z = z_max - i * (z_max - z_min) / 5.0
            lines.append('<line x1="{}" y1="{:.1f}" x2="{}" y2="{:.1f}" class="grid"/>'.format(left, y, left + pw, y))
            labels.append('<text x="{}" y="{:.1f}" text-anchor="end" class="tick">{}</text>'.format(left - 10, y + 4, "{:.1f}".format(z).replace(".", ",")))
        for i in range(6):
            x = left + i * pw / 5.0
            distance = x_min + i * (x_max - x_min) / 5.0
            lines.append('<line x1="{:.1f}" y1="{}" x2="{:.1f}" y2="{}" class="grid"/>'.format(x, top, x, top + ph))
            labels.append('<text x="{:.1f}" y="{}" text-anchor="middle" class="tick">{}</text>'.format(
                x, top + ph + 22, "{:.1f}".format(distance).replace(".", ",")
            ))
        return """<svg viewBox="0 0 {w} {h}" role="img" aria-label="Sección transversal con terreno y lámina de agua">
<style>.grid{{stroke:#d9e3e8;stroke-width:1;stroke-dasharray:4 4}}.tick{{font:13px Arial;fill:#445b66}}.axis{{font:14px Arial;fill:#263f4a;font-weight:bold}}</style>
<rect width="100%" height="100%" rx="10" fill="#fbfdff" stroke="#aebfc8"/>{grid}{labels}
<polygon points="{water}" fill="#27aee4" fill-opacity=".32" stroke="none"/>
<polyline points="{terrain}" fill="none" stroke="#543d28" stroke-width="3"/>
<line x1="{wx1:.1f}" y1="{wy:.1f}" x2="{wx2:.1f}" y2="{wy:.1f}" stroke="#008ac5" stroke-width="3"/>
<text x="{cx:.1f}" y="{h2}" text-anchor="middle" class="axis">Distancia (m)</text>
<text x="18" y="{cy:.1f}" text-anchor="middle" class="axis" transform="rotate(-90 18 {cy:.1f})">Cota (m)</text></svg>""".format(
            w=width,
            h=height,
            grid="".join(lines),
            labels="".join(labels),
            water=water_points,
            terrain=terrain,
            wx1=px(wet[0][0]),
            wx2=px(wet[-1][0]),
            wy=py(results["water_level"]),
            cx=left + pw / 2,
            h2=height - 12,
            cy=top + ph / 2,
        )

    @classmethod
    def _write_report(cls, output_dir, profile, results, metadata, paths):
        report = os.path.join(output_dir, "13. Hidraulica - Seccion de cierre.html")
        metrics = (
            ("Caudal", "{:.3f} m³/s".format(metadata["discharge"])),
            ("Manning", "{:.4f}".format(metadata["manning"])),
            ("Pendiente", "{:.4f} m/m".format(metadata["slope"]).replace(".", ",")),
            ("Calado normal", "{:.2f} m".format(results["depth"]).replace(".", ",")),
            ("Cota del agua", "{:.2f} m".format(results["water_level"]).replace(".", ",")),
            ("Anchura inundada", "{:.2f} m".format(results["top_width"]).replace(".", ",")),
            ("Área mojada", "{:.2f} m²".format(results["area"]).replace(".", ",")),
            ("Perímetro mojado", "{:.2f} m".format(results["perimeter"]).replace(".", ",")),
            ("Radio hidráulico", "{:.2f} m".format(results["radius"]).replace(".", ",")),
            ("Velocidad media", "{:.2f} m/s".format(results["velocity"]).replace(".", ",")),
            ("Froude", "{:.2f} · {}".format(results["froude"], results["regime"]).replace(".", ",")),
        )
        cards = "".join('<div class="metric"><span>{}</span><b>{}</b></div>'.format(html.escape(a), html.escape(b)) for a, b in metrics)
        file_rows = "".join(
            '<tr><td>{}</td><td><a href="{}">{}</a></td></tr>'.format(
                html.escape(str(key)),
                QUrl.fromLocalFile(os.fspath(value) if isinstance(value, os.PathLike) else str(value)).toString(),
                html.escape(os.fspath(value) if isinstance(value, os.PathLike) else str(value)),
            )
            for key, value in paths.items()
            if value not in (None, "")
        )
        document = """<!doctype html><html lang="es"><head><meta charset="utf-8"><title>13. Hidráulica</title>
<style>body{{font-family:Arial,sans-serif;margin:18px;color:#17323e;background:#eef5f7}}h1{{margin:0 0 4px}}.lead{{background:#fff;border-left:6px solid #07809d;padding:12px;border-radius:8px}}.metrics{{display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:8px;margin:14px 0}}.metric{{background:#fff;border:1px solid #b8cbd4;border-radius:8px;padding:9px}}.metric span{{display:block;color:#4e6874;font-size:13px}}.metric b{{display:block;font-size:20px;margin-top:4px;color:#075f79}}.panel{{background:#fff;border:1px solid #b8cbd4;border-radius:10px;padding:12px;margin-top:12px}}table{{width:100%;border-collapse:collapse;font-size:13px}}td,th{{border:1px solid #ced9de;padding:6px;text-align:left}}.warning{{background:#fff7df;border:1px solid #e6c66a;padding:10px;border-radius:8px;line-height:1.4}}a{{color:#006d91}}</style></head><body>
<div class="lead"><h1>13. Hidráulica · sección de cierre</h1><p>Calado normal mediante Manning para régimen permanente y uniforme. Generado: {generated}.</p></div>
<div class="metrics">{cards}</div><div class="panel"><h2>Sección transversal</h2>{svg}</div>
<div class="panel"><h2>Archivos generados</h2><table><tr><th>Producto</th><th>Ruta</th></tr>{files}</table></div>
<p class="warning"><b>Alcance:</b> el espejo de agua mostrado corresponde a la anchura mojada calculada en esta sección transversal. No constituye un mapa de inundación ni extrapola la lámina aguas arriba o aguas abajo. El resultado supone flujo permanente, uniforme, unidimensional y una rugosidad representativa.</p>
</body></html>""".format(generated=html.escape(metadata["generated"]), cards=cards, svg=cls._svg_profile(profile, results), files=file_rows)
        with open(report, "w", encoding="utf-8") as handle:
            handle.write(document)
        return report

    def _show_metrics(self, results, metadata):
        def value2(value, unit=""):
            text = "{:.2f}".format(float(value)).replace(".", ",")
            return text + ((" " + unit) if unit else "")

        def value4(value, unit=""):
            text = "{:.4f}".format(float(value)).replace(".", ",")
            return text + ((" " + unit) if unit else "")

        q_label = "Caudal calculado" if metadata.get("prediction_mode") == "water_to_q" else "Caudal de cálculo"
        rows = (
            (q_label, value2(metadata.get("discharge", 0.0), "m³/s")),
            ("Cota mínima del cauce", value2(results["bed_elevation"], "m")),
            ("Cota de la lámina", value2(results["water_level"], "m")),
            ("Calado normal", value2(results["depth"], "m")),
            ("Anchura de agua", value2(results["top_width"], "m")),
            ("Área mojada", value2(results["area"], "m²")),
            ("Perímetro mojado", value2(results["perimeter"], "m")),
            ("Radio hidráulico", value2(results["radius"], "m")),
            ("Velocidad media", value2(results["velocity"], "m/s")),
            ("Número de Froude", value2(results["froude"]) + " ({})".format(results["regime"])),
            ("Pendiente utilizada", value4(metadata["slope"], "m/m")),
        )
        self.metrics.setRowCount(len(rows))
        for row, (name, value) in enumerate(rows):
            self.metrics.setItem(row, 0, QTableWidgetItem(name))
            value_item = QTableWidgetItem(value)
            value_font = value_item.font()
            value_font.setBold(True)
            value_item.setFont(value_font)
            self.metrics.setItem(row, 1, value_item)
        self.metrics.resizeRowsToContents()
        self.metrics.resizeColumnToContents(0)
        self.metrics.horizontalHeader().resizeSection(0, max(240, self.metrics.columnWidth(0) + 14))
        self._fit_metrics_height()

    def _populate_st_results_table(self, sections):
        self.st_results_table.setRowCount(len(sections))
        for row, section in enumerate(sections):
            result = section["result"]
            values = (
                section["id"],
                "{:.2f}".format(float(section.get("abscissa_m", section["longitudinal_m"]))).replace(".", ","),
                "{:.4f}".format(float(section.get("manning_n", self.manning.value()))).replace(".", ","),
                "{:.2f}".format(result["bed_elevation"]).replace(".", ","),
                "{:.2f}".format(result["water_level"]).replace(".", ","),
                "{:.2f}".format(result["depth"]).replace(".", ","),
                "{:.2f}".format(result["velocity"]).replace(".", ","),
                "{:.2f}".format(result["froude"]).replace(".", ","),
                "{:.2f}".format(result.get("shear_stress", 0.0)).replace(".", ","),
                result.get("step_method", ""),
            )
            for column, value in enumerate(values):
                self.st_results_table.setItem(row, column, QTableWidgetItem(str(value)))
        self.st_results_table.resizeColumnsToContents()
        self.st_results_table.resizeRowsToContents()

    def _run_multiple_calculation(
        self,
        dem,
        network,
        line_geom,
        chainage,
        geometric_tangent,
        flow_tangent,
        flow_direction_note,
        discharge,
        boundary_water_level=None,
        automatic=False,
        directed_d8=False,
    ):
        direction = self.multi_direction.currentText()
        count = int(self.multi_count.value())
        station_spacing = float(self.multi_spacing.value())
        manual_slope = self.slope_ratio.value() if self.manual_slope.isChecked() else None
        manning_by_id = self._manning_by_section_id()
        sections = self._build_multiple_sections(
            dem=dem,
            network_crs=network.crs(),
            line_geom=line_geom,
            base_chainage=chainage,
            base_geometric_tangent=geometric_tangent,
            base_flow_tangent=flow_tangent,
            width=float(self.section_width.value()),
            sample_spacing=float(self.sample_spacing.value()),
            slope_reach=float(self.slope_reach.value()),
            manual_slope=manual_slope,
            discharge=float(discharge),
            manning_n=float(self.manning.value()),
            direction_text=direction,
            count=count,
            station_spacing=station_spacing,
            manning_by_id=manning_by_id,
            directed_d8=directed_d8,
        )
        boundary_index = None
        if boundary_water_level is not None:
            reference = next(s for s in sections if s["id"] == "ST0")
            boundary = self._solve_discharge_for_level(
                reference["profile"], float(boundary_water_level), float(reference.get("manning_n", self.manning.value())), float(reference["slope"])
            )
            # Q was obtained from this same ST0 level; preserve it as the profile boundary condition.
            boundary["step_method"] = "ST0 · cota de agua indicada (condición inicial)"
            reference["normal_result"] = boundary
            reference["result"] = boundary
            boundary_index = sections.index(reference)
        jump_event = None
        mixed_enabled = bool(self._mixed_regime_enabled)
        config = dict(self._mixed_regime_config)
        # A prescribed ST0 level can only serve as mixed-flow boundary when ST0
        # lies at a reach end. Otherwise preserve the exact interior boundary using RGV.
        can_use_mixed = boundary_index is None or boundary_index in (0, len(sections) - 1)
        if mixed_enabled and can_use_mixed:
            sections, jump_event = self._solve_mixed_profile_with_jump(
                sections,
                float(discharge),
                k_contraction=float(self.k_contraction.value()),
                k_expansion=float(self.k_expansion.value()),
                mode=str(config.get("mode", "auto")),
                momentum_tolerance=float(config.get("momentum_tolerance", 0.08)),
                fr_super_min=float(config.get("fr_super_min", 1.05)),
                fr_sub_max=float(config.get("fr_sub_max", 0.95)),
                forced_abscissa=float(config.get("forced_abscissa", 0.0)),
                jump_length_factor=float(config.get("jump_length_factor", 6.0)),
                allow_submerged=bool(config.get("allow_submerged", True)),
            )
        else:
            sections = self._solve_longitudinal_profile(
                sections, float(discharge), float(self.manning.value()), boundary_index=boundary_index,
                k_contraction=float(self.k_contraction.value()),
                k_expansion=float(self.k_expansion.value()),
            )
        # Compute Flow Distribution 1D for every ST once. The same values drive
        # Perfil Transversal, Vista 3D/planta and the persistent QGIS velocity map.
        for section in sections:
            result = section.get("result") or {}
            result["discharge"] = float(discharge)
            result["velocity_distribution"] = self._velocity_distribution_1d(
                section.get("profile") or [], result, float(discharge),
                float(section.get("manning_n", self.manning.value())),
            )

        root = self._hydraulics_output_directory(create=True)
        stamp = time.strftime("%Y%m%d_%H%M%S")
        output_dir = (
            self._automatic_preview_directory(root)
            if automatic else tempfile.mkdtemp(prefix="Perfil_longitudinal_"+stamp+"_", dir=root)
        )
        metadata = {
            "discharge": float(discharge),
            "manning": float(self.manning.value()),
            "prediction_mode": "water_to_q" if boundary_water_level is not None else "q_to_water",
            "generated": time.strftime("%d/%m/%Y %H:%M:%S"),
            "direction": direction,
            "spacing": station_spacing,
            "count": count,
            "section_width": float(self.section_width.value()),
            "sample_spacing": float(self.sample_spacing.value()),
            "slope_reach": float(self.slope_reach.value()),
            "manual_slope": bool(self.manual_slope.isChecked()),
            "slope_ratio": float(self.slope_ratio.value()) if self.manual_slope.isChecked() else None,
            "manning_mode": "individual" if self.multi_manning_mode.currentIndex() == 1 else "comun",
            "k_contraction": float(self.k_contraction.value()),
            "k_expansion": float(self.k_expansion.value()),
            "mixed_regime": mixed_enabled,
            "jump_mode": str(config.get("mode", "auto")) if mixed_enabled else "off",
            "jump_event": jump_event,
            "jump_momentum_tolerance_pct": 100.0 * float(config.get("momentum_tolerance", 0.08)),
            "jump_fr_super_min": float(config.get("fr_super_min", 1.05)),
            "jump_fr_sub_max": float(config.get("fr_sub_max", 0.95)),
            "jump_length_factor": float(config.get("jump_length_factor", 6.0)),
        }
        # Keep the last valid QGIS result visible until all new files have been
        # written successfully. Automatic previews use unique folders, so no open
        # shapefile is overwritten.
        paths = self._save_multi_outputs(output_dir, network.crs(), sections, metadata)
        report = None
        if not automatic:
            report = self._write_multi_report(output_dir, sections, metadata, paths)
            paths["report"] = report
            # Abrir el HTML antes de cualquier limpieza/estilizado de QGIS: un
            # fallo posterior de representación no debe impedir ver el informe.
            self._open_generated_report(report)
        self._style_and_load_multiple(self.iface, paths)
        if not automatic and self._usable_drainage_dataset(self.network_path.text()):
            self._show_integrated_drainage_in_qgis(self.network_path.text())
        if automatic:
            self._prune_automatic_preview_directories(root, output_dir)
        self._sync_qgis_water_visibility()
        self._update_drainage_scale_style()

        self._set_profile_sections(sections, network.crs())
        self.results_longitudinal_plot.set_sections(sections)
        self.results_longitudinal_plot.set_jump_event(jump_event)
        self.perspective_3d.set_sections(sections)
        self.perspective_3d.set_jump_event(jump_event)
        self._prepare_qgis_flow_animation(sections, network.crs())
        self._populate_st_results_table(sections)
        self._show_multi_metrics(sections, metadata)
        fallback_count = sum(1 for s in sections if "respaldo" in s["result"].get("step_method", ""))
        warning = ""
        if fallback_count:
            warning = "<br><b>Atención:</b> {} ST no admitieron una raíz de paso estándar contenida y usan Manning local como respaldo.".format(fallback_count)
        boundary_section = next((section for section in sections if section.get("boundary_condition")), None)
        boundary_note = (
            "Condición de contorno: {} · {}.".format(boundary_section["id"], boundary_section["result"].get("step_method", ""))
            if boundary_section else "Condición de contorno automática."
        )
        manning_note = (
            "Manning n individual por ST." if metadata.get("manning_mode") == "individual"
            else "Manning n común = {:.4f}.".format(metadata["manning"])
        )
        if jump_event:
            jump_note = (
                "Régimen mixto: resalto {} en abscisa {:.2f} m · y1={:.3f} m → y2={:.3f} m · "
                "Fr1={:.2f} · ΔE={:.3f} m · L≈{:.2f} m · error momento={:.2f} %."
            ).format(
                jump_event.get("classification", "detectado"), jump_event.get("abscissa_m", 0.0),
                jump_event.get("pre_depth_m", 0.0), jump_event.get("post_depth_m", 0.0),
                jump_event.get("pre_froude", 0.0), jump_event.get("energy_loss_m", 0.0),
                jump_event.get("length_m", 0.0), jump_event.get("momentum_error_pct", 0.0),
            )
        elif mixed_enabled and not can_use_mixed:
            jump_note = "Régimen mixto no evaluado: la cota impuesta en ST0 actúa como contorno interior."
        elif mixed_enabled:
            jump_note = "Régimen mixto activo: no se detectó un resalto físicamente admisible con los criterios configurados."
        else:
            jump_note = "Régimen mixto desactivado: cálculo RGV convencional."
        self._set_status_html(
            '<span style="color:#176b32"><b>Perfil hidráulico 1D completado.</b></span><br>'
            '{} ST · equidistancia {:.2f} m · {}.<br>{}<br>{}<br>{}<br>{}{}'.format(
                len(sections), station_spacing, html.escape(direction), html.escape(boundary_note),
                html.escape(manning_note), html.escape(jump_note), html.escape(flow_direction_note), warning
            )
        )
        self.last_results = {"sections": sections, "metadata": metadata, "paths": paths, "mode": "multiple", "jump_event": jump_event}
        self._auto_last_error = ""
        if not automatic and report:
            self.iface.messageBar().pushSuccess(
                "13. Hidráulica",
                "Múltiples ST, perfil longitudinal, capas de agua, vista 3D e informe generados correctamente.",
            )

    def _open_generated_report(self, report):
        """Open a freshly written H13 report without coupling it to QGIS layer styling."""
        report_path = os.path.abspath(os.fspath(report) if isinstance(report, os.PathLike) else str(report or ""))
        if not report_path or not os.path.isfile(report_path):
            raise HydraulicComputationError(
                "No se encontró el informe hidráulico recién generado."
            )
        if not QDesktopServices.openUrl(QUrl.fromLocalFile(report_path)):
            raise HydraulicComputationError(
                "El informe se generó correctamente, pero Windows no pudo abrirlo: {}".format(
                    report_path
                )
            )
        return report_path

    def _run(self):
        """Manual force/save action. Automatic recalculation uses the same engine."""
        if self._auto_timer is not None:
            self._auto_timer.stop()
        self._auto_pending = False
        self._execute_run(automatic=False)

    def _resolve_closure_point(self, network):
        if self._outlet_uses_map_pick():
            if self._closure_point is None:
                raise HydraulicComputationError(
                    "Pique primero en QGIS un punto aproximadamente sobre la red de drenaje."
                )
            point = QgsPointXY(self._closure_point)
            if self._closure_point_crs is not None and self._closure_point_crs.isValid() and self._closure_point_crs != network.crs():
                point = QgsCoordinateTransform(
                    self._closure_point_crs, network.crs(), QgsProject.instance()
                ).transform(point)
            return point
        outlet = self._layer_from_path(self.outlet_path.text(), QgsVectorLayer, QgsWkbTypes.PointGeometry)
        if outlet is None:
            raise HydraulicComputationError("Seleccione un archivo puntual válido para el punto de estudio.")
        point = self._first_point(outlet)
        if outlet.crs() != network.crs():
            point = QgsCoordinateTransform(outlet.crs(), network.crs(), QgsProject.instance()).transform(point)
        return point

    def _execute_run(self, automatic=False):
        if self._run_in_progress or self._drainage_generation_running:
            return
        # Reactive recalculation must update the page the user is actually
        # inspecting, never force a jump back to Perfil Transversal.
        active_view_tab = self.view_tabs.currentWidget() if self.view_tabs is not None else None
        try:
            self._run_in_progress = True
            self.run_button.setEnabled(False)
            if not automatic:
                QApplication.setOverrideCursor(Qt.WaitCursor)
            self._set_status_html(
                '<span style="color:#075f79"><b>{}</b></span>'.format(
                    "Reprocesando automáticamente…" if automatic else "Calculando…"
                )
            )
            dem, dem_error = self._layer_from_path_detailed(
                self.dem_path.text(),
                QgsRasterLayer,
                label="MDT Sector",
            )
            network, network_error = self._layer_from_path_detailed(
                self.network_path.text(),
                QgsVectorLayer,
                QgsWkbTypes.LineGeometry,
                label="Red de drenaje Sector",
            )
            input_errors = [
                error for layer, error in (
                    (dem, dem_error),
                    (network, network_error),
                ) if layer is None
            ]
            if input_errors:
                raise HydraulicComputationError(" ".join(input_errors))
            if not dem.crs().isValid() or not network.crs().isValid():
                raise HydraulicComputationError("El MDT y la red deben tener un sistema de referencia definido.")
            if network.crs().mapUnits() != QgsUnitTypes.DistanceMeters:
                raise HydraulicComputationError(
                    "La red debe estar en un CRS proyectado en metros para calcular sección, pendiente y Manning."
                )
            point = self._resolve_closure_point(network)
            line_geom, chainage, center, geometric_tangent, _geometric_normal = self._nearest_line_part(network, point)
            directed_d8 = bool(self._basin_network and self._normalized_local_path(self.network_path.text())
                               == self._normalized_local_path(self._basin_network))
            flow_tangent, normal, flow_direction_note = self._flow_aligned_orientation(
                dem, network.crs(), line_geom, chainage, geometric_tangent, directed_d8=directed_d8
            )
            flow_azimuth = self._azimuth_deg(flow_tangent)
            section_azimuth = self._azimuth_deg(normal)
            orthogonality = abs(((section_azimuth - flow_azimuth + 180.0) % 360.0) - 180.0)
            orthogonality = min(orthogonality, 360.0 - orthogonality)
            if abs(orthogonality - 90.0) > 1e-7:
                raise HydraulicComputationError("La ST calculada no es perpendicular a la dirección local del flujo.")

            profile, map_points = self._profile(
                dem,
                network.crs(),
                center,
                normal,
                float(self.section_width.value()),
                float(self.sample_spacing.value()),
            )
            if self.manual_slope.isChecked():
                slope = self.slope_ratio.value()
                slope_note = "Pendiente indicada por el usuario."
            else:
                slope, z1, z2, used_reach = self._automatic_slope(
                    dem,
                    network.crs(),
                    line_geom,
                    chainage,
                    float(self.slope_reach.value()),
                )
                slope_note = "Pendiente automática: Δz={:.3f} m en {:.1f} m.".format(abs(z1 - z2), used_reach)

            inverse = self.hydraulic_prediction_mode.currentIndex() == 1
            if inverse:
                results = self._solve_discharge_for_level(
                    profile, float(self.water_level_input.value()), float(self.manning.value()), slope
                )
                discharge = float(results["discharge"])
                prediction_mode = "water_to_q"
                boundary_water_level = float(results["water_level"])
            else:
                discharge = float(self.discharge.value())
                results = self._solve_manning(profile, discharge, float(self.manning.value()), slope)
                prediction_mode = "q_to_water"
                boundary_water_level = None

            if self.calculation_mode.currentIndex() == 1:
                self._run_multiple_calculation(
                    dem, network, line_geom, chainage, geometric_tangent, flow_tangent,
                    flow_direction_note, discharge, boundary_water_level, automatic, directed_d8=directed_d8
                )
                # Ensure the multiple-ST summary knows which hydraulic mode generated Q.
                if self.last_results is not None:
                    self.last_results.setdefault("metadata", {})["prediction_mode"] = prediction_mode
                    self.last_results["metadata"]["discharge"] = discharge
                return

            root = self._hydraulics_output_directory(create=True)
            stamp = time.strftime("%Y%m%d_%H%M%S")
            output_dir = (
                self._automatic_preview_directory(root)
                if automatic else tempfile.mkdtemp(prefix="Seccion_cierre_"+stamp+"_", dir=root)
            )
            metadata = {
                "discharge": discharge,
                "manning": float(self.manning.value()),
                "slope": slope,
                "flow_azimuth": flow_azimuth,
                "section_azimuth": section_azimuth,
                "section_flow_angle": orthogonality,
                "prediction_mode": prediction_mode,
                "input_water_level": float(self.water_level_input.value()) if inverse else None,
                "generated": time.strftime("%d/%m/%Y %H:%M:%S"),
            }
            # Do not remove the previous valid preview before the new calculation
            # has produced a complete dataset.
            paths = self._save_outputs(
                output_dir,
                network.crs(),
                center,
                normal,
                profile,
                results,
                metadata,
            )
            report = None
            if not automatic:
                report = self._write_report(output_dir, profile, results, metadata, paths)
                paths["report"] = report
                # Abrir el HTML antes de cualquier limpieza/estilizado de QGIS.
                self._open_generated_report(report)
            self._style_and_load(self.iface, paths)
            if not automatic and self._usable_drainage_dataset(self.network_path.text()):
                self._show_integrated_drainage_in_qgis(self.network_path.text())
            if automatic:
                self._prune_automatic_preview_directories(root, output_dir)
            self._sync_qgis_water_visibility()
            self._update_drainage_scale_style()
            single_section = {
                "id": "ST0",
                "signed_m": 0.0,
                "longitudinal_m": 0.0,
                "center": center,
                "flow_tangent": flow_tangent,
                "normal": normal,
                "profile": profile,
                "map_points": map_points,
                "result": results,
                "water_map": self._water_map_points(center, normal, profile, results),
            }
            self._set_profile_sections([single_section], network.crs(), initial_id="ST0")
            self._show_metrics(results, metadata)
            self.st_results_table.setRowCount(0)
            self.results_longitudinal_plot.set_sections([])
            self.results_longitudinal_plot.set_jump_event(None)
            self._qgis_flow_path = []
            self._qgis_flow_times = []
            self._clear_qgis_flow_bands()
            self.perspective_3d.set_sections([single_section])
            self.perspective_3d.set_jump_event(None)
            mode_note = (
                "Caudal calculado por Manning para la cota de agua indicada: {:.2f} m³/s.".format(discharge)
                if inverse else
                "Cota de agua calculada por Manning para Q={:.2f} m³/s.".format(discharge)
            )
            self._set_status_html(
                '<span style="color:#176b32"><b>{}</b></span><br>{}<br>{}<br>'
                'El espejo de agua representado corresponde exclusivamente a la sección transversal calculada.'.format(
                    "Actualización automática completada." if automatic else "Cálculo completado.",
                    html.escape(mode_note),
                    html.escape(slope_note + " " + flow_direction_note),
                )
            )
            self.last_results = {"profile": profile, "results": results, "metadata": metadata, "paths": paths, "mode": "single"}
            self._auto_last_error = ""
            if not automatic and report:
                self.iface.messageBar().pushSuccess(
                    "13. Hidráulica",
                    "Sección, Manning, espejo de agua e informe generados correctamente.",
                )
        except Exception as exc:  # pylint: disable=broad-except
            message = str(exc)
            if automatic:
                # Automatic edits are speculative. Keep the last valid layers and
                # report the issue non-modally; a subsequent valid edit retries.
                self._auto_last_error = message
                self._set_status_html(
                    '<span style="color:#7a5600"><b>No se aplicó esta actualización automática.</b></span><br>'
                    '{}<br><span style="color:#555">Se conserva el último resultado válido; corrija el dato y se recalculará solo.</span>'.format(
                        html.escape(message)
                    )
                )
            else:
                self._set_status_html('<span style="color:#a10f20"><b>{}</b></span>'.format(html.escape(message)))
                QMessageBox.critical(self, "13. Hidráulica", message)
        finally:
            if not automatic:
                try:
                    QApplication.restoreOverrideCursor()
                except Exception:
                    pass
            # Restore the same graphical workspace after both automatic and manual
            # updates. This is deliberately done after all plot/table refreshes.
            if active_view_tab is not None and self.view_tabs.indexOf(active_view_tab) >= 0:
                if self.view_tabs.currentWidget() is not active_view_tab:
                    self.view_tabs.setCurrentWidget(active_view_tab)
            self.run_button.setEnabled(True)
            self._run_in_progress = False
            QTimer.singleShot(0, self._resume_pending_auto_recalculation)
