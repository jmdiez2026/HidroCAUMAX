"""Small multicolour (model A) pictograms for the fire-review controls."""
from pathlib import Path
from qgis.PyQt.QtCore import QSize
from qgis.PyQt.QtGui import QIcon

_SIZE = QSize(16, 16)
_ASSETS = Path(__file__).parent / 'assets' / 'burn_review'


def review_icon(name):
    return QIcon(str(_ASSETS / (name + '.png')))


def set_review_icon(button, name):
    button.setIcon(review_icon(name))
    button.setIconSize(_SIZE)


def review_item(combo, label, value, name):
    combo.setIconSize(_SIZE)
    combo.addItem(review_icon(name), label, value)
