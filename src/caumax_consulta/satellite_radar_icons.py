"""Institutional marks followed by an icon and the unit of measurement."""
from pathlib import Path

from qgis.PyQt.QtCore import QRect, Qt
from qgis.PyQt.QtGui import QColor, QFont, QIcon, QPainter, QPainterPath, QPen, QPixmap

_ASSETS = Path(__file__).parent / 'assets' / 'rain_radar'


def product_icon(institution, unit):
    canvas = QPixmap(130, 23)
    canvas.fill(Qt.transparent)
    paint = QPainter(canvas)
    paint.setRenderHint(QPainter.Antialiasing)
    paint.setRenderHint(QPainter.SmoothPixmapTransform)
    logo_rect = QRect(0, 1, 78, 21)
    paint.setPen(Qt.NoPen)
    paint.setBrush(QColor('#15476d' if institution == 'eumetnet' else '#ffffff'))
    paint.drawRoundedRect(logo_rect, 3, 3)
    logo = _ASSETS / (institution + ('.png' if institution == 'eumetnet' else '.svg'))
    mark = QIcon(str(logo)).pixmap(72, 18)
    paint.drawPixmap((78 - mark.width()) // 2, (23 - mark.height()) // 2, mark)
    blue = QColor('#145880')
    paint.setBrush(QColor('#e8f4fa'))
    paint.drawRoundedRect(QRect(81, 1, 49, 21), 3, 3)
    paint.setPen(QPen(blue, 1.25, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    paint.setBrush(Qt.NoBrush)
    if unit == 'dBZ':
        paint.drawArc(QRect(85, 5, 15, 13), 35 * 16, 110 * 16)
        paint.drawArc(QRect(88, 8, 9, 8), 35 * 16, 110 * 16)
        paint.drawLine(92, 12, 92, 18)
    elif unit == 'mm/h':
        paint.drawEllipse(QRect(91, 8, 10, 10))
        paint.drawLine(96, 10, 96, 13)
        paint.drawLine(96, 13, 98, 14)
        drop = QPainterPath()
        drop.moveTo(88, 4)
        drop.cubicTo(87, 7, 85, 8, 85, 10)
        drop.cubicTo(85, 14, 91, 14, 91, 10)
        drop.cubicTo(91, 8, 89, 7, 88, 4)
        paint.drawPath(drop)
    else:
        paint.drawRect(QRect(88, 5, 8, 13))
        for y in (8, 11, 14):
            paint.drawLine(89, y, 92, y)
    font = QFont()
    font.setPixelSize(9)
    font.setBold(True)
    paint.setFont(font)
    paint.drawText(QRect(101, 2, 28, 19), Qt.AlignLeft | Qt.AlignVCenter, unit)
    paint.end()
    return QIcon(canvas)
