"""MAPA/SIGA statistics and raster tools for the manual study circle."""

from dataclasses import dataclass
from math import isfinite

from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtWidgets import QLabel, QVBoxLayout, QWidget
from qgis.core import QgsCoordinateReferenceSystem, QgsPointXY

from .agroclimate_controller import AgroclimateController
from .agroclimate_info import DESCRIPTIONS
from .agroclimate_widget import _CELLS, _VALUE
from .rational_manual_point import STUDY_RADIUS_M, study_polygon


@dataclass(frozen=True)
class _StudyCircle:
    geometry_wkb: bytes
    crs_wkt: str


class ManualAgroWidget(QWidget):
    """Keep the original table's analysis, map and export tools without an MDT."""

    def __init__(self, parent=None, iface=None):
        super().__init__(parent)
        self.iface = iface
        self._disposed = False
        self._centre = None
        self.setObjectName('HidroCAUMAXManualAgro')
        layout = QVBoxLayout(self)
        layout.setContentsMargins(2, 4, 2, 4)
        self.notice = QLabel(self)
        self.notice.setWordWrap(True)
        self.notice.setTextFormat(Qt.PlainText)
        layout.addWidget(self.notice)
        self.controller = AgroclimateController(self, study_radius_m=STUDY_RADIUS_M)
        self.widget = table = self.controller.widget
        table.table.horizontalHeaderItem(_VALUE).setText('Valor en\ncírculo')
        table.table.horizontalHeaderItem(_CELLS).setToolTip(
            'Celdas válidas que intersectan el círculo de estudio.')
        table.buffer_check.setToolTip(
            'Mostrar también la franja exterior en el mapa. La tabla y la exportación '
            'se limitan al círculo de estudio.')
        table.set_descriptions({key: value.replace('de la cuenca', 'del círculo de estudio')
                                for key, value in DESCRIPTIONS.items()})
        layout.addWidget(table, 1)
        self.update_result(None, None)

    def update_result(self, result, context):
        # The MAPA rasters depend only on location. Never substitute the basin
        # area or query the terrain when the rational inputs change.
        if self._disposed:
            return
        x, y = getattr(context, 'x', None), getattr(context, 'y', None)
        if x is None or y is None or not isfinite(x) or not isfinite(y):
            self._centre = None
            self.controller.clear()
            self.widget.setEnabled(False)
            self.notice.setText('Pulsa «Seleccionar en mapa» en el Método racional para consultar '
                                'las variables agroclimáticas del MAPA.')
            return
        if (x, y) == self._centre:
            return
        self._centre = (x, y)
        polygon = study_polygon(QgsPointXY(x, y))
        area = _StudyCircle(bytes(polygon.asWkb()), QgsCoordinateReferenceSystem('EPSG:25830').toWkt())
        self.widget.setEnabled(True)
        self.notice.setText(f'MAPA · Círculo de estudio de {STUDY_RADIUS_M:g} m de radio. '
                            'Los resultados describen el entorno del punto y no modifican el área '
                            'introducida ni el caudal.')
        self.controller.set_analysis(area)

    def enter(self):
        if not self._disposed:
            self.controller.enter()

    def dispose(self):
        if not self._disposed:
            self._disposed = True
            self.controller.clear()
            self.controller.dispose()
