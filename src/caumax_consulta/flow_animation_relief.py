"""Perspective view of the sampled MDT under the animated D8 trajectories."""

import math

import numpy as np

from qgis.PyQt.QtCore import QLineF, QPointF, Qt, pyqtSignal
from qgis.PyQt.QtGui import QColor, QImage, QLinearGradient, QPainter, QPen, QPolygonF
from qgis.PyQt.QtWidgets import QWidget


_DEFAULT_PALETTE = ('#d4f5ff', '#64dfff', '#30bdd8', '#13a6aa')
_TERRAIN_COLORS = np.asarray(((63, 107, 86), (107, 140, 101), (168, 155, 102),
                              (175, 140, 105), (229, 216, 189)), dtype=float)
_SUN = np.array([-.45, .55, .7])
_SUN /= np.linalg.norm(_SUN)
_MAX_MARKS = 2200
_MAX_ARROWS = 420
_FLOW_OUTLINE = QColor('#19394a')
_LONGEST_ROUTE_COLOR = QColor('#FFEA24')
_LONGEST_ROUTE_OUTLINE = QColor('#17130B')
_INITIAL_VIEW = (-.47, .77, 1.)
_ZOOM_STEP = 1.18
_MIN_ZOOM, _MAX_ZOOM = .55, 4.


def _filled_heights(x, y, elevations, valid):
    """Interpolate particle heights near edges without filling holes in the mesh."""
    heights = elevations.copy()
    good_y, good_x = np.nonzero(valid)
    missing_y, missing_x = np.nonzero(~valid)
    for start in range(0, missing_x.size, 96):
        indexes = slice(start, start + 96)
        rows, cols = missing_y[indexes], missing_x[indexes]
        distances = (x[cols, None] - x[good_x]) ** 2 + (y[rows, None] - y[good_y]) ** 2
        closest = np.argmin(distances, axis=1)
        heights[rows, cols] = heights[good_y[closest], good_x[closest]]
    return heights


def _brackets(axis, points):
    if axis.size == 1:
        zeros = np.zeros(points.shape, dtype=np.intp)
        return zeros, zeros, zeros.astype(float)
    upper = np.searchsorted(axis, points, side='right').clip(1, axis.size - 1)
    lower = upper - 1
    ratio = (points - axis[lower]) / (axis[upper] - axis[lower])
    return lower, upper, ratio.clip(0., 1.)


