"""Select editable crop cells in the QGIS canvas without changing a layer."""
import math

import numpy as np
from qgis.PyQt import sip
from qgis.PyQt.QtCore import QPoint, QPointF, QRect, Qt, pyqtSignal
from qgis.PyQt.QtGui import QColor, QPolygonF
from qgis.PyQt.QtWidgets import QApplication, QRubberBand
from qgis.core import (Qgis, QgsCoordinateTransform, QgsCsException, QgsGeometry,
                       QgsPointXY, QgsRectangle, QgsWkbTypes)
from qgis.gui import QgsMapTool, QgsRubberBand

from .delineation_cleanup import register_overlay, remove_overlay
from .grid import cell_at_point
from .crop_sketch import SketchLayers, polygon_cell_mask
from .crop_polygon_overlay import CropPolygonOverlay
from .polygon_drawing import PolygonDraft


def _selection_rectangles(mask):
    """Yield top, left, bottom, right pixel edges of merged identical row runs."""
    previous = {}
    previous_row = -1
    for row in map(int, np.flatnonzero(mask.any(axis=1))):
        if row != previous_row + 1:
            for (left, right), top in previous.items():
                yield top, left, previous_row + 1, right
            previous.clear()
        values = mask[row]
        boundaries = np.flatnonzero(np.diff(values, prepend=False, append=False))
        current = {}
        for left, right in boundaries.reshape(-1, 2):
            run = int(left), int(right)
            current[run] = previous.pop(run, row)
        for (left, right), top in previous.items():
            yield top, left, row, right
        previous = current
        previous_row = row
    for (left, right), top in previous.items():
        yield top, left, previous_row + 1, right


