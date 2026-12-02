"""Show the installed plugin metadata and the verified stable release."""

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
    """Display metadata from the same file that supplies QGIS Complementos."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle('Acerca de HidroCAUMAX')
        self.setObjectName('HidroCAUMAXAbout')
        self.resize(650, 560)

        metadata = _plugin_metadata()
        layout = QVBoxLayout(self)
        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        content = QWidget(scroll)
        body = QVBoxLayout(content)
        body.setContentsMargins(2, 2, 10, 4)
        body.setSpacing(12)
        layout.addWidget(scroll, 1)
        scroll.setWidget(content)

        header = QHBoxLayout()
        if metadata.get('icon'):
            path = Path(__file__).parent / metadata['icon']
            logo = QPixmap(str(path))
            if not logo.isNull():
                icon = QLabel(content)
                icon.setPixmap(logo.scaled(58, 58, Qt.KeepAspectRatio, Qt.SmoothTransformation))
                header.addWidget(icon)
                self.setWindowIcon(QIcon(str(path)))
        self.name_label = _plain_label(metadata.get('name', 'HidroCAUMAX'))
        font = self.name_label.font()
        font.setBold(True)
        font.setPointSizeF(max(16., font.pointSizeF() * 1.5))
        self.name_label.setFont(font)
        header.addWidget(self.name_label, 1)
        body.addLayout(header)

        if metadata.get('description'):
            self.description_label = _plain_label(metadata['description'])
            font = self.description_label.font()
            font.setBold(True)
            self.description_label.setFont(font)
            body.addWidget(self.description_label)

        details = QFormLayout()
        details.setRowWrapPolicy(QFormLayout.WrapLongRows)
        details.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
        self.installed_version_label = _plain_label(metadata.get('version') or 'Sin identificar')
        self.release_version_label = _plain_label('')
        details.addRow('Versión instalada', self.installed_version_label)
        details.addRow('Versión estable en GitHub', self.release_version_label)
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
        tags = [tag.strip() for tag in metadata.get('tags', '').split(',') if tag.strip()]
        if tags:
            details.addRow('Etiquetas', _plain_label(', '.join(tags)))
        body.addLayout(details)

        if metadata.get('about'):
            self.about_label = _plain_label(metadata['about'])
            body.addWidget(self.about_label)

        links = []
        for key, title in (('homepage', 'Página web'), ('tracker', 'Seguimiento de errores'),
                           ('repository', 'Repositorio de código')):
            url = QUrl(metadata.get(key, ''))
            if url.isValid() and url.host() and url.scheme() in ('https', 'http'):
                links.append(_external_link(title, url))
        if links:
            body.addWidget(_links_label(' · '.join(links)))
        body.addStretch()

        footer = QHBoxLayout()
        footer.addStretch()
        close = QPushButton('Cerrar', self)
        close.clicked.connect(self.close)
        footer.addWidget(close)
        layout.addLayout(footer)
        self.set_release_version()

    def set_release_version(self, version=None, *, status='pending'):
        """Accept only the results supplied by the release checker."""
        if status == 'available' and version:
            text = version
        elif status == 'cached' and version:
            text = f'{version} (última comprobada)'
        elif status == 'pending':
            text = 'Consultando…'
        else:
            text = 'Sin confirmar'
        self.release_version_label.setText(text)
