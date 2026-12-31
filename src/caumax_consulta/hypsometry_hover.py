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
from .hypsometry import HYPSOMETRY_HIGHLIGHT_COLOR, curve_plot_data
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


class HypsometryHover(QObject):
    def __init__(self, owner):
        super().__init__(owner)
        self.owner = owner
        self.active = False
        self.selection = self.station = self.count = None
        self._source = self._cursor = None
        self._dem = self._task = self._path = self._elevations = None
        self._layer_id = self._previous_layer = self._previous_course = self._previous_marker = None
        self._failed = False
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

    @property
    def preparing(self):
        return self._task is not None

    def _apply(self):
        owner = self.owner
        if ((self._source == 'map' and not self.active) or self._source is None
                or not owner.isVisible() or not owner.isEnabled()):
            self.clear()
            return
        if self._source == 'map':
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
        else:
            data = (curve_plot_data(owner.analysis, free_basin=True) if self._source == 'histogram'
                    else owner.plot_data())
            if not data['available']:
                self.clear()
                return
            if self._source == 'histogram':
                elevation = min(data['zmax_m'], max(data['zmin_m'], self._cursor))
                fraction = float(np.interp(elevation, data['elevations'][::-1], data['fractions'][::-1]))
                selection = elevation, fraction
            else:
                fraction = self._cursor
                selection = float(np.interp(fraction, data['fractions'], data['elevations'])), fraction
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
        if (self._failed or self._path or self._task is not None or owner._map_selection.canvas is None
                or not owner._dem_path or not owner.analysis.geometry_wkb):
            return
        self._task = task = AltitudePreviewTask(owner._dem_path, owner.analysis.geometry_wkb,
                                                owner.analysis.crs_wkt, self._prepared)
        if not QgsApplication.taskManager().addTask(task):
            self._prepared(task, False)

    def _prepared(self, task, success):
        if task is not self._task or sip.isdeleted(self):
            _delete_raster(task.path)
            return
        self._task = None
        self._failed = not success
        if not success:
            _delete_raster(task.path)
            if self.selection is not None:
                self.owner._refresh_hover_display()
            return
        self._path, self._elevations = task.path, task.sorted_elevations
        if self.selection is not None:
            self._render()

    def _render(self):
        elevation = self.selection[0]
        if self._path:
            with _preview_project() as project:
                self._paint_layer(project, elevation)
        self.count = (int(self._elevations.searchsorted(elevation, side='right'))
                      if self._elevations is not None else None)
        self.owner._refresh_hover_display()

    def _paint_layer(self, project, elevation):
        layer = project.mapLayer(self._layer_id) if self._layer_id else None
        opening = layer is None
        if opening:
            layer = QgsRasterLayer(self._path, 'HidroCAUMAX · Vista previa hipsométrica', 'gdal')
            if not layer.isValid():
                self._failed = True
                _delete_raster(self._path)
                self._path = self._elevations = None
                return
        data = self.owner.plot_data()
        minimum, maximum = data['zmin_m'], data['zmax_m']
        ramp = QgsColorRampShader(minimum, maximum)
        ramp.setColorRampType(QgsColorRampShader.Discrete)
        ramp.setColorRampItemList([QgsColorRampShader.ColorRampItem(elevation, QColor(HYPSOMETRY_HIGHLIGHT_COLOR)),
                                  QgsColorRampShader.ColorRampItem(math.inf, QColor(0, 0, 0, 0))])
        shader = QgsRasterShader(minimum, maximum)
        shader.setRasterShaderFunction(ramp)
        renderer = QgsSingleBandPseudoColorRenderer(layer.dataProvider(), 1, shader)
        renderer.setOpacity(1. - self.owner.opacity_slider.value() / 100.)
        layer.setRenderer(renderer)
        if opening:
            layer.setCustomProperty(HYPSOMETRIC_SELECTION_OWNER, 'true')
            layer_id = layer.id()
            if not self.owner._add_map_overlay(layer, below_layer_id=self.owner._contour_layer_id):
                return
            if self.selection is None:
                from .hypsometry import _remove_map_overlay

                _remove_map_overlay(project, layer_id)
                return
            self._layer_id = layer_id
            self.hide_fixed_layer()
        else:
            layer.triggerRepaint()

    def hide_fixed_layer(self):
        layer = self.owner._selection_layer
        if self._layer_id is None or layer is None:
            return
        layer_id = layer.id()
        node = QgsProject.instance().layerTreeRoot().findLayer(layer_id)
        if node is not None and (self._previous_layer is None or self._previous_layer[0] != layer_id):
            self._previous_layer = layer_id, node.itemVisibilityChecked()
            with preserve_view(self.owner._iface):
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
        if self.selection is None:
            return
        self.selection = self.station = self.count = None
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
        _delete_raster(self._path)
        self._dem = self._path = self._elevations = None
        self._failed = False
