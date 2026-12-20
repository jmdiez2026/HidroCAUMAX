"""Small multicolour (model A) pictograms for the fire-review controls."""
from pathlib import Path
from qgis.PyQt.QtCore import QSize
from qgis.PyQt.QtGui import QIcon, QPainter, QPixmap
from qgis.PyQt.QtSvg import QSvgRenderer
from qgis.PyQt.QtCore import Qt

_SIZE = QSize(16, 16)
_ASSETS = Path(__file__).parent / 'assets' / 'burn_review'


_ACTIONS = {
    'reset': '<path fill="#ed901d" stroke="#ad5105" d="M2 9l8-7v5h3c6 0 10 5 9 11l-1 3c-1-6-4-9-9-9h-2v5z"/>',
    'open': '<path fill="#ffd367" stroke="#ac690c" d="M2 20V4h8l2 3h8v13Z"/>'
            '<path fill="#fffdf3" stroke="#ba8a3c" d="M5 9h13v9H5z"/>'
            '<path fill="#ffb629" stroke="#b27306" d="M2 20l4-9h17l-4 9Z"/>',
    'save': '<path fill="#2675af" stroke="#13486d" d="M2 2h15l4 4v15H2z"/>'
            '<path fill="#eafbff" d="M6 3h10v6H6zM5 12h12v8H5z"/>'
            '<path fill="#215378" d="M12 4h3v4h-3z"/>'
            '<circle fill="#098345" stroke="white" cx="17.5" cy="17.5" r="6"/>'
            '<path stroke="white" stroke-width="2" d="M14 17.5h7M17.5 14v7"/>',
}


def review_icon(name):
    if name in _ACTIONS:
        svg = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">' + _ACTIONS[name] + '</svg>'
        renderer = QSvgRenderer(svg.encode('ascii'))
        icon = QIcon()
        for size in (16, 24, 32):
            pixmap = QPixmap(size, size)
            pixmap.fill(Qt.transparent)
            painter = QPainter(pixmap)
            renderer.render(painter)
            painter.end()
            icon.addPixmap(pixmap)
        return icon
    return QIcon(str(_ASSETS / (name + '.png')))


def set_review_icon(button, name):
    button.setIcon(review_icon(name))
    button.setIconSize(_SIZE)


def review_item(combo, label, value, name):
    combo.setIconSize(_SIZE)
    combo.addItem(review_icon(name), label, value)
