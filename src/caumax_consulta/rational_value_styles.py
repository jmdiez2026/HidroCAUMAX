"""Reversible presentation of native rational inputs and derived values.

This controller never changes a numerical input, invokes a calculator, or
changes an edit flag. Its reference is supplied only by a native calculation
or by the explicit reference saved with a historical result.
"""

import math
import re

from qgis.PyQt import sip
from qgis.PyQt.QtCore import QEvent, QObject, Qt
from qgis.PyQt.QtWidgets import QLabel, QLineEdit

from .native_decimal import DECIMAL_FIELDS
from .rational_precipitation_link import install_precipitation_link


FINAL_FIELDS = frozenset(('txtArea', 'txtIntensity', 'txtCFactor', 'txtUniformity'))
CORRECTOR_COLOR = '#003366'
RAINFALL_BACKGROUND = '#EAF4FF'
CLIMATE_BACKGROUND = '#ECF8FF'
_ATTRIBUTE = '_hidrocaumax_rational_value_styles'
_LABELS = ('label', 'label_18', 'label_4', 'label_3', 'label_14', 'labelIntensity',
           'label_10', 'label_7', 'labelCorrectedRainfall', 'label_12', 'label_11',
           'label_19', 'labelCFactor', 'label_9', 'label_17', 'label_2', 'labelRainfall',
           'label_20', 'label_21', 'label_8', 'label_13', 'label_5', 'label_6')
_MARK_START = '/* HidroCAUMAX rational values */'
_MARK_END = '/* End HidroCAUMAX rational values */'
_MANAGED = re.compile(re.escape(_MARK_START) + r'.*?' + re.escape(_MARK_END), re.DOTALL)
_UNSET = object()


def rational_style_base(style):
    """Remove only this controller's rule, preserving other owners' styles."""
    return _MANAGED.sub('', str(style)).strip()


def rational_value_weight(widget):
    name = widget.objectName().removeprefix('hidrocaumax_decimal_')
    return 'bold' if name in FINAL_FIELDS else 'normal'


def _number(value):
    try:
        value = float(str(value).replace(',', '.'))
        return value if math.isfinite(value) and value >= 0 else None
    except (TypeError, ValueError, OverflowError):
        return None


class RationalValueStyles(QObject):
    def __init__(self, dialog):
        super().__init__(dialog)
        self.dialog = dialog
        self._records = {}
        self._connections = []
        self._labels = {}
        self._label_formats = {}
        self._precipitation_links = []
        self._syncing = False
        self._disposed = False
        self._native_identity = None
        self._native_p0 = self._native_mean = None
        self._native_periods = {}
        self._saved_period = None
        self.corrected_p0_reference = None
        self.rainfall_reference = None
        self._rainfall_references = {}
        self._discover()
        combo = getattr(dialog, 'comboReturnPeriod', None)
        ordinary = getattr(dialog, 'chkOrdinaryMaxFlood', None)
        for owner, name in ((combo, 'currentTextChanged'), (ordinary, 'toggled')):
            signal = getattr(owner, name, None)
            if signal is not None:
                self._connect(signal, self._period_changed)
        self.sync()

    def _connect(self, signal, slot):
        signal.connect(slot)
        self._connections.append((signal, slot))

    def _discover(self):
        widgets = []
        for name in (*DECIMAL_FIELDS, 'txtClimateChangeCcc'):
            field = getattr(self.dialog, name, None)
            if isinstance(field, QLineEdit):
                widgets.append(field)
                editor = field.findChild(QLineEdit, 'hidrocaumax_decimal_' + name)
                if editor is not None:
                    widgets.append(editor)
        for name in _LABELS:
            label = self.dialog.findChild(QLabel, name)
            if label is not None:
                widgets.append(label)
        for widget in widgets:
            if id(widget) in self._records:
                continue
            self._records[id(widget)] = [widget, rational_style_base(widget.styleSheet()), None]
            widget.installEventFilter(self)
            if isinstance(widget, QLineEdit) and not widget.objectName().startswith('hidrocaumax_decimal_'):
                self._connect(widget.textChanged, self.sync)
            name = widget.objectName()
            if isinstance(widget, QLabel) and name in (
                    'label_13', 'label_17', 'label_20', 'labelRainfall',
                    'label_12', 'label_19', 'label_11', 'label_21'):
                text = widget.text()
                if name == 'labelRainfall':
                    link = install_precipitation_link(widget, getattr(self.dialog, 'txtRainfall', None))
                    self._precipitation_links.append(link)
                    # The link owns its text, including the image height that
                    # follows the native cell. Do not retain a stale HTML copy.
                    continue
                elif name == 'label_13':
                    if not all(isinstance(getattr(self.dialog, field, None), QLineEdit)
                               for field in ('txtIntensityFactor', 'txtCorrectedRainfall')):
                        continue
                    desired = 'Intensidad diaria Id-T [mm/h]'
                else:
     