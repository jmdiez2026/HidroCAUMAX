"""Review a D8 proposal on the GUI thread after the terrain worker has stopped."""
import math
from pathlib import Path

from qgis.core import (QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsCsException,
                       QgsGeometry, QgsPointXY, QgsProject, QgsRectangle, QgsWkbTypes)
from qgis.gui import QgsMapCanvas, QgsMapToolPan, QgsRubberBand, QgsVertexMarker
from qgis.PyQt.QtCore import QPoint, QSize, Qt, QTimer
from qgis.PyQt.QtGui import QColor
from qgis.PyQt.QtWidgets import (QApplication, QComboBox, QDialog, QHBoxLayout, QLabel,
                                 QPushButton, QVBoxLayout)

from .dialog_edge_resize import install_dialog_edge_resize
from .native_decimal import format_decimal
from .native_dialog_resize import _visible_frame
from .resolution_action_style import style_resolution_action

ICONS = Path(__file__).parent / 'assets' / 'outlet'
REVIEW_FRAME_SIZE = QSize(615, 376)


def _legend_symbol(name, width=16):
    url = (ICONS / f'legend-{name}.svg').as_uri()
    return f'<img src="{url}" width="{width}" height="16" align="middle">'


class OutletReviewDialog(QDialog):
    def __init__(self, network, parent, *, project_map=None, progress_bar=None):
        super().__init__(parent)
        self.network = network
        self.crs = QgsCoordinateReferenceSystem.fromWkt(network.wkt)
        self._owns_canvas = project_map is None
        self._progress_bar = progress_bar
        self._initial_placement_done = False
        self._disposed = False
        self.setWindowTitle(f'HidroCAUMAX · Revisar cierre · MDT {format_decimal(network.step)} m')
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 8)
        key = QLabel(f'Cruz roja {_legend_symbol("start")} · Punto de partida&nbsp;&nbsp;&nbsp;&nbsp;'
                     f'Línea azul {_legend_symbol("streams", 21)} · Red D8&nbsp;&nbsp;&nbsp;&nbsp;'
                     f'Círculo naranja {_legend_symbol("outlet")} · Cierre propuesto', self)
        key.setWordWrap(True)
        layout.addWidget(key)
        if self._owns_canvas:
            self.resize(REVIEW_FRAME_SIZE)
            self.canvas = QgsMapCanvas(self)
            self.canvas.setCanvasColor(QColor('#edf4f7'))
            self.canvas.setDestinationCrs(self.crs)
            source = getattr(parent, 'canvas', None) or parent.iface.mapCanvas()
            self.canvas.setLayers(source.layers())
            layout.addWidget(self.canvas, 1)
            self.pan = QgsMapToolPan(self.canvas)
            self.canvas.setMapTool(self.pan)
        else:
            self.canvas = project_map
            layout.addWidget(QLabel('Revisa la propuesta sobre el mapa principal de QGIS.', self))
        self.streams = QgsRubberBand(self.canvas, QgsWkbTypes.LineGeometry)
        self.streams.setColor(QColor('#0064b1'))
        self.streams.setWidth(3)
        lines = [[QgsPointXY(*a), QgsPointXY(*b)] for a, b in network.downstream.items()]
        self.network_geometry = QgsGeometry.fromMultiPolylineXY(lines)
        self.displacement = QgsRubberBand(self.canvas, QgsWkbTypes.LineGeometry)
        self.displacement.setColor(QColor('#ffeb29'))
        self.displacement.setSecondaryStrokeColor(QColor('#4c3a04'))
        self.displacement.setLineStyle(Qt.DashLine)
        self.displacement.setWidth(4)
        self.start = self.marker('#b21b29', QgsVertexMarker.ICON_CROSS, 15)
        self.marker_outlet = self.marker('#ef7000', QgsVertexMarker.ICON_CIRCLE, 19)
        self.info = QLabel(self)
        if network.previous_area and network.previous_step != network.step:
            self.info.setToolTip('La primera área corresponde al cierre propuesto con el MDT activo. '
                                 'La segunda procede de la delimitación de referencia.')
        layout.addWidget(self.info)
        self.branch = QComboBox(self)
        layout.addWidget(self.branch, 0, Qt.AlignLeft)
        row = QHBoxLayout()
        layout.addLayout(row)
        self.up = QPushButton('Aguas arriba', self)
        self.down = QPushButton('Aguas abajo', self)
        self.reset = QPushButton('Volver a la propuesta', self)
        self.confirm = QPushButton('Aceptar cierre', self)
        cancel = QPushButton('Cancelar', self)
        actions = ((self.up, 'up'), (self.down, 'down'), (self.reset, 'reset'),
                   (self.confirm, 'accept'), (cancel, 'cancel'))
        for button, icon in actions:
            style_resolution_action(button, f'outlet/review-{icon}.svg')
            button.setIconSize(QSize(16, 16))
            button.setAutoDefault(False)
            row.addWidget(button)
        self.confirm.setStyleSheet(
            'QPushButton { background-color: #d7efdb; color: #174e34; border: 1px solid #78ad85; '
            'border-radius: 3px; padding: 2px 6px; } '
            'QPushButton:hover { background-color: #cae8d1; } '
            'QPushButton:pressed { background-color: #b4dbbf; } '
            'QPushButton:focus { border-color: #277346; } '
            'QPushButton:disabled { background-color: #eef1ee; color: #707d73; border-color: #cdd7cf; }')
        action_height = self.confirm.sizeHint().height()
        for button, _ in actions:
            button.ensurePolished()
            button.setFixedHeight(action_height)
        self.up.clicked.connect(lambda: self.move_to(self.branch.currentData()))
        self.down.clicked.connect(lambda: self.move_to(network.downstream[self.point]))
        self.reset.clicked.connect(lambda: self.move_to(network.proposed))
        self.confirm.clicked.connect(self.accept)
        cancel.clicked.connect(self.reject)
        self.point = network.proposed
        self._redraw()
        if self._owns_canvas:
            extent = QgsRectangle(QgsPointXY(*network.original), QgsPointXY(*self.point))
            extent.grow(max(40., 5 * network.step))
            self.canvas.setExtent(extent)
            self.canvas.refresh()
        natural_width = self.sizeHint().width()
        self.info.setWordWrap(True)
        if not self._owns_canvas:
            width = min(natural_width, self.screen().availableGeometry().width() - 24)
            self.resize(width, layout.totalHeightForWidth(width))
            self.canvas.destinationCrsChanged.connect(self._redraw)
        install_dialog_edge_resize(self)
        self.finished.connect(self.dispose)

    def showEvent(self, event):
        super().showEvent(event)
        if not self._initial_placement_done:
            QTimer.singleShot(0, self._place_initial_frame)

    def _place_initial_frame(self):
        """Place the visible frame below the progress bar on its first show."""
        if self._disposed or self._initial_placement_done or not self.isVisible():
            return
        self._initial_placement_done = True
        parent = self.parentWidget() or self
        iface = getattr(parent, 'iface', None)
        owner = (iface.mainWindow() if iface is not None else None) or parent
        right = _visible_frame(owner).right()
        bar = self._progress_bar
        top = (bar.mapToGlobal(QPoint(0, bar.height())).y() if bar is not None and bar.isVisible()
               else parent.mapToGlobal(QPoint()).y())
        screen = QApplication.screenAt(QPoint(right, top)) or self.screen()
        work = screen.availableGeometry()
        top = max(work.top(), top)
        frame = _visible_frame(self)
        decoration = frame.size() - self.size()
        minimum = self.minimumSize() + decoration
        preferred = REVIEW_FRAME_SIZE if self._owns_canvas else frame.size()
        space = QSize(work.width(), max(minimum.height(), work.bottom() + 1 - top))
        size = preferred.boundedTo(space).expandedTo(minimum) - decoration
        self.resize(size)
        frame = _visible_frame(self)
        origin = QPoint(max(work.left(), min(work.right(), right) + 1 - frame.width()),
                        max(work.top(), min(top, work.bottom() + 1 - frame.height())))
        self.move(self.pos() + origin - frame.topLeft())

    def marker(self, color, icon, size):
        marker = QgsVertexMarker(self.canvas)
        marker.setColor(QColor(color))
        marker.setIconType(icon)
        marker.setIconSize(size)
        marker.setPenWidth(3)
        return marker

    def move_to(self, point):
        net = self.network
        self.point = point
        self.branch.clear()
        for p in net.upstream(point):
            dx, dy = p[0]-point[0], p[1]-point[1]
            direction = ('N' if dy > 0 else 'S' if dy < 0 else '') + (
                'E' if dx > 0 else 'O' if dx < 0 else '')
            self.branch.addItem(f'{direction} · {format_decimal(net.areas[p]/1e6, ".4f")} km²', p)
        self.branch.setVisible(self.branch.count() > 1)
        self.up.setEnabled(self.branch.count() > 0)
        self.down.setEnabled(point in net.downstream)
        self.confirm.setEnabled(net.valid(point))
        area = net.areas[point]
        distance = format_decimal(math.dist(net.original, point), '.1f')
        estimated = format_decimal(area/1e6, '.4f')
        text = (f'{_legend_symbol("outlet-on-stream", 19)} Desplazamiento '
                f'{_legend_symbol("displacement", 29)} {distance} m · '
                f'Área MDT{format_decimal(net.step)} {estimated} km² · {round(area/net.step**2)} celdas')
        if net.previous_area and net.previous_step != net.step:
            label = (f'Área MDT{format_decimal(net.previous_step)}'
                     if net.previous_step is not None else 'Área de referencia')
            text += f' · {label} {format_decimal(net.previous_area/1e6, ".4f")} km²'
        if not net.valid(point):
            text += '<br>Cambio de área excesivo. Revisa el ramal o cancela y elige otro punto.'
        self.info.setText(text)
        try:
            transform = self._transform()
            original = transform.transform(QgsPointXY(*net.original))
            outlet = transform.transform(QgsPointXY(*point))
            if original == outlet:
                self.displacement.hide()
            else:
                self.displacement.setToGeometry(QgsGeometry.fromPolylineXY([original, outlet]), None)
                self.displacement.show()
            self.marker_outlet.setCenter(outlet)
            self.marker_outlet.show()
            self.canvas.refresh()
        except QgsCsException:
            self._projection_error()

    def _transform(self):
        return QgsCoordinateTransform(self.crs, self.canvas.mapSettings().destinationCrs(), QgsProject.instance())

    def _redraw(self):
        try:
            transform = self._transform()
            geometry = QgsGeometry(self.network_geometry)
            geometry.transform(transform)
            self.streams.setToGeometry(geometry, None)
            self.start.setCenter(transform.transform(QgsPointXY(*self.network.original)))
            self.streams.show()
            self.start.show()
            self.move_to(self.point)
        except QgsCsException:
            self._projection_error()

    def _projection_error(self):
        for item in (self.streams, self.displacement, self.start, self.marker_outlet):
            item.hide()
        self.confirm.setEnabled(False)
        self.info.setText('No se pudo proyectar la propuesta en el SRC del mapa.')

    def dispose(self, *_):
        if self._disposed:
            return
        self._disposed = True
        if self._owns_canvas:
            self.canvas.setLayers([])
        else:
            self.canvas.destinationCrsChanged.disconnect(self._redraw)
        for item in (self.streams, self.displacement, self.start, self.marker_outlet):
            self.canvas.scene().removeItem(item)


def choose_outlet(network, parent, *, progress_bar=None):
    dialog = OutletReviewDialog(network, parent, progress_bar=progress_bar)
    try:
        return dialog.point if dialog.exec_() == QDialog.Accepted else None
    finally:
        dialog.dispose()
        dialog.deleteLater()
