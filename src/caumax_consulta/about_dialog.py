"""Show the public identity and contact information of HidroCAUMAX."""

import configparser
from html import escape
from pathlib import Path

from qgis.PyQt.QtCore import Qt, QUrl
from qgis.PyQt.QtGui import QIcon, QPixmap
from qgis.PyQt.QtWidgets import (
    QDialog, QFormLayout, QFrame, QHBoxLayout, QLabel, QPushButton, QScrollArea,
    QVBoxLayout, QWidget,
)


def _plugin_metadata():
    parser = configparser.ConfigParser(interpolation=None)
    try:
        parser.read(Path(__file__).with_name('metadata.txt'), encoding='utf-8-sig')
    except (OSError, UnicodeError, configparser.Error):
        return {}
    return parser['general'] if parser.has_section('general') else {}


def _plain_label(text):
    label = QLabel()
    label.setTextFormat(Qt.PlainText)
    label.setText(text)
    label.setWordWrap(True)
    label.setTextInteractionFlags(Qt.TextSelectableByMouse)
    return label


def _links_label(html):
    label = QLabel(html)
    label.setTextFormat(Qt.RichText)
    label.setWordWrap(True)
    label.setTextInteractionFlags(Qt.TextBrowserInteraction)
    label.setOpenExternalLinks(True)
    return label


def _external_link(title, url):
    return f'<a href="{escape(url.toString(), quote=True)}">{escape(title)}</a>'


class AboutDialog(QDialog):
    """Show the public name, capabilities and contact in a compact dialog."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle('Acerca de HidroCAUMAX')
        self.setObjectName('HidroCAUMAXAbout')

        metadata = _plugin_metadata()
        plugin_dir = Path(__file__).parent
        layout = QVBoxLayout(self)
        layout.setContentsMargins(9, 8, 9, 8)
        layout.setSpacing(5)
        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        content = QWidget(scroll)
        body = QVBoxLayout(content)
        body.setContentsMargins(2, 2, 5, 2)
        body.setSpacing(8)
        layout.addWidget(scroll, 1)
        scroll.setWidget(content)

        header = QHBoxLayout()
        logo_height = 58
        if metadata.get('icon'):
            path = plugin_dir / metadata['icon']
            logo = QPixmap(str(path))
            if not logo.isNull():
                logo = logo.scaled(58, 58, Qt.KeepAspectRatio, Qt.SmoothTransformation)
                logo_height = logo.height()
                icon = QLabel(content)
                icon.setAccessibleName('HidroCAUMAX')
                icon.setPixmap(logo)
                header.addWidget(icon)
                self.setWindowIcon(QIcon(str(path)))
        self.name_label = _plain_label(metadata.get('name', 'HidroCAUMAX'))
        font = self.name_label.font()
        font.setBold(True)
        font.setPointSizeF(max(16., font.pointSizeF() * 1.5))
        self.name_label.setFont(font)
        header.addWidget(self.name_label, 1)
        body.addLayout(header)

        introduction = (
            'Herramientas complementarias para el plugin oficial CAUMAX v3.0 espaciales y temporales.\n'
            'Consulta de Mapas de Caudales Máximos en régimen Natural del SNCZI (Qci-n).\n'
            'Aplicación del Método Racional Modificado IC-5.2 (Qp-T).'
        )
        capabilities = (
            'Determinación de rásteres de Umbral de escorrentía Po con base en CLC o SIOSE-AR, '
            'junto con grupos hidrológicos HYSOGs o IGME-permeabilidad. '
            'Descarga y comparación de imágenes satelitales: reclasificación automática y supervisada, '
            'delimitación zonas incendiadas, ajuste del umbral de escorrentía. '
            'Hidrograma de Clark y ModClark con base en umbral Po.'
        )
        self.description_label = _plain_label(introduction + '\n\n' + capabilities)
        font = self.description_label.font()
        font.setBold(True)
        self.description_label.setFont(font)
        body.addWidget(self.description_label)

        details = QFormLayout()
        details.setRowWrapPolicy(QFormLayout.WrapLongRows)
        details.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
        author = metadata.get('author', '')
        email = metadata.get('email', '').strip()
        if author or email:
            contact = QUrl('mailto:' + email)
            self.author_label = (
                _links_label(_external_link(author or email, contact))
                if email else _plain_label(author)
            )
            details.addRow('Autor', self.author_label)
        if metadata.get('category'):
            details.addRow('Categoría', _plain_label(metadata['category']))
        body.addLayout(details)
        body.addStretch()

        footer = QHBoxLayout()
        for filename, name in (('acerca_gea.png', 'GEA'), ('acerca_uva.png', 'Universidad de Valladolid')):
            logo = QPixmap(str(plugin_dir / 'assets' / filename))
            if not logo.isNull():
                mark = QLabel(self)
                mark.setAccessibleName(name)
                mark.setPixmap(logo.scaledToHeight(logo_height, Qt.SmoothTransformation))
                footer.addWidget(mark, 0, Qt.AlignBottom)
        footer.addStretch()
        close = QPushButton('Cerrar', self)
        close.clicked.connect(self.close)
        footer.addWidget(close, 0, Qt.AlignBottom)
        layout.addLayout(footer)

        metrics = self.description_label.fontMetrics()
        text_width = max(metrics.horizontalAdvance(line) for line in introduction.splitlines())
        margins = (layout.contentsMargins(), body.contentsMargins())
        width = max(540, text_width + sum(m.left() + m.right() for m in margins) + 4)
        screen = self.screen()
        if screen is not None:
            width = min(width, screen.availableGeometry().width() - 24)
        outer = layout.contentsMargins()
        height = (body.totalHeightForWidth(width - outer.left() - outer.right())
                  + outer.top() + outer.bottom() + layout.spacing() + footer.sizeHint().height())
        if screen is not None:
            height = min(height, screen.availableGeometry().height() - 48)
        self.resize(width, height)
