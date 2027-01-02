"""Name and on-chart controls for the shared morphology viewer."""
import math

from qgis.PyQt.QtGui import QFont
from qgis.PyQt.QtWidgets import QPushButton, QToolButton

MORPHOLOGY_VIEWER_NAME = 'Visor 3D'


class CompactTableToggle(QToolButton):
    """Keep the native width and reduce the previous compact height by 10%."""

    def sizeHint(self):
        size = super().sizeHint()
        previous_height = round(.9 * size.height())
        size.setHeight(round(.9 * previous_height))
        return size

    def minimumSizeHint(self):
        return self.sizeHint()


def chart_pixels(width, compact=False):
    return max(9 if compact else 11, min(18, round(width / 70)))


def chart_control_font(canvas, compact, *, condense=True):
    font = QFont(canvas.font())
    font.setPixelSize(chart_pixels(canvas.width(), compact))
    if condense and canvas.width() < 370:
        font.setStretch(QFont.Condensed)
    return font


def chart_viewer_button(canvas, tooltip):
    button = QPushButton(MORPHOLOGY_VIEWER_NAME, canvas)
    button.setAutoDefault(False)
    button.setEnabled(False)
    button.setStyleSheet('QPushButton { padding: 0px 5px; min-height: 0px; }')
    button.setToolTip(tooltip)
    return button


def place_chart_button(button, chart):
    button.adjustSize()
    button.move(math.floor(chart.right() - button.width() - 3), math.ceil(chart.top()) + 3)
