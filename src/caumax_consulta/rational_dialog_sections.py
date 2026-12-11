"""Compact the native rational form without replacing its controls or signals."""

import math
from qgis.PyQt import sip
from qgis.PyQt.QtCore import QObject, QSize, Qt, QTimer
from qgis.PyQt.QtWidgets import (QBoxLayout, QCheckBox, QComboBox, QGridLayout, QGroupBox,
                               QHBoxLayout, QLabel, QLineEdit, QPushButton, QSizePolicy,
                               QStyle, QStyleOptionGroupBox, QToolButton)

from .native_point_selector import restore_point_selector, style_point_selector


_ATTRIBUTE = '_hidrocaumax_rational_sections'
RIVER_TOGGLE_NAME = 'HidroCAUMAXRiverSearchToggle'

# Texto exclusivo del Método racional; los controles originales no se sustituyen.
_CONTROL_TEXTS = {
    'groupBox_2': 'Periodo de retorno (entre 2 y 500; desplegable o manual)',
    'chkOrdinaryMaxFlood': 'Máxima Crecida Ordinaria (MCO)',
    'labelCorrectedRainfall': 'Precipitación corregida Pd-T · FRA · Ccc (mm)',
    'label_7': 'Tiempo de concentración: Tc (h)',
    'label_12': 'Factor Reductor Área: FRA (adim.)',
    'label_19': 'Umbral de Escorrentía Po (mm)',
    'label_13': 'Intensidad diaria Id-T [mm/h]',
    'label_20': 'Coeficiente corrector Po por Región (𝛽𝑚)',
    'label_11': 'Coeficiente corrector de Po por Periodo de Retorno (FT)',
    'label_21': "Umbral de Escorrentía Corregido Po' (mm)",
    'labelIntensity': 'Intensidad de cálculo I_Tc-T [mm/h]',
}
_VARIABLE_FIELDS = (
    'txtClimateChangeCcc', 'txtComputedRainfall', 'txtArea', 'txtConcentrationTime', 'txtDistance', 'txtHighest',
    'txtLowest', 'txtRainfall', 'txtRainfallCorrection', 'txtCorrectedRainfall',
    'txtIntensityFactor', 'txtI1Id', 'txtIntensity', 'txtCFactor',
    'txtUniformity', 'txtP0', 'txtP0Corrector',
    'txtP0CorrectorReturnPeriod', 'txtCorrectedP0',
)
_WRAPPED_VARIABLE_LABELS = frozenset({
    'labelCorrectedRainfall', 'labelClimateChangeCcc', 'labelComputedRainfall',
    'label_11', 'label_13', 'label_20', 'labelIntensity',
})


class RationalCompactSections(QObject):
    def __init__(self, dialog):
        super().__init__(dialog)
        self.dialog = dialog
        self._disposed = False
        self._river = None
        self._spacers = []
        self._texts = []
        self._label_geometry = []
        self._field_geometry = []
        self._recommended = None
        self._variable_spacing = None
        self._control_sizes = []
        self._label_spans = []
        self._result = None
        self._packed_rows = []
        self._point_style = None
        self._climate_grid_items = None
        self._climate_controls = None
        self._derived_grid_items = None
        self._derived_controls = None
        self._derived_connections = []
        self._derived_timer = None
        self._caption_timer = QTimer(self)
        self._caption_timer.setSingleShot(True)
        self._caption_timer.timeout.connect(self._fit_wrapped_label_heights)
        self.river_toggle = None
        self._rename_controls()
        self._fold_rivers()
        self._compact_variables()
        self._insert_climate_row()
        self._insert_derived_rainfall_row()
        self._compact_variable_columns()
        self._compact_top_controls()
        self._arrange_results()

    def _rename_controls(self):
        for name, desired in _CONTROL_TEXTS.items():
            widget = getattr(self.dialog, name, None)
            if isinstance(widget, QGroupBox):
                original = widget.title()
                if original != desired:
                    self._texts.append((widget, True, original, desired))
                    widget.setTitle(desired)
            elif isinstance(widget, (QLabel, QCheckBox)):
                original = widget.text()
                if original != desired:
                    self._texts.append((widget, False, original, desired))
                    widget.setText(desired)

    def _insert_climate_row(self):
        """One reversible row after Pd-T; only HidroCAUMAX owns these widgets."""
        reference = getattr(self.dialog, 'txtRainfall', None)
        grid = reference.parentWidget().layout() if reference is not None else None
        if not isinstance(grid, QGridLayout):
            return
        index = grid.indexOf(reference)
        if index < 0:
            return
        after = grid.getItemPosition(index)[0] + 1
        row_settings = [(grid.rowMinimumHeight(row), grid.rowStretch(row))
                        for row in range(after, grid.rowCount())]
        self._shift_rows(grid, after, 1)
        for row, (minimum, stretch) in enumerate(row_settings, after + 1):
            grid.setRowMinimumHeight(row, minimum)
            grid.setRowStretch(row, stretch)
        grid.setRowMinimumHeight(after, 0)
        grid.setRowStretch(after, 0)
        label = QLabel('Tasa de Cambio por Cambio Climático: Ccc (%)', reference.parentWidget())
        label.setObjectName('labelClimateChangeCcc')
        field = QLineEdit('0,00', reference.parentWidget())
        field.setObject