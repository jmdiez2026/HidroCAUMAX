"""Temporary, linked hover in the curve and the QGIS map."""

from contextlib import contextmanager
import math
from pathlib import Path

import numpy as np
from osgeo import gdal
from qgis.PyQt import sip
from qgis.PyQt.QtCore import QObject, QTimer
from qgis.PyQt.QtGui import QColor
from qgis.core import (QgsApplication, QgsColorRampShader, QgsProject, QgsRasterLayer,
                       QgsRasterShader, QgsSingleBandPseudoColorRenderer)

from .delineation_cleanup import HYPSOMETRIC_SELECTION_OWNER
from .hypsometric_selection import AltitudePreviewTask
from .hypsometry import HYPSOMETRY_HIGHLIGHT_COLOR
from .map_canvas import preserve_view


def _delete_raster(path):
    if path:
        try:
            Path(path).unlink(missing_ok=True)
        except OSError:
            pass


@contextmanager
def _preview_project():
    project = QgsProject.instance()
    dirty = project.isDirty()
    try:
        yield project
    finally:
        if not dirty:
            project.setDirty(False)


def _highlight_ramp(minimum, maximum, elevation, interval, interval_color=None):
    ramp = QgsColorRampShader(minimum, maximum)
    ramp.setColorRampType(QgsColorRampShader.Discrete)
    item = QgsColorRampShader.ColorRampItem
    transparent = QColor(0, 0, 0, 0)
    color = QColor(HYPSOMETRY_HIGHLIGHT_COLOR)
    items = []
    if interval is not None:
        lower, upper, include_upper = interval
        if interval_color is not None:
            color = interval_color
        # QGIS discrete thresholds include their upper bound. Use the previous
        # representable double at a boundary that must not be included.
        elevation = upper if include_upper else math.nextafter(upper, -math.inf)
        if lower <= elevation:
            items.append(item(math.nextafter(lower, -math.inf), transparent))
        else:
            elevation = None
    if elevation is not None:
        items.append(item(elevation, color))
    items.append(item(math.inf, transparent))
    ramp.setColorRampItemList(items)
    return ramp


