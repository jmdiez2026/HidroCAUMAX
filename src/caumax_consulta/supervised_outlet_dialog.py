"""Review a D8 proposal on the GUI thread after the terrain worker has stopped."""
import math

from qgis.core import (QgsCoordinateReferenceSystem, QgsGeometry, QgsPointXY,
                       QgsRectangle, QgsWkbTypes)
from qgis.gui import QgsMapCanvas, QgsMapToolPan, QgsRubberBand, QgsVertexMarker
from qgis.PyQt.QtGui import QColor
from qgis.PyQt.QtWidgets import (QComboBox, QDialog, QHBoxLayout, QLabel,
                                 QPushButton, QVBoxLayout)


class OutletReviewDialog(QDialog):
    def __init__(self, network, parent):
        super().__init__(parent)
        self.network = network
        self.setWindowTitle(f'HidroCAUMAX · Revisar cierre · MDT {network.step:g} m')
        self.resize(800, 600)
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel('Cruz roja · Punto de partida      Línea azul · Red D8      '
                                'Círculo naranja · Cierre propuesto', self))
        self.canvas = QgsMapCanvas(self)
        self.canvas.setCanvasColor(QColor('#edf4f7'))
        self.canvas.setDestinationCrs(QgsCoordinateReferenceSystem.fromWkt(network.wkt))
        source = getattr(parent, 'canvas', None) or parent.iface.mapCanvas()
        self.canvas.setLayers(source.layers())
        layout.addWidget(self.canvas, 1)
        self.pan = QgsMapToolPan(self.canvas)
        self.canvas.setMapTool(self.pan)
        self.streams = QgsRubberBand(self.canvas, QgsWkbTypes.LineGeometry)
        self.streams.setColor(QColor('#0064b1'))
        self.streams.setWidth(3)
        lines = [[QgsPointXY(*a), QgsPointXY(*b)] for a, b in network.downstream.items()]
        self.streams.setToGeometry(QgsGeometry.fromMultiPolylineXY(lines), None)
        self.start = self.marker('#b21b29', QgsVertexMarker.ICON_CROSS, 15)
        self.start.setCenter(QgsPointXY(*network.original))
        self.marker_outlet = self.marker('#ef7000', QgsVertexMarker.ICON_CIRCLE, 19)
        self.info = QLabel(self)
        self.info.setWordWrap(True)
        layout.addWidget(self.info)
        row = QHBoxLayout()
        layout.addLayout(row)
        self.branch = QComboBox(self)
        row.addWidget(self.branch)
        self.up = QPushButton('Aguas arriba', self)
        self.down = QPushButton('Aguas abajo', self)
        self.reset = QPushButton('Volver a la propuesta', self)
        self.confirm = QPushButton('Aceptar cierre', self)
        cancel = QPushButton('Cancelar', self)
        for button in (self.up, self.down, self.reset, cancel, self.confirm):
            button.setAutoDefault(False)
            row.addWidget(button)
        self.up.clicked.connect(lambda: self.move_to(self.branch.currentData()))
        self.down.clicked.connect(lambda: self.move_to(network.downstream[self.point]))
        self.reset.clicked.connect(lambda: self.move_to(network.proposed))
        self.confirm.clicked.connect(self.accept)
        cancel.clicked.connect(self.reject)
        self.move_to(network.proposed)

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
        self.marker_outlet.setCenter(QgsPointXY(*point))
        self.branch.clear()
        for p in net.upstream(point):
            dx, dy = p[0]-point[0], p[1]-point[1]
            direction = ('N' if dy > 0 else 'S' if dy < 0 else '') + (
                'E' if dx > 0 else 'O' if dx < 0 else '')
            self.branch.addItem(f'{direction} · {net.areas[p]/1e6:.4f} km²', p)
        self.branch.setVisible(self.branch.count() > 1)
        self.up.setEnabled(self.branch.count() > 0)
        self.down.setEnabled(point in net.downstream)
        self.confirm.setEnabled(net.valid(point))
        area = net.areas[point]
        text = (f'Desplazamiento {math.dist(net.original, point):.1f} m · '
                f'Aportación estimada {area/1e6:.4f} km² · {round(area/net.step**2)} celdas')
        if net.previous_area:
            text += f' · Referencia {net.previous_area/1e6:.4f} km²'
        if not net.valid(point):
            text += '\nCambio de área excesivo. Revisa el ramal o cancela y elige otro punto.'
        self.info.setText(text)
        box = QgsRectangle(QgsPointXY(*net.original), QgsPointXY(*point))
        box.grow(max(40., 5*net.step))
        self.canvas.setExtent(box)
        self.canvas.refresh()


def choose_outlet(network, parent):
    dialog = OutletReviewDialog(network, parent)
    try:
        return dialog.point if dialog.exec_() == QDialog.Accepted else None
    finally:
        dialog.canvas.setLayers([])
        dialog.deleteLater()