class CropMapTool(QgsMapTool):
    """Map selector with the table or dialog as the selection authority."""

    cellsPicked = pyqtSignal(object, bool)
    contextRequested = pyqtSignal(QPoint)
    editRequested = pyqtSignal(QPoint)
    sketchChanged = pyqtSignal(int)
    polygonFinished = pyqtSignal(object)
    message = pyqtSignal(str)

    def __init__(self, canvas, grid, native_crs):
        super().__init__(canvas)
        self._canvas = canvas
        self._native_crs = native_crs
        self._valid = np.asarray(grid.valid, dtype=bool)
        self._grid_transform = grid.transform
        self._draft = PolygonDraft() if getattr(grid, 'kind', '') in ('po', 'po500', 'po_internal') else None
        self._polygons = []
        self._polygon_overlay = self._highlight = None
        self._awaiting_polygon = False
        self._west, self._dx, _, self._north, _, self._dy = grid.transform
        height, width = self._valid.shape
        self._extent = (self._west, self._north + self._dy * height,
                        self._west + self._dx * width, self._north)
        self._selection = np.zeros_like(self._valid)
        self._selection_band = None
        self._drag_band = None
        self._press = None
        self._add_rectangle = False
        self._disposed = False
        self.mode = "rectangle"
        self.suspended = False
        self.sketch = SketchLayers(canvas)
        self._stroke = []
        self._stroke_band = None
        self.previous_tool = None
        self.setCursor(Qt.CrossCursor)
        self.setToolName('HidroCAUMAX · Seleccionar celdas del recorte')
        canvas.destinationCrsChanged.connect(self._render_selection)
        canvas.destinationCrsChanged.connect(self._render_polygons)

    def _coordinate_transform(self):
        settings = self._canvas.mapSettings()
        transform = QgsCoordinateTransform(self._native_crs, settings.destinationCrs(),
                                           settings.transformContext())
        if not transform.isValid():
            raise ValueError('El CRS del mapa o del recorte no es válido.')
        return transform

    def _cell(self, position):
        try:
            point = self._coordinate_transform().transform(
                self.toMapCoordinates(position), Qgis.TransformDirection.Reverse)
            height, width = self._valid.shape
            cell = cell_at_point(point.x(), point.y(), *self._extent, width, height)
        except (ValueError, RuntimeError, QgsCsException):
            return None
        return (cell.row, cell.col) if self._valid[cell.row, cell.col] else None

    def _emit_cell(self, row_col, toggle=False):
        mask = np.zeros_like(self._valid)
        mask[row_col] = True
        self.cellsPicked.emit(mask, toggle)

    def _request_cell_action(self, position, signal):
        cell = self._cell(position)
        if cell is not None:
            if not self._selection[cell]:
                self._emit_cell(cell)
            if not self._disposed:
                signal.emit(QPoint(position))

    def set_mode(self, mode):
        if mode not in ('rectangle','freehand','line','polygon','erase'):
            raise ValueError('Modo de mapa desconocido.')
        self._clear_drag()
        self.mode = mode
        self._render_polygons()
        if mode in ('line','polygon'):
            self.sketch.ensure(mode)
            self.sketchChanged.emit(self.sketch.count())

    def clear_drawings(self):
        self.sketch.clear()
        self.sketchChanged.emit(self.sketch.count())

    @property
    def _polygon_mode(self):
        return self.mode == 'freehand' and self._draft is not None

    @property
    def has_polygon(self):
        return self._draft is not None and bool(self._draft.points)

    def set_polygons(self, rows):
        if self._draft is None:
            return
        self._polygons = list(rows)
        self._draft.set_polygons(self._polygons)
        if not any(row['sequence'] == self._highlight for row in self._polygons):
            self._highlight = None
        self._render_polygons()

    def highlight_polygon(self, sequence, locate=False):
        self._highlight = sequence
        self._render_polygons(locate=locate)

    def set_follow_edge(self, checked):
        if self._draft is not None:
            self._draft.toggle(bool(checked))
            self._render_polygons()

    def _render_polygons(self, preview=(), marker=None, locate=False):
        if self._draft is None or self._disposed or sip.isdeleted(self._canvas):
            return
        active = self._polygon_mode and self.isActive()
        overlay = self._polygon_overlay
        if self._highlight is None and not (active and (self._polygons or self.has_polygon)):
            if overlay is not None and not sip.isdeleted(overlay):
                overlay.hide()
            return
        if overlay is None or sip.isdeleted(overlay):
            self._polygon_overlay = overlay = register_overlay(self._canvas,
                CropPolygonOverlay(self._canvas, self._native_crs, self._grid_transform))
        overlay.render(self._polygons, self._highlight, active, self._draft.points,
                       preview, marker, locate)

    def clear_polygon(self):
        if self._draft is not None:
            self._press = None
            self._awaiting_polygon = False
            self._draft.clear()
            self._render_polygons()

    def complete_polygon(self):
        """Ask the dialog to apply the draft. The tool never selects P₀ cells here."""
        self._press = None
        if not self._polygon_mode or self._awaiting_polygon or self.suspended or self._disposed:
            return
        if len(self._draft.points) < 3:
            self.message.emit('Marca al menos tres vértices para cerrar el polígono.')
            return
        self._awaiting_polygon = True
        self._render_polygons()
        self.polygonFinished.emit(list(self._draft.points))

    def finish_polygon(self, accepted):
        if accepted:
            self.clear_polygon()
        elif self._draft is not None:
            self._awaiting_polygon = False
            self._draft.resume()
            self._render_polygons()

    def _polygon_point(self, pos):
        """Convert the cursor and a ten-screen-pixel radius to crop grid units."""
        try:
            transform = self._coordinate_transform()

            def pixel(position):
                p = transform.transform(self.toMapCoordinates(position), Qgis.TransformDirection.Reverse)
                return (p.x() - self._west) / self._dx, (p.y() - self._north) / self._dy

            point = pixel(pos)
            tolerance = math.dist(point, pixel(pos + QPoint(10, 0)))
            if math.isfinite(tolerance) and tolerance > 0:
                return point, tolerance
        except (ValueError, RuntimeError, QgsCsException):
            pass
        return None, 0.

    def _undo_polygon(self):
        self._press = None
        self._draft.undo()
        self._render_polygons()

    def _polygon_press(self, event):
        if self._awaiting_polygon:
            return
        if event.button() == Qt.RightButton:
            self._undo_polygon()
        elif event.button() == Qt.LeftButton:
            point, tolerance = self._polygon_point(event.pos())
            if point is None:
                return
            if len(self._draft.points) >= 3 and math.dist(point, self._draft.points[0]) <= .6 * tolerance:
                self.complete_polygon()
                return
            self._press = QPoint(event.pos())
            self._draft.append(point, tolerance)
            self._render_polygons()

    def _polygon_move(self, event):
        if self._awaiting_polygon or self._draft.closed:
            return
        dragging = self._press is not None and event.buttons() & Qt.LeftButton
        if not dragging and not self._draft.follow:
            return
        point, tolerance = self._polygon_point(event.pos())
        if point is None:
            return
        if dragging and (event.pos() - self._press).manhattanLength() >= 5:
            self._draft.append(point, tolerance, freehand=True)
            self._press = QPoint(event.pos())
            self._render_polygons()
        elif self._draft.follow:
            path, first, snap, _, closed = self._draft.plan(point, tolerance)
            if closed and path:
                path = path + [path[0]]
            target = snap or (first if self._draft.inside is not None else None)
            self._render_polygons(path, target[1][1] if target else None)

    def _polygon_release(self, event):
        if event.button() != Qt.LeftButton or self._press is None or self._awaiting_polygon:
            return
        if not self._draft.closed and (event.pos() - self._press).manhattanLength() >= 3:
            point, tolerance = self._polygon_point(event.pos())
            if point is not None:
                self._draft.append(point, tolerance)
        self._press = None
        if self._draft.closed:
            self.complete_polygon()
        else:
            self._render_polygons()

    def keyPressEvent(self, event):
        if self._polygon_mode and not self._disposed and not self.suspended and not self._awaiting_polygon:
            if event.key() in (Qt.Key_Enter, Qt.Key_Return):
                self.complete_polygon()
            elif event.key() == Qt.Key_Escape:
                self.clear_polygon()
            elif event.key() == Qt.Key_Backspace:
                self._undo_polygon()
            else:
                return super().keyPressEvent(event)
            event.accept()
            return
        super().keyPressEvent(event)

    def _stroke_point(self, position):
        position = QPoint(position)
        if not self._stroke or self._stroke[-1] != position:
            self._stroke.append(position)

    def _stroke_geometry(self, closed):
        # Densify long screen segments before reprojecting to the native grid.
        points = []
        stroke = self._stroke + ([self._stroke[0]] if closed and self._stroke else [])
        for i, pos in enumerate(stroke):
            if i:
                prev = stroke[i-1]
                steps = max(1, math.ceil((pos-prev).manhattanLength()/8))
                for j in range(1,steps):
                    x = prev.x()+(pos.x()-prev.x())*j/steps
                    y = prev.y()+(pos.y()-prev.y())*j/steps
                    points.append(self._canvas.getCoordinateTransform().toMapCoordinates(round(x),round(y)))
            points.append(self.toMapCoordinates(pos))
        if closed:
            if len(set((p.x(),p.y()) for p in points)) < 3:
                return None
            geom = QgsGeometry.fromPolygonXY([points])
            if not geom.isGeosValid():
                geom = geom.makeValid()
            if geom.type() != QgsWkbTypes.PolygonGeometry or geom.isEmpty() or geom.area() <= 0:
                return None
            return geom
        return QgsGeometry.fromPolylineXY(points) if len(points)>1 else None

    def _render_stroke(self):
        if not self._stroke:
            return
        if self._stroke_band is None:
            self._stroke_band = register_overlay(self._canvas,
                QgsRubberBand(self._canvas,QgsWkbTypes.LineGeometry))
            self._stroke_band.setColor(QColor('#ffe145' if self.mode != 'freehand' else '#00648d'))
            self._stroke_band.setWidth(2)
        points = [self.toMapCoordinates(p) for p in self._stroke]
        if len(points)>1:
            if self.mode in ('freehand','polygon'):
                points.append(points[0])
            self._stroke_band.setToGeometry(QgsGeometry.fromPolylineXY(points), None)

    def _finish_stroke(self, position, ctrl=False):
        self._stroke_point(position)
        try:
            geom = self._stroke_geometry(self.mode != 'line')
            if geom is None:
                self.message.emit('Traza una zona cerrada no degenerada o una línea de varios puntos.')
                return
            if self.mode == 'freehand':
                geom.transform(self._coordinate_transform(), Qgis.TransformDirection.Reverse)
                mask = polygon_cell_mask(geom,
                    (self._west,self._dx,0,self._north,0,self._dy),self._valid)
                if self._add_rectangle or ctrl:
                    mask |= self._selection
                self.cellsPicked.emit(mask,False)
            else:
                self.sketch.add(self.mode,geom)
                self.sketchChanged.emit(self.sketch.count())
        except (ValueError,RuntimeError,OverflowError,QgsCsException) as error:
            self.message.emit(str(error))
        finally:
            self._clear_drag()

    def canvasPressEvent(self, event):
        if self.suspended or self._disposed:
            return
        if self._polygon_mode:
            return self._polygon_press(event)
        if self.mode != 'rectangle':
            if not self._disposed and event.button() == Qt.LeftButton and self.mode != 'erase':
                self._clear_drag()
                self._press = QPoint(event.pos())
                self._add_rectangle = bool(event.modifiers() & Qt.ControlModifier)
                self._stroke_point(event.pos())
            return
        if not self._disposed and event.button() == Qt.LeftButton:
            self._press = QPoint(event.pos())
            self._add_rectangle = bool(event.modifiers() & Qt.ControlModifier)

    def canvasMoveEvent(self, event):
        if self.suspended or self._disposed:
            return
        if self._polygon_mode:
            return self._polygon_move(event)
        if self.mode != 'rectangle':
            if self._press is not None and not self._disposed:
                self._add_rectangle |= bool(event.modifiers() & Qt.ControlModifier)
                self._stroke_point(event.pos())
                self._render_stroke()
            return
        if self._press is None or self._disposed:
            return
        if event.modifiers() & Qt.ControlModifier:
            self._add_rectangle = True
        position = event.pos()
        if not self._is_drag(position) and self._drag_band is None:
            return
        if self._drag_band is None:
            self._drag_band = QRubberBand(QRubberBand.Rectangle, self._canvas.viewport())
            self._drag_band.setAttribute(Qt.WA_TransparentForMouseEvents)
        self._drag_band.setGeometry(QRect(self._press, position).normalized())
        self._drag_band.show()

    def canvasReleaseEvent(self, event):
        if self.suspended:
            return
        if self._disposed:
            return
        if self._polygon_mode:
            return self._polygon_release(event)
        position = event.pos()
        if self.mode != 'rectangle':
            if event.button() == Qt.RightButton:
                self._clear_drag()
                if self.mode == 'freehand':
                    self._request_cell_action(position,self.contextRequested)
            elif event.button() == Qt.LeftButton:
                if self.mode == 'erase':
                    try:
                        if not self.sketch.erase_nearest(self.toMapCoordinates(position)):
                            self.message.emit('No hay ningún dibujo visible cerca del punto.')
                        self.sketchChanged.emit(self.sketch.count())
                    except (ValueError,RuntimeError,QgsCsException) as error:
                        self.message.emit(str(error))
                elif self._press is not None:
                    self._finish_stroke(position, bool(event.modifiers() & Qt.ControlModifier))
            return
        if event.button() == Qt.RightButton:
            self._clear_drag()
            self._request_cell_action(position, self.contextRequested)
        elif event.button() == Qt.LeftButton and self._press is not None:
            rectangle = QRect(self._press, position).normalized() if self._is_drag(position) else None
            ctrl = bool(event.modifiers() & Qt.ControlModifier)
            add = self._add_rectangle or ctrl
            self._clear_drag()
            if rectangle is None:
                cell = self._cell(position)
                if cell is not None:
                    self._emit_cell(cell, toggle=ctrl)
            else:
                mask = self._rectangle_mask(rectangle)
                if mask is not None:
                    if add:
                        mask |= self._selection
                    self.cellsPicked.emit(mask, False)

    def canvasDoubleClickEvent(self, event):
        if self.suspended or self._disposed:
            return
        if self._polygon_mode and event.button() == Qt.LeftButton:
            if self.has_polygon and not self._awaiting_polygon:
                point, tolerance = self._polygon_point(event.pos())
                if point is not None and not self._draft.closed:
                    self._draft.append(point, tolerance)
                self.complete_polygon()
            return
        if self.mode == "rectangle" and not self._disposed and event.button() == Qt.LeftButton:
            self._clear_drag()
            self._request_cell_action(event.pos(), self.editRequested)

    def _is_drag(self, position):
        return (self._press - position).manhattanLength() >= QApplication.startDragDistance()

    def _rectangle_mask(self, rect):
        """Check candidate cell centres against the actual rotated screen rectangle."""
        try:
            transform = self._coordinate_transform()
            to_pixel = self._canvas.getCoordinateTransform()
            corners = [to_pixel.toMapCoordinates(point) for point in
                       (rect.topLeft(), rect.topRight(), rect.bottomRight(), rect.bottomLeft())]
            canvas_bounds = QgsRectangle(min(point.x() for point in corners),
                                         min(point.y() for point in corners),
                                         max(point.x() for point in corners),
                                         max(point.y() for point in corners))
            crop_bounds = transform.transformBoundingBox(canvas_bounds, Qgis.TransformDirection.Reverse)
            height, width = self._valid.shape
            first_col = max(0, math.floor((crop_bounds.xMinimum() - self._west) / self._dx))
            last_col = min(width, math.floor((crop_bounds.xMaximum() - self._west) / self._dx) + 1)
            first_row = max(0, math.floor((crop_bounds.yMaximum() - self._north) / self._dy))
            last_row = min(height, math.floor((crop_bounds.yMinimum() - self._north) / self._dy) + 1)
            mask = np.zeros_like(self._valid)
            if first_row >= last_row or first_col >= last_col:
                return mask
            rows, cols = np.nonzero(self._valid[first_row:last_row, first_col:last_col])
            rows += first_row
            cols += first_col
            screen = to_pixel.transform()
            for start in range(0, len(rows), 16_384):
                subset = slice(start, start + 16_384)
                rr, cc = rows[subset], cols[subset]
                x = self._west + (cc + 0.5) * self._dx
                y = self._north + (rr + 0.5) * self._dy
                if not transform.isShortCircuited():
                    projected = QPolygonF([QPointF(xi, yi) for xi, yi in zip(x, y)])
                    transform.transformPolygon(projected)
                    x = np.fromiter((point.x() for point in projected), dtype=float, count=len(rr))
                    y = np.fromiter((point.y() for point in projected), dtype=float, count=len(rr))
                sx = screen.m11() * x + screen.m21() * y + screen.dx()
                sy = screen.m12() * x + screen.m22() * y + screen.dy()
                inside = ((sx >= rect.left()) & (sx <= rect.right()) &
                          (sy >= rect.top()) & (sy <= rect.bottom()))
                mask[rr[inside], cc[inside]] = True
            return mask
        except (ValueError, OverflowError, RuntimeError, QgsCsException):
            return None

    def set_selection(self, mask):
        """Display a synchronized table/map selection of editable cells."""
        if self._disposed:
            return
        selection = np.asarray(mask, dtype=bool)
        if selection.shape != self._valid.shape:
            raise ValueError('La selección no coincide con la malla del recorte.')
        self._selection = selection & self._valid
        self._render_selection()

    def _render_selection(self):
        canvas = self._canvas
        if self._disposed or sip.isdeleted(canvas):
            return
        self._remove_selection_band()
        canvas_crs = canvas.mapSettings().destinationCrs()
        if not canvas_crs.isValid() or not self._native_crs.isValid() or not np.any(self._selection):
            return
        polygons = []
        for top, left, bottom, right in _selection_rectangles(self._selection):
            xmin, xmax = self._west + self._dx * left, self._west + self._dx * right
            ymin, ymax = self._north + self._dy * bottom, self._north + self._dy * top
            corners = [(xmin, ymax), (xmin, ymin), (xmax, ymin), (xmax, ymax), (xmin, ymax)]
            polygons.append([[QgsPointXY(x, y) for x, y in corners]])
        try:
            geometry = QgsGeometry.fromMultiPolygonXY(polygons)
            if self._native_crs != canvas_crs:
                geometry = geometry.densifyByCount(8)
            self._selection_band = band = register_overlay(
                canvas, QgsRubberBand(canvas, QgsWkbTypes.PolygonGeometry))
            band.setFillColor(QColor(0, 164, 232, 85))
            band.setStrokeColor(QColor('#00648d'))
            band.setWidth(2)
            band.setToGeometry(geometry, self._native_crs)
        except (ValueError, RuntimeError, QgsCsException):
            self._remove_selection_band()

    def _clear_drag(self):
        self._press = None
        self._add_rectangle = False
        self._stroke = []
        stroke, self._stroke_band = self._stroke_band, None
        remove_overlay(stroke)
        band, self._drag_band = self._drag_band, None
        if band is not None and not sip.isdeleted(band):
            band.hide()
            band.deleteLater()

    def _remove_selection_band(self):
        band, self._selection_band = self._selection_band, None
        remove_overlay(band)

    def clear_overlays(self):
        """Clear temporary graphics and the synchronized selection."""
        self._clear_drag()
        self._remove_selection_band()
        self._selection.fill(False)
        if self._draft is not None:
            self._draft.clear()
            self._awaiting_polygon = False
            self._highlight = None
            remove_overlay(self._polygon_overlay)
            self._polygon_overlay = None

    def activate(self):
        super().activate()
        self._render_polygons()

    def deactivate(self):
        self._clear_drag()
        if self._polygon_overlay is not None and not sip.isdeleted(self._polygon_overlay):
            self._polygon_overlay.hide()
        super().deactivate()

    def dispose(self):
        """Release temporary graphics and connections without setting a map tool."""
        if self._disposed:
            return
        self._disposed = True
        self.clear_overlays()
        if not sip.isdeleted(self._canvas):
            try:
                self._canvas.destinationCrsChanged.disconnect(self._render_selection)
                self._canvas.destinationCrsChanged.disconnect(self._render_polygons)
            except (TypeError, RuntimeError):
                pass
