"""Add basin access and verified PDF opening to CAUMAX's own flow dialog.

CAUMAX functions, globals, and installed files are never modified. Only the
original report slot on each observed dialog is temporarily replaced, with
an equivalent function using a private globals dictionary for that call.
"""
from dataclasses import dataclass
import functools
import math
import os
from pathlib import Path
import sys
import types
from typing import Optional, Union

from osgeo import gdal, osr
from qgis.PyQt.QtCore import QObject, QEvent, QSize, QTimer, Qt, QUrl
from qgis.PyQt.QtGui import QDesktopServices, QFont, QFontInfo, QIcon, QImage, QPixmap
from qgis.PyQt.QtWidgets import (
    QApplication, QBoxLayout, QComboBox, QDialog, QGridLayout, QHBoxLayout,
    QLabel, QLineEdit, QPushButton, QSizePolicy,
)
from qgis.core import (
    Qgis, QgsCoordinateReferenceSystem, QgsMessageLog, QgsRasterLayer,
)

from .grid import cell_at_point
from .native_point_selector import restore_point_selector, style_point_selector
from .native_dialog_resize import SNZI_FOOTER_HEIGHT


BUTTON_NAME = 'btnCuencaHidrograficaAuxiliar'
_FOOTER_HEIGHT_SCALE = 1.10
_BLUE_BUTTON_HEIGHT_SCALE = 1.20
LOGO_PATH = Path(__file__).resolve().parent / 'assets' / 'gea_uva.png'
ANALYSIS_BUTTON_COLORS = '''
QPushButton { background-color: #174A79; color: #FFFFFF; }
QPushButton:hover { background-color: #205989; }
QPushButton:pressed { background-color: #11395F; }
QPushButton:disabled { background-color: #405D79; color: #DFE8F0; }
'''
BASIN_ANALYSIS_ACCENT = '''
QPushButton:enabled { color: #00E5FF; border-color: #00E5FF; }
QPushButton:enabled:hover { border-color: #9AF7FF; }
QPushButton:enabled:pressed { border-color: #00BCD4; }
QPushButton:enabled:focus { border-color: #C4FBFF; }
QPushButton:disabled { color: #86CFD8; border-color: #6DABB8; }
'''
BUTTON_STYLE = '''
QPushButton { border: 1px solid #12395F; border-radius: 3px; padding: 0px 9px; }
''' + ANALYSIS_BUTTON_COLORS + BASIN_ANALYSIS_ACCENT


def _gea_state_icon(logo):
    """Provide an explicitly muted, translucent icon for disabled buttons."""
    icon = QIcon()
    icon.addPixmap(logo, QIcon.Normal, QIcon.Off)
    image = logo.toImage().convertToFormat(QImage.Format_ARGB32)
    for y in range(image.height()):
        for x in range(image.width()):
            color = image.pixelColor(x, y)
            if color.alpha() == 0:
                continue
            luminance = round(0.2126 * color.red() + 0.7152 * color.green()
                              + 0.0722 * color.blue())
            # Cool grey with reduced contrast and opacity, preserving the logo.
            shade = round(0.40 * luminance + 0.60 * 190)
            color.setRed(max(0, min(255, shade - 5)))
            color.setGreen(max(0, min(255, shade)))
            color.setBlue(max(0, min(255, shade + 7)))
            color.setAlpha(round(color.alpha() * 0.57))
            image.setPixelColor(x, y, color)
    icon.addPixmap(QPixmap.fromImage(image), QIcon.Disabled, QIcon.Off)
    return icon


def _set_gea_icon(button):
    """Add the existing GEA image without replacing a native button or its slots."""
    logo = QPixmap(str(LOGO_PATH))
    if logo.isNull():
        return
    height = max(1, min(button.fontMetrics().height(), button.sizeHint().height() - 4))
    button.setIcon(_gea_state_icon(logo))
    button.setIconSize(QSize(max(1, round(height * logo.width() / logo.height())), height))


class _LogoBasinButton(QPushButton):
    """Keep the existing label and logo proportions in the taller footer."""
    SCALE = 1.10
    HEIGHT_SCALE = 1.10

    def __init__(self, text, parent=None):
        self._reference_button = None
        self._reference_height = 0
        self._logo = QPixmap()
        super().__init__(text, parent)
        self.setProperty(SNZI_FOOTER_HEIGHT, True)

    def match_reference_button(self, button, height):
        self._reference_button = button
        self._reference_height = height
        button.installEventFilter(self)
        self._update_relative_size()

    def _update_relative_size(self):
        try:
            if self._reference_button is None:
                return
            font = QFont(self._reference_button.font())
            points = font.pointSizeF()
            if points <= 0:
                points = QFontInfo(font).pointSizeF()
            font.setPointSizeF(points * self.SCALE)
            self.setFont(font)
            original_height = max(1, round(self._reference_height * self.SCALE))
            existing_height = round(round(original_height * self.HEIGHT_SCALE) * _FOOTER_HEIGHT_SCALE)
            self.setFixedHeight(max(1, round(existing_height * _BLUE_BUTTON_HEIGHT_SCALE)))
            if not self._logo.isNull():
                height = max(1, min(self.fontMetrics().height(), original_height - 4))
                width = max(1, round(height * self._logo.width() / self._logo.height()))
                self.setIconSize(QSize(width, height))
            # Native Qt painting keep