class HypsometryHover(QObject):
    def __init__(self, owner):
        super().__init__(owner)
        self.owner = owner
        self.active = False
        self.selection = self.interval = self.station = self.count = None
        self._interval_color = None
        self._source = self._cursor = None
        self._dem = self._task = None
        self._layer_id = self._previous_layer = self._previous_course = self._previous_marker = None
        self._rasters = {}
        self._failed = set()
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(32)
        self._timer.timeout.connect(self._apply)

    def schedule(self, source, cursor):
        if source == 'map' and not self.active:
            return
        if self._source != source:
            self.clear()
        self._source, self._cursor = source, cursor
        if not self._timer.isActive():
            self._timer.start()

    def schedule_interval(self, lower, upper, include_upper, color=None):
        lower, upper = float(lower), float(upper)
        if not (math.isfinite(lower) and math.isfinite(upper) and lower <= upper):
            self.clear('histogram')
            return
        color = QColor(color) if color is not None else QColor()
        if not color.isValid():
            color = QColor(HYPSOMETRY_HIGHLIGHT_COLOR)
        self.schedule('histogram', ((lower, upper, bool(include_upper)), color))

    @property
    def preparing(self):
        return self._task is not None

    def _apply(self):
        owner = self.owner
        if ((self._source == 'map' and not self.active) or self._source is None
                or (self._source in ('curve', 'map') and not owner.isVisible()) or not owner.isEnabled()):
            self.clear()
            return
        if self._source == 'histogram':
            if self._cursor == (self.interval, self._interval_color):
                return
            self.interval, self._interval_color = self._cursor
        elif self._source == 'map':
            if self._dem is None and owner._dem_path:
                try:
                    self._dem = gdal.Open(owner._dem_path, gdal.GA_ReadOnly)
                except RuntimeError:
                    self.clear()
                    return
            sample = owner._map_sample(self._cursor, dataset=self._dem)
            if sample is None:
                self.clear()
                return
            _, selection, _ = sample
        elif self._source in ('viewer', 'qgis'):
            selection = self._cursor
        else:
            data = owner.plot_data()
            if not data['available']:
                self.clear()
                return
            fraction = self._cursor
            selection = float(np.interp(fraction, data['fractions'], data['elevations'])), fraction
        if self._source != 'histogram':
            if selection == self.selection:
                return
            self.selection = selection
            marker = owner._map_selection.marker
            if marker is not None and not sip.isdeleted(marker) and self._previous_marker is None:
                self._previous_marker = marker, marker.isVisible()
                marker.hide()
            self.refresh_course()
        self._prepare()
        self._render()

    def refresh_course(self):
        owner = self.owner
        profile = owner._course_profile
        if profile is not None and profile.analysis is owner.analysis:
            if self._previous_course is None:
                self._previous_course = profile.selected, profile._selected_fraction
            self.station = profile.station_at_elevation(self.selection[0], select=True)

    def _prepare(self):
        owner = self.owner
        is_interval = self.interval is not None
        if (is_interval in self._failed or is_interval in self._rasters
                or self._task is not None or owner._map_selection.canvas is None
                or not owner._dem_path or not owner.analysis.geometry_wkb):
            return
        interval_grid = None
        if is_interval:
            if not owner._d8_path:
                return
            data = owner.plot_data(dimensionless=False)
            floor = data['zmin_m'] if data.get('outlet_reference') else None
            interval_grid = owner.analysis, owner._d8_path, floor
        self._task = task = AltitudePreviewTask(owner._dem_path, owner.analysis.geometry_wkb,
                                                owner.analysis.crs_wkt, self._prepared,
                                                interval_grid=interval_grid)
        if not QgsApplication.taskManager().addTask(task):
            self._prepared(task, False)

    def _prepared(self, task, success):
        if task is not self._task or sip.isdeleted(self):
            _delete_raster(task.path)
            return
        self._task = None
        is_interval = task.interval_grid is not None
        if success:
            self._rasters[is_interval] = task.path, task.sorted_elevations
        else:
            self._failed.add(is_interval)
            _delete_raster(task.path)
        if self.selection is not None or self.interval is not None:
            self._prepare()
            self._render()

    def _render(self):
        selection, interval = self.selection, self.interval
        is_interval = interval is not None
        path, values = self._rasters.get(is_interval, (None, None))
        if path:
            with _preview_project() as project:
                self._paint_layer(project, path)
        if (selection, interval) != (self.selection, self.interval):
            return
        self.count = None
        if values is not None:
            if interval is None:
                self.count = int(values.searchsorted(selection[0], side='right'))
            else:
                lower, upper, includes_upper = interval
                before = values.searchsorted(lower, side='left')
                through = values.searchsorted(upper, side='right' if includes_upper else 'left')
                self.count = int(through - before)
        self.owner._refresh_hover_display()

    def _paint_layer(self, project, path):
        is_interval = self.interval is not None
        layer = project.mapLayer(self._layer_id) if self._layer_id else None
        opening = layer is None
        if opening:
            name = ('HidroCAUMAX · Distribución altitudinal · Franja activa' if is_interval
                    else 'HidroCAUMAX · Vista previa hipsométrica')
            layer = QgsRasterLayer(path, name, 'gdal')
            if not layer.isValid():
                self._failed.add(is_interval)
                self._rasters.pop(is_interval, None)
                _delete_raster(path)
                return
        elevation = self.selection[0] if self.selection is not None else None
        if self.interval is None:
            data = self.owner.plot_data()
            minimum, maximum = data['zmin_m'], data['zmax_m']
        else:
            minimum, maximum, _ = self.interval
        shader = QgsRasterShader(minimum, maximum)
        shader.setRasterShaderFunction(_highlight_ramp(minimum, maximum, elevation, self.interval,
                                                       self._interval_color))
        renderer = QgsSingleBandPseudoColorRenderer(layer.dataProvider(), 1, shader)
        if not is_interval:
            renderer.setOpacity(1. - self.owner.opacity_slider.value() / 100.)
        layer.setRenderer(renderer)
        if opening:
            layer.setCustomProperty(HYPSOMETRIC_SELECTION_OWNER, 'true')
            layer_id = layer.id()
            anchor = (self.owner._contour_layer_id if self.interval is not None
                      else self.owner._point_overlay_anchor())
            if not self.owner._add_map_overlay(layer, below_layer_id=anchor):
                return
            if self.selection is None and self.interval is None:
                from .hypsometry import _remove_map_overlay

                _remove_map_overlay(project, layer_id)
                return
            self._layer_id = layer_id
            self.hide_fixed_layer()
        else:
            layer.triggerRepaint()

    def hide_fixed_layer(self):
        layer = self.owner._selection_layer
        # QGIS may have removed the layer or its group while the preview was running.
        if self._layer_id is None or self.interval is not None or layer is None or sip.isdeleted(layer):
            return
        layer_id = layer.id()
        node = QgsProject.instance().layerTreeRoot().findLayer(layer_id)
        if node is not None and (self._previous_layer is None or self._previous_layer[0] != layer_id):
            self._previous_layer = layer_id, node.itemVisibilityChecked()
            with _preview_project(), preserve_view(self.owner._iface):
                node.setItemVisibilityChecked(False)

    def set_opacity(self, value):
        if self._layer_id:
            layer = QgsProject.instance().mapLayer(self._layer_id)
            if layer is not None:
                layer.renderer().setOpacity(1. - value / 100.)
                layer.triggerRepaint()

    def clear(self, source=None):
        if self._source is None or (source is not None and source != self._source):
            return
        self._timer.stop()
        self._source = self._cursor = None
        if self.selection is None and self.interval is None:
            return
        self.selection = self.interval = self.station = self.count = None
        self._interval_color = None
        if self._layer_id or self._previous_layer is not None:
            from .hypsometry import _remove_map_overlay

            with _preview_project() as project, preserve_view(self.owner._iface):
                if self._layer_id:
                    _remove_map_overlay(project, self._layer_id)
                    self._layer_id = None
                if self._previous_layer is not None:
                    layer_id, visible = self._previous_layer
                    self._previous_layer = None
                    node = project.layerTreeRoot().findLayer(layer_id)
                    if node is not None:
                        node.setItemVisibilityChecked(visible)
        if self._previous_marker is not None:
            marker, visible = self._previous_marker
            self._previous_marker = None
            if not sip.isdeleted(marker):
                marker.setVisible(visible)
        if self._previous_course is not None:
            index, fraction = self._previous_course
            self._previous_course = None
            course = self.owner._course_profile
            if index is None:
                course.clear_selection()
            else:
                course.select(index, fraction=fraction)
        self.owner._refresh_hover_display()

    def reset(self):
        self.active = False
        self.clear()
        task, self._task = self._task, None
        if task is not None:
            task.cancel()
        for path, _ in self._rasters.values():
            _delete_raster(path)
        self._rasters.clear()
        self._dem = None
        self._failed.clear()
