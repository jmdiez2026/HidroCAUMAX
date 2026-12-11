"""Shared basin tools for native CAUMAX raster and rational-method contexts."""
import traceback
import math
from html import escape
from pathlib import Path
from .storage_layout import results_directory
from dataclasses import replace
from copy import deepcopy
from types import SimpleNamespace

from qgis.PyQt.QtCore import Qt, QTimer, QSettings, QEvent, QPoint, QRect, QSize, pyqtSignal
from qgis.PyQt.QtGui import QBrush, QColor, QFont, QFontMetrics, QIcon, QPalette
from qgis.PyQt.QtWidgets import (
    QAbstractItemView, QApplication, QButtonGroup, QCheckBox, QDialog, QDialogButtonBox,
    QComboBox, QDoubleSpinBox, QSpinBox, QFileDialog, QFrame, QGridLayout, QGroupBox, QHBoxLayout, QMessageBox,
    QHeaderView, QLabel, QLayout, QPlainTextEdit, QProgressBar, QPushButton, QSlider,
    QTableWidgetItem, QVBoxLayout, QScrollArea, QSizePolicy, QStyledItemDelegate, QTabWidget, QWidget,
)
from qgis.core import (
    Qgis, QgsApplication, QgsCoordinateReferenceSystem, QgsCoordinateTransform,
    QgsGeometry, QgsMessageLog, QgsPointXY, QgsProject, QgsRasterLayer, QgsTask, QgsWkbTypes,
)
from qgis.gui import QgsRubberBand, QgsVertexMarker

from .parameter_schema import (
    MORPHOLOGY_TABLE_METRICS, format_value,
    interpret_value, interpretation_reference, morphology_table_label, morphology_table_value,
)
from .drainage_threshold import manual_step, recommended_threshold
from .metrics import shape_metrics
from .morphology_table import (InterpretationDelegate, InterpretationHeader, MorphologyTable,
                               compact_parameter_width, fit_morphology_rows)
from .drainage_panel import DrainageControls, DrainageStatusLabel, suggested_drainage_export_filename
from .flow_quantiles import is_rational_query
from .native_decimal import format_decimal
from .resolution_action_style import (
    D8_ACTION_ICON, D8_ACTION_TEXT, D8_RATIONAL_TOOLTIP, style_resolution_action,
)
from .consultation_paths import (
    CONSULTATION_FILTER, consultation_directory, default_consultation_path,
    application_directory, default_application_path,
)


BLUE_BUTTON_STYLE = '''
QPushButton { background-color: #D9F0FF; color: #17374B; border: 1px solid #7EB4D0;
              border-radius: 3px; padding: 6px 14px; min-height: 20px; }
QPushButton:hover { background-color: #C7E8FF; }
QPushButton:pressed { background-color: #B1DDF6; }
QPushButton:disabled { background-color: #EEF6FB; color: #8A9EA8; border-color: #C6DAE5; }
'''


def _available_screen_geometry(window):
    """Use Qt logical coordinates and the anchor's actual monitor work area."""
    try:
        handle = window.windowHandle() if window is not None else None
        screen = handle.screen() if handle is not None else None
        if screen is None and window is not None:
            screen = QApplication.screenAt(window.frameGeometry().center())
        if screen is not None:
            return QRect(screen.availableGeometry())
    except (AttributeError, RuntimeError):
        pass
    return QRect(QApplication.desktop().availableGeometry(window))


def _initial_basin_frame(available, *, source_frame=None, source_client_top=None,
                         fallback_frame=None, minimum_width=380, minimum_frame_height=1):
    """Plan an exterior frame without assuming a title or taskbar height."""
    if source_frame is not None and not source_frame.isEmpty():
        width, right = source_frame.width(), source_frame.right()
        top = source_frame.top() if source_client_top is None else source_client_top
    else:
        target = (fallback_frame.intersected(available)
                  if fallback_frame is not None else QRect(available))
        if target.isEmpty():
            target = QRect(available)
        width = max(minimum_width, round(target.width() * .36))
        right, top = target.right(), target.top()
    width = max(1, min(width, available.width()))
    right = max(available.left() + width - 1, min(right, available.right()))
    minimum_frame_height = max(1, min(minimum_frame_height, available.height()))
    top = max(available.top(), min(top, available.bottom() - minimum_frame_height + 1))
    return QRect(right - width + 1, top, width, available.bottom() - top + 1)


def _rational_morphology_color(key):
    """Mix the existing selection blue with white, keeping text opaque."""
    fraction = {'area_km2': .50, 'tc_h': .50, 'tc_10_85_h': .75}.get(key)
    if fraction is None:
        return None
    base = QColor('#D9F0FF')
    return QColor(*(round(channel + (255 - channel) * fraction)
                    for channel in (base.red(), base.green(), base.blue())))


class _RationalMorphologyColors:
    def initStyleOption(self, option, index):
        super().initStyleOption(option, index)
        color = _rational_morphology_color(MORPHOLOGY_TABLE_METRICS[index.row()].key)
        if color is not None:
            # Selection retains the three intentional row backgrounds. Qt's
            # focus indicator still identifies the current keyboar