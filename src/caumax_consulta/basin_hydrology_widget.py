"""Display automatic basin-mean P0 and daily-rainfall spatial quantiles.

The controller computes statistics in background after the basin is resolved.
This widget owns portable presentation state, tied to the actual basin geometry,
and the screen/PDF interpolation of its six spatially averaged quantiles.
"""
import copy
import hashlib
import json
import math
from pathlib import Path, PureWindowsPath
import re

from qgis.PyQt.QtCore import QBuffer, QEvent, QIODevice, QPointF, QRect, QRectF, QSize, QSignalBlocker, Qt, pyqtSignal, QTimer
from qgis.PyQt.QtGui import QColor, QFont, QIcon, QImage, QPainter, QPen, QPolygonF, QTextDocument
from qgis.PyQt.QtWidgets import (
    QBoxLayout, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFormLayout,
    QGridLayout, QGroupBox, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMenu,
    QPushButton, QScrollArea, QSizePolicy, QStyle, QStyleOptionComboBox, QTableWidget, QTableWidgetItem,
    QVBoxLayout, QWidget,
)

from .chart_export import ChartExport
from .chart_workbook import Chart, Series
from .clc2000_widget import Clc2000Widget
from .igme_hydrogeology_widget import IgmeHydrogeologyWidget
from .flow_quantiles import CompactTableHeader, PERIODS, estimate_flow as _estimate_precipitation
from .flow_quantiles import estimate_period as _estimate_period


METHOD = 'piecewise_linear_p_log_t'
_NOT_GIVEN = object()
_REL_TOL, _ABS_TOL = 1e-7, 1e-5
_RESULT_KEYS = {'source_path', 'mean_mm', 'basin_area_m2', 'covered_area_m2',
                'valid_area_m2', 'coverage_fraction', 'valid_fraction',
                'pixel_count', 'status', 'notes'}
_STATE_KEYS = {'version', 'basin_fingerprint', 'basin_area_m2', 'p0_result',
               'rainfall_results', 'input_period', 'input_precipitation',
               'extrapolate', 'method'}


def _number(value):
    return f'{value:.2f}'.rstrip('0').rstrip('.').replace('.', ',')


def _scale_number(value):
    return repr(float(value)).removesuffix('.0').replace('.', ',')


def choose_fixed_clip_scale(parent, kind, current_range):
    """Ask for a physical millimetre interval without rounding entered limits."""
    label = {'po': 'P₀', 'pd': 'Pd-T'}[kind]
    dialog = QDialog(parent)
    dialog.setWindowTitle(f'Escala fija de {label}')
    layout = QFormLayout(dialog)
    explanation = QLabel('Usa el mismo intervalo de colores para comparar recortes de ' + label + '.', dialog)
    explanation.setWordWrap(True)
    layout.addRow(explanation)
    low_field, high_field = QLineEdit(dialog), QLineEdit(dialog)
    low_field.setObjectName('HidroCAUMAXClipScaleMinimum')
    high_field.setObjectName('HidroCAUMAXClipScaleMaximum')
    for field in (low_field, high_field):
        field.setMaxLength(40)
    if current_range is not None:
        low_field.setText(_scale_number(current_range[0]))
        high_field.setText(_scale_number(current_range[1]))
    layout.addRow('Mínimo (mm)', low_field)
    layout.addRow('Máximo (mm)', high_field)
    message = QLabel('Introduce valores no negativos con un máximo mayor que el mínimo.', dialog)
    message.setWordWrap(True)
    layout.addRow(message)
    buttons = QDialogButtonBox(QDialogButtonBox.Apply | QDialogButtonBox.Cancel, dialog)
    apply = buttons.button(QDialogButtonBox.Apply)
    apply.setText('Aplicar')
    apply.setDefault(True)
    apply.clicked.connect(dialog.accept)
    buttons.button(QDialogButtonBox.Cancel).setText('Cancelar')
    buttons.rejected.connect(dialog.reject)
    layout.addRow(buttons)

    def limits():
        texts = [field.text().strip() for field in (low_field, high_field)]
        if not all(re.fullmatch(r'[+-]?(?:[0-9]+(?:[.,][0-9]*)?|[.,][0-9]+)(?:[eE][+-]?[0-9]+)?',
                                text) for text in texts):
            return None
        low, high = (float(text.replace(',', '.')) for text in texts)
        return (low, high) if math.isfinite(high) and 0 <= low < high else None

    def sync():
        valid = limits() is not None
        message.setVisible(not valid)
        apply.setEnabled(valid)

    low_field.textChanged.connect(sync)
    high_field.textChanged.connect(sync)
    sync()
    try:
        return limits() if dialog.exec_() == QDialog.Accepted else None
    finally:
        dialog.deleteLater()


def _years(value):
    return f'{value:.0f}'


def _tick_number(value):
    # Compact plot ticks keep the axis label clear; stored/table precision stays intact.
    return f'{value:.2f}'.rstrip('0').rstrip('.').replace('.', ',')


def _finite(value, minimum=0, strict=False):
    if isinstance(value, bool):
        raise ValueError('Se esperaba un número finito.')
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError) as error:
        raise ValueError('Se esperaba un número finito.') from error
    if not math.isfinite(number) or (number <= minimum if strict else number < minimum):
        raise ValueError('Valor fuera del intervalo admisible.')
    return number


def _fingerprint(