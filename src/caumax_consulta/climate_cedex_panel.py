"""One climate comparison section, linked only to the active rational basin."""
from pathlib import Path
from uuid import uuid4
import json
from osgeo import gdal

from qgis.PyQt.QtCore import QEvent, QSize, Qt, QTimer
from qgis.PyQt.QtGui import QColor, QIcon, QPainter
from qgis.PyQt.QtWidgets import (
    QAbstractItemView, QCheckBox, QDialog, QFileDialog, QGridLayout, QGroupBox,
    QHeaderView, QHBoxLayout, QInputDialog, QLabel, QMessageBox, QPushButton,
    QProgressBar, QSizePolicy, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)
from qgis.core import QgsApplication, QgsCoordinateReferenceSystem, QgsProject, QgsRasterLayer, QgsTask

from .basin_hydrology import basin_fingerprint
from .climate_cedex import SCENARIOS, HORIZONS, period_anchors, resolve_sources, factor_raster, factor_statistics
from .climate_cedex import resolve_complete_sources, complete_factor_statistics, coverage_notice
from .climate_coverage import BASIS, resolve_operational_sources, operational_factor_statistics
from .climate_cedex_style import DEFAULT_RAMP, RAMPS, apply_ccc_style
from .po_clip import (PoClipTask, BUFFER_BAND_PROPERTY, discard_crop_output,
                      export_clipped_raster, publish_clipped_raster, set_buffer_visible)
from .storage_layout import results_directory

OWNER = 'HidroCAUMAX/climate_ccc'
TITLE = 'Efecto del Cambio Climático (CEDEX)'


class _ClimateTableHeader(QHeaderView):
    def paintSection(self, painter, rect, logical_index):
        super().paintSection(painter, rect, logical_index)
        if logical_index == 1:
            painter.fillRect(rect.right() - 2, rect.top(), 3, rect.height(), QColor('#17365D'))


class _ClimateAlternativesTable(QTableWidget):
    """Keep scenario separation visible without adding selectable data rows."""
    scenario_boundaries = ()

    def __init__(self, *args):
        super().__init__(*args)
        self.setHorizontalHeader(_ClimateTableHeader(Qt.Horizontal, self))

    def paintEvent(self, event):
        super().paintEvent(event)
        painter = QPainter(self.viewport())
        for row in self.scenario_boundaries:
            if 0 < row < self.rowCount():
                y = self.rowViewportPosition(row)
                painter.fillRect(0, y - 1, self.viewport().width(), 3, QColor('#17365D'))
        if self.columnCount() > 1:
            x = self.columnViewportPosition(1) + self.columnWidth(1) - 3
            painter.fillRect(x, 0, 3, self.viewport().height(), QColor('#17365D'))
        painter.end()


def _number(value, digits=2):
    return f'{float(value):.{digits}f}'.replace('.', ',')


def _layer_name(record, clipped=False):
    origin = 'CEDEX + estimación' if record.get('estimated_fraction', 0.) > 1e-8 else 'CEDEX'
    return (f"HidroCAUMAX · Ccc {origin} · {record['rcp']} · {record['horizon']} · "
            f"T={record['period']:g}" + (' · Recorte cuenca' if clipped else '')
            + (' · Editado' if clipped and record.get('edited') else ''))


class ClimateAlternativesTask(QgsTask):
    def __init__(self, analysis, period, alternatives, cache, output, callback):
        super().__init__('HidroCAUMAX: alternativas Ccc CEDEX', QgsTask.CanCancel)
        self.analysis, self.period, self.alternatives = analysis, period, tuple(alternatives)
        self.cache, self.output, self.callback = Path(cache), Path(output), callback
        self.fingerprint = basin_fingerprint(analysis)
        self.records = []
        self.generated = []
        self.error = ''

    def run(self):
        try:
            self.cache.mkdir(parents=True, exist_ok=True)
            self.output.mkdir(parents=True, exist_ok=True)
            for i, (rcp, horizon) in enumerate(self.alternatives):
                if self.isCanceled():
                    return False
                record = dict(rcp=rcp, horizon=horizon, period=self.period,
                              fingerprint=self.fingerprint, edited=False)
                path = self.output / ('Ccc_' + uuid4().hex + '.tif')
                try:
                    significant_sources = resolve_sources(None, self.cache, rcp, horizon, self.period,
                                                          cancelled=self.isCanceled)
                    official_sources = resolve_complete_sources(rcp, horizon, self.period, cancelled=self.isCanceled)
                    sources, provenance = resolve_operational_sources(rcp, horizon, self.period, cancelled=self.isCanceled)
                    factor_raster(sources, path, period=self.period, rcp=rcp, horizon=horizon,
                                  cancelled=self.isCanceled, data_basis=BASIS)
                    self.generated.append(path)
                    record.update(operational_factor_statistics(self.analysis, path, significant_sources, official_sources, provenance,
                        period=self.period, rcp=rcp, horizon=horizon, cancelled=self.isCanceled))
                    record.update(path=str(path), sources=[source for source, _ in sour