class FlowAnimationRelief(QWidget):
    """Draw actual MDT elevations as an orbitable, shaded terrain mesh."""

    view_changed = pyqtSignal()

    def __init__(self, terrain, outlet, parent=None):
        super().__init__(parent)
        self.setMinimumSize(320, 220)
        self.setCursor(Qt.OpenHandCursor)
        self.setToolTip('Arrastra para girar el relieve y usa la rueda para acercar o alejar.')
        self.setAccessibleName('Relieve en perspectiva del MDT')
        self._east, self._north, self._elevations = (
            np.asarray(values, dtype=float) for values in terrain
        )
        self._valid = np.isfinite(self._elevations)
        if (self._east.ndim != 1 or self._north.ndim != 1
                or self._elevations.shape != (self._north.size, self._east.size)
                or not self._valid.any()
                or not np.isfinite(self._east).all() or not np.isfinite(self._north).all()
                or not (np.diff(self._east) > 0).all() or not (np.diff(self._north) < 0).all()):
            raise ValueError('No hay una malla de elevaciones válida para mostrar el relieve.')

        self._interpolation = _filled_heights(self._east, self._north, self._elevations, self._valid)
        self._outlet = tuple(outlet)
        valid_z = self._elevations[self._valid]
        low, high = float(valid_z.min()), float(valid_z.max())
        self._altitude_range = low, high
        self._z_span = max(1., high - low)
        self._origin = (float(self._east.mean()), float(self._north.mean()), (low + high) / 2)
        horizontal_span = max(float(np.ptp(self._east)), float(np.ptp(self._north)), 1.)
        self._vertical_scale = min(1.6, horizontal_span * .7 / self._z_span)
        self._camera_distance = horizontal_span * 3
        east, north = np.meshgrid(self._east, self._north)
        self._vertices = self._coordinates(east.ravel(), north.ravel(), self._elevations.ravel())
        self._faces, self._shades = self._make_mesh()
        self._azimuth, self._pitch, self._zoom = _INITIAL_VIEW
        self._cache = None
        self._view_offset = (0., 0.)
        self._view_scale = 1.
        self._drag = None
        self._palette = tuple(QColor(color) for color in _DEFAULT_PALETTE)
        self._arrows_enabled = True
        self._arrow_size = 1.
        self._arrow_width = 1.
        self._arrow_style = 'arrow'
        self._symbol_opacity = 1.
        self._symbol_outline = True
        self.symbol_spacing = 0.
        self._particles = np.empty((0, 3))
        self._headings = None
        self._buckets = np.empty(0, dtype=np.intp)
        self._highlighted_particle = None

    def zoom_in(self):
        self._zoom_by(1.)

    def zoom_out(self):
        self._zoom_by(-1.)

    def reset_view(self):
        if (self._azimuth, self._pitch, self._zoom) != _INITIAL_VIEW:
            self._azimuth, self._pitch, self._zoom = _INITIAL_VIEW
            self._update_view()

    def _zoom_by(self, steps):
        zoom = max(_MIN_ZOOM, min(_MAX_ZOOM, self._zoom * _ZOOM_STEP ** steps))
        if zoom != self._zoom:
            self._zoom = zoom
            self._update_view()

    def _update_view(self):
        self._cache = None
        self.update()
        self.view_changed.emit()

    def _view_bounds(self, projected, width, height):
        low, high = projected.min(axis=0), projected.max(axis=0)
        dx, dy = np.maximum(high - low, 1.)
        scale = self._zoom * min(max(1, width - 48) / dx, max(1, height - 48) / dy)
        return low, high, scale

    def symbol_view(self):
        """Return the projected terrain dimensions in pixels."""
        width, height = self.width(), self.height()
        visible, _ = self._project(self._vertices[self._valid.ravel()])
        low, high, scale = self._view_bounds(visible, width, height)
        dx, dy = np.maximum(high - low, 1.) * scale
        return dx, dy

    def set_palette(self, colors):
        palette = tuple(QColor(color) for color in colors)
        if len(palette) != 4 or not all(color.isValid() for color in palette):
            raise ValueError('La rampa del flujo D8 requiere cuatro colores válidos.')
        self._palette = palette
        self.update()

    def set_direction_arrows(self, enabled):
        self._arrows_enabled = bool(enabled)
        self.update()

    def set_arrow_style(self, size_scale=1.0, width_scale=1.0, style='arrow'):
        size, width = float(size_scale), float(width_scale)
        if not (math.isfinite(size) and size > 0. and math.isfinite(width) and width > 0.):
            raise ValueError('El tamaño y el grosor del flujo D8 deben ser positivos y finitos.')
        if style not in ('arrow', 'dot', 'trail'):
            raise ValueError('Estilo de flujo D8 desconocido.')
        self._arrow_size, self._arrow_width, self._arrow_style = size, width, style
        self.update()

    def set_symbol_visibility(self, opacity=1.0, outline=True):
        opacity = float(opacity)
        if not 0. <= opacity <= 1.:
            raise ValueError('La opacidad del flujo D8 debe estar comprendida entre 0 y 1.')
        self._symbol_opacity, self._symbol_outline = opacity, bool(outline)
        self.update()

    def set_frame(self, x, y, weights, *, dx=None, dy=None, unit_weight=1.):
        x, y, weights = (np.asarray(values, dtype=float) for values in (x, y, weights))
        self._particles = self._coordinates(x, y, self._sample_height(x, y))
        self._buckets = np.searchsorted((2., 4., 8.), weights / max(1., unit_weight), side='right')
        self._headings = None
        if dx is not None and dy is not None:
            east, north = x + np.asarray(dx), y + np.asarray(dy)
            self._headings = self._coordinates(east, north, self._sample_height(east, north))
        self.update()

    def set_highlighted_particle(self, particle):
        """Set the highlighted headwater position and receiver direction in the native CRS."""
        self._highlighted_particle = None
        if particle is not None:
            try:
                x, y, dx, dy = map(float, particle)
            except (TypeError, ValueError):
                pass
            else:
                east, north = np.array([x, x + dx]), np.array([y, y + dy])
                if np.isfinite(east).all() and np.isfinite(north).all():
                    heights = self._sample_height(east, north)
                    self._highlighted_particle = self._coordinates(east, north, heights)
        self.update()

    def _sample_height(self, east, north):
        left, right, X = _brackets(self._east, east)
        top, bottom, Y = _brackets(-self._north, -north)
        grid = self._interpolation
        first = grid[top, left] * (1. - X) + grid[top, right] * X
        second = grid[bottom, left] * (1. - X) + grid[bottom, right] * X
        return first * (1. - Y) + second * Y

    def _coordinates(self, east, north, elevation):
        x, y, z = self._origin
        return np.column_stack((east - x, north - y, (elevation - z) * self._vertical_scale))

    def _make_mesh(self):
        width = self._east.size
        faces = []
        valid = self._valid.ravel()
        for row in range(self._north.size - 1):
            for col in range(width - 1):
                corner = row * width + col
                indexes = (corner, corner + 1, corner + width + 1, corner + width)
                triangle = tuple(i for i in indexes if valid[i])
                if len(triangle) == 3:
                    faces.append(triangle)
                elif len(triangle) == 4:
                    faces.extend(((indexes[0], indexes[1], indexes[2]),
                                  (indexes[0], indexes[2], indexes[3])))
        if not faces:
            return np.empty((0, 3), dtype=np.intp), ()
        faces = np.asarray(faces, dtype=np.intp)
        vertices = self._vertices[faces]
        normals = np.cross(vertices[:, 2] - vertices[:, 0], vertices[:, 1] - vertices[:, 0])
        normals /= np.linalg.norm(normals, axis=1)[:, None]
        light = .55 + np.clip(normals @ _SUN, 0., 1.) * .62
        heights = self._elevations.ravel()[faces].mean(axis=1)
        z = (heights - self._altitude_range[0]) / self._z_span
        ranges = np.linspace(0., 1., len(_TERRAIN_COLORS))
        rgb = np.column_stack([np.interp(z, ranges, _TERRAIN_COLORS[:, index]) for index in range(3)])
        shades = (rgb * light[:, None]).clip(0, 255).astype(int)
        return faces, tuple(QColor(*map(int, color)) for color in shades)

    def _project(self, vertices):
        east, north, z = vertices.T
        cosine, sine = math.cos(self._azimuth), math.sin(self._azimuth)
        across = cosine * east + sine * north
        along = -sine * east + cosine * north
        tilt_cosine, tilt_sine = math.cos(self._pitch), math.sin(self._pitch)
        depth = tilt_cosine * along - tilt_sine * z
        perspective = self._camera_distance / (self._camera_distance + depth)
        height = -tilt_sine * along - tilt_cosine * z
        return np.column_stack((across * perspective, height * perspective)), depth

    def _screen(self, projected):
        return projected * self._view_scale + self._view_offset

    def _draw_terrain(self):
        width, height = self.width(), self.height()
        ratio = self.devicePixelRatioF()
        image = QImage(max(1, round(width * ratio)), max(1, round(height * ratio)),
                       QImage.Format_ARGB32_Premultiplied)
        image.setDevicePixelRatio(ratio)
        image.fill(QColor('#f0f3f5'))
        painter = QPainter(image)
        painter.setRenderHint(QPainter.Antialiasing)
        sky = QLinearGradient(0., 0., 0., height)
        sky.setColorAt(0., QColor('#f9fafb'))
        sky.setColorAt(1., QColor('#dce5eb'))
        painter.fillRect(self.rect(), sky)
        points, depth = self._project(self._vertices)
        visible = points[self._valid.ravel()]
        low, high, self._view_scale = self._view_bounds(visible, width, height)
        self._view_offset = np.asarray((width, height)) / 2 - (low + high) / 2 * self._view_scale
        screen = self._screen(points)
        if self._faces.size:
            face_depths = depth[self._faces].mean(axis=1)
            for index in np.argsort(face_depths)[::-1]:
                color = self._shades[index]
                polygon = QPolygonF([QPointF(*point) for point in screen[self._faces[index]]])
                painter.setPen(QPen(color, .6))
                painter.setBrush(color)
                painter.drawPolygon(polygon)
        else:
            # A one-cell or narrow basin still has visible MDT centres.
            painter.setPen(QPen(QColor('#6f8d70'), 5., Qt.SolidLine, Qt.RoundCap))
            painter.drawPoints(QPolygonF([QPointF(*point) for point in self._screen(visible)]))
        painter.end()
        return image

    def paintEvent(self, event):
        if self._cache is None:
            self._cache = self._draw_terrain()
        painter = QPainter(self)
        painter.drawImage(0, 0, self._cache)
        painter.setRenderHint(QPainter.Antialiasing)
        if self._particles.size and self._symbol_opacity:
            painter.save()
            painter.setOpacity(self._symbol_opacity)
            screen = self._screen(self._project(self._particles)[0])
            indexes = self._visible_marks(screen)
            draw_headings = (self._arrows_enabled and self._headings is not None
                             and self._arrow_style != 'dot')
            if draw_headings and self._arrow_style == 'trail':
                self._draw_headings(painter, screen, indexes)
            self._draw_particles(painter, screen[indexes], self._buckets[indexes])
            if draw_headings and self._arrow_style == 'arrow':
                self._draw_headings(painter, screen, indexes)
            painter.restore()
        self._draw_outlet(painter)
        if self._highlighted_particle is not None and self._symbol_opacity:
            painter.setOpacity(self._symbol_opacity)
            self._draw_highlighted_particle(painter)
        painter.end()

    def _visible_marks(self, screen):
        bounds = np.asarray((self.width() + 10, self.height() + 10))
        indexes = np.flatnonzero(((screen >= -10) & (screen < bounds)).all(axis=1))
        # Keep the strongest mark when several routes share a screen pixel.
        # This reduces paint overdraw without changing the model or its weights.
        indexes = indexes[np.argsort(-self._buckets[indexes], kind='stable')]
        spacing = max(4., self.symbol_spacing)
        coords = np.floor((screen[indexes] + 10) / spacing).astype(np.intp)
        stride = math.ceil((self.width() + 20) / spacing)
        _, unique = np.unique(coords[:, 0] + coords[:, 1] * stride, return_index=True)
        visible = indexes[unique]
        if visible.size > _MAX_MARKS:
            visible = visible[np.linspace(0, visible.size - 1, _MAX_MARKS, dtype=np.intp)]
        return visible

    def _draw_particles(self, painter, screen, buckets):
        size = self._arrow_size if self._arrow_style == 'dot' else 1.
        for bucket, color in enumerate(self._palette):
            points = QPolygonF([QPointF(*point) for point in screen[buckets == bucket]])
            if not points.isEmpty():
                diameter = (3. + bucket) * size
                if self._symbol_outline:
                    outline = diameter + 2. * self._arrow_width
                    painter.setPen(QPen(_FLOW_OUTLINE, outline, Qt.SolidLine, Qt.RoundCap))
                    painter.drawPoints(points)
                painter.setPen(QPen(color, diameter, Qt.SolidLine, Qt.RoundCap))
                painter.drawPoints(points)

    def _draw_headings(self, painter, screen, indexes):
        if indexes.size > _MAX_ARROWS:
            indexes = indexes[np.linspace(0, indexes.size - 1, _MAX_ARROWS, dtype=np.intp)]
        origin = screen[indexes]
        heading = self._screen(self._project(self._headings[indexes])[0]) - origin
        distance = np.hypot(*heading.T)
        moving = distance > .001
        if not moving.any():
            return
        indexes = indexes[moving]
        origin = origin[moving]
        direction = heading[moving] / distance[moving, None]
        for bucket, color in enumerate(self._palette):
            mask = self._buckets[indexes] == bucket
            if not mask.any():
                continue
            if self._arrow_style == 'trail':
                self._draw_trails(painter, origin[mask], direction[mask], bucket, color)
                continue
            self._draw_arrows(painter, origin[mask], direction[mask], bucket, color)

    def _draw_arrows(self, painter, origin, direction, bucket, color, *,
                     magnification=1., outline=_FLOW_OUTLINE):
        axis = direction * (magnification * self._arrow_size)
        start = origin - axis * (3. + bucket)
        tip = origin + axis * (5. + bucket)
        notch = tip - axis * (3. + bucket / 2)
        wing = np.column_stack((-axis[:, 1], axis[:, 0])) * (2. + bucket / 2)
        lines = [QLineF(QPointF(*a), QPointF(*b))
                 for a, b in zip(np.concatenate((start, notch + wing, notch - wing)),
                                 np.tile(tip, (3, 1)))]
        width = magnification * self._arrow_width
        if self._symbol_outline:
            painter.setPen(QPen(outline, 3. * width, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            painter.drawLines(lines)
        painter.setPen(QPen(color, 1.65 * width, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        painter.drawLines(lines)

    def _draw_highlighted_particle(self, painter):
        points = self._screen(self._project(self._highlighted_particle)[0])
        delta = points[1] - points[0]
        distance = math.hypot(*delta)
        if distance > .001:
            self._draw_arrows(painter, points[:1], (delta / distance)[None, :], 0,
                              _LONGEST_ROUTE_COLOR, magnification=2., outline=_LONGEST_ROUTE_OUTLINE)
            return
        point = QPointF(*points[0])
        diameter = 6. * self._arrow_size
        if self._symbol_outline:
            painter.setPen(QPen(_LONGEST_ROUTE_OUTLINE, diameter + 2. * self._arrow_width,
                                Qt.SolidLine, Qt.RoundCap))
            painter.drawPoint(point)
        painter.setPen(QPen(_LONGEST_ROUTE_COLOR, diameter, Qt.SolidLine, Qt.RoundCap))
        painter.drawPoint(point)

    def _draw_trails(self, painter, origin, direction, bucket, color):
        tail = direction * ((10. + 2. * bucket) * self._arrow_size)
        width = (2. + bucket / 2.) * self._arrow_width
        # Fade the short tail in the projected direction immediately behind the particle.
        for start, end, opacity in ((1., .7, .25), (.7, .35, .50), (.35, 0., .80)):
            lines = [QLineF(QPointF(*a), QPointF(*b))
                     for a, b in zip(origin - start * tail, origin - end * tail)]
            if self._symbol_outline:
                outline = QColor(_FLOW_OUTLINE)
                outline.setAlphaF(opacity * .65)
                painter.setPen(QPen(outline, width + self._arrow_width, Qt.SolidLine, Qt.RoundCap))
                painter.drawLines(lines)
            tint = QColor(color)
            tint.setAlphaF(tint.alphaF() * opacity)
            painter.setPen(QPen(tint, width, Qt.SolidLine, Qt.RoundCap))
            painter.drawLines(lines)

    def _draw_outlet(self, painter):
        x = np.asarray((self._outlet[0],))
        y = np.asarray((self._outlet[1],))
        outlet = self._coordinates(x, y, self._sample_height(x, y))
        point = QPointF(*self._screen(self._project(outlet)[0])[0])
        painter.setBrush(Qt.NoBrush)
        painter.setPen(QPen(QColor('white'), 4.))
        painter.drawEllipse(point, 8., 8.)
        painter.setPen(QPen(QColor('#603291'), 2.))
        painter.drawEllipse(point, 8., 8.)

    def resizeEvent(self, event):
        self._cache = None
        super().resizeEvent(event)
        self.view_changed.emit()

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self._drag = event.pos()
            self.setCursor(Qt.ClosedHandCursor)
            event.accept()
        else:
            super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self._drag is None:
            return super().mouseMoveEvent(event)
        change = event.pos() - self._drag
        self._drag = event.pos()
        self._azimuth += change.x() * .012
        self._pitch = max(.26, min(1.42, self._pitch + change.y() * .009))
        self._update_view()
        event.accept()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton and self._drag is not None:
            self._drag = None
            self.setCursor(Qt.OpenHandCursor)
            event.accept()
        else:
            super().mouseReleaseEvent(event)

    def wheelEvent(self, event):
        self._zoom_by(event.angleDelta().y() / 120.)
        event.accept()
