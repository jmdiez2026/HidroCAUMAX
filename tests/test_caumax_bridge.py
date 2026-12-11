"""Isolated tests for native-dialog attachment and verified PDF opening.

No live QGIS instance, user project or real desktop PDF viewer is used.
"""
from dataclasses import FrozenInstanceError
import importlib
import math
import os
from pathlib import Path
import sys
import tempfile
import types
import unittest
from unittest.mock import patch

import numpy as np
from osgeo import gdal, osr
from qgis.PyQt.QtCore import QCoreApplication, QEvent, QSize
from qgis.PyQt.QtWidgets import (
    QComboBox, QDialog, QGridLayout, QGroupBox, QHBoxLayout, QLabel,
    QLineEdit, QMainWindow, QPushButton, QRadioButton, QVBoxLayout,
)
from qgis.core import QgsApplication, QgsPointXY, QgsRasterLayer
from qgis.PyQt.QtCore import Qt
from qgis.gui import QgsMapCanvas, QgsMapToolEmitPoint

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from caumax_consulta import caumax_bridge as bridge_module


class FileDialogFixture:
    destination = ''

    @staticmethod
    def getSaveFileName(*args, **kwargs):
        return FileDialogFixture.destination, 'PDF (*.pdf)'


class ExporterFixture:
    Success = 0
    status = 0
    contents = b'%PDF-1.7\nbridge fixture\n'
    error = None

    class PdfExportSettings:
        pass

    def __init__(self, layout):
        self.layout = layout

    def exportToPdf(self, path, settings):
        if self.error is not None:
            raise self.error
        if self.contents is not None:
            Path(path).write_bytes(self.contents)
        return self.status


_REPORT_NAMESPACE = {'QFileDialog': FileDialogFixture, 'QgsLayoutExporter': ExporterFixture}
exec('''
def createReport(self):
    filename, _ = QFileDialog.getSaveFileName(self, "Informe", "", "PDF")
    if not filename:
        return "cancelled"
    exporter = QgsLayoutExporter(object())
    exporter.exportToPdf(filename, QgsLayoutExporter.PdfExportSettings())
    self.report_calls.append(filename)
    return "completed"
''', _REPORT_NAMESPACE)


class MaxFlowDialog(QDialog):
    createReport = _REPORT_NAMESPACE['createReport']

    def __init__(self, parent=None):
        super().__init__(parent)
        self.report_calls = []
        self.txtX, self.txtY = QLineEdit(self), QLineEdit(self)
        self.txtX.setObjectName('txtX')
        self.txtY.setObjectName('txtY')
        self.txtResultFlow, self.txtResultReturnPeriod = QLineEdit(self), QLineEdit(self)
        self.btnCalculate, self.btnReport, self.btnClose = (
            QPushButton('Consultar', self), QPushButton('Informe PDF', self), QPushButton('Cerrar', self)
        )
        self.radio2, self.radio5 = QRadioButton('2', self), QRadioButton('5', self)
        self.buttonsAndLayers = {self.radio2: 'FLOW_2', self.radio5: 'FLOW_5'}
        layout = QVBoxLayout(self)
        self.river_group = QGroupBox('Búsqueda de ríos', self)
        river_grid = QGridLayout(self.river_group)
        self.river_name_label = QLabel('Nombre', self.river_group)
        self.river_name_label.setObjectName('label')
        self.comboRiverName = QComboBox(self.river_group)
        self.comboRiverName.setObjectName('comboRiverName')
        self.comboRiverName.addItems(('ABANADES', 'Arroyo de prueba'))
        self.btnZoomToRiverName = QPushButton('Zoom', self.river_group)
        self.btnZoomToRiverName.setObjectName('btnZoomToRiverName')
        for column, widget in enumerate((self.river_name_label, self.comboRiverName,
                                         self.btnZoomToRiverName)):
            river_grid.addWidget(widget, 0, column)
        layout.addWidget(self.river_group)
        for widget in (self.radio2, self.radio5, self.txtResultFlow, self.txtResultReturnPeriod):
            layout.addWidget(widget)
        self.point_group = QGroupBox('Punto de cálculo', self)
        point_grid = QGridLayout(self.point_group)
        self.point_x_label, self.point_y_label = QLabel('X', self.point_group), QLabel('Y', self.point_group)
        self.point_x_label.setObjectName('label_3')
        self.point_y_label.setObjectName('label_4')
        self.btnGetPoint = QPushButton('Seleccionar en mapa', self.point_group)
        self.btnGetPoint.setObjectName('btnGetPoint')
        self.btnGetPoint.setCheckable(True)
        point_grid.addWidget(self.point_x_label, 0, 0)
        point_grid.addWidget(self.txtX, 0, 1)
        point_grid.addWidget(self.point_y_label, 1, 0)
        point_grid.addWidget(self.txtY, 1, 1)
        point_grid.addWidget(self.btnGetPoint, 0, 2, 2, 1)
        layout.addWidget(self.point_group)
        self.buttons_layout = QHBoxLayout()
        for widget in (self.btnCalculate, self.btnReport, self.btnClose):
            self.buttons_layout.addWidget(widget)
        layout.addLayout(self.buttons_layout)
        self.btnReport.clicked.connect(self.createReport)
        for widget in (self.txtX, self.txtY):
            widget.textChanged.connect(lambda: self.btnReport.setEnabled(False))
        for radio in self.buttonsAndLayers:
            radio.toggled