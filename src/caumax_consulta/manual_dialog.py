"""Offline manual dialog; page previews are rendered from the bundled PDF."""
import hashlib
import json
from pathlib import Path

from qgis.PyQt.QtCore import Qt, QUrl, pyqtSignal
from qgis.PyQt.QtGui import QDesktopServices, QPixmap
from qgis.PyQt.QtWidgets import (QComboBox, QDialog, QHBoxLayout, QLabel,
    QMessageBox, QPushButton, QScrollArea, QStyle, QVBoxLayout)

MANUAL_DIR = Path(__file__).resolve().parent/'docs'/'manual'
PDF_NAME = 'Manual_HidroCAUMAX_v1.0.pdf'


class _ManualPage(QLabel):
    link_selected = pyqtSignal(object)

    def __init__(self):
        super().__init__()
        self._links = ()
        self._pressed_link = None
        self.setMouseTracking(True)
        self.setAlignment(Qt.AlignTop | Qt.AlignHCenter)

    def set_links(self, links):
        self._links = links
        self._pressed_link = None
        self.unsetCursor()

    def _link_at(self, point):
        pixmap = self.pixmap()
        if pixmap is None or pixmap.isNull():
            return None
        image = QStyle.alignedRect(
            self.layoutDirection(), self.alignment(), pixmap.size(), self.contentsRect())
        if not image.contains(point):
            return None
        x = (point.x() - image.left()) / image.width()
        y = (point.y() - image.top()) / image.height()
        for link in self._links:
            left, top, right, bottom = link['rect']
            if left <= x <= right and top <= y <= bottom:
                return link
        return None

    def mouseMoveEvent(self, event):
        self.setCursor(Qt.PointingHandCursor if self._link_at(event.pos()) is not None
                       else Qt.ArrowCursor)
        super().mouseMoveEvent(event)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self._pressed_link = self._link_at(event.pos())
            if self._pressed_link is not None:
                event.accept()
                return
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        pressed, self._pressed_link = self._pressed_link, None
        if (event.button() == Qt.LeftButton and pressed is not None
                and self._link_at(event.pos()) is pressed):
            self.link_selected.emit(pressed)
            event.accept()
            return
        super().mouseReleaseEvent(event)


class ManualDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle('HidroCAUMAX v.1.0 · Ayuda y manual de usuario')
        self.setObjectName('HidroCAUMAXManual')
        self.resize(820, 780)
        layout = QVBoxLayout(self)
        controls = QHBoxLayout()
        controls.addWidget(QLabel('Página:'))
        self.pages = QComboBox()
        controls.addWidget(self.pages, 1)
        self.open_pdf = QPushButton('Abrir PDF')
        self.open_pdf.setToolTip('Abrir el manual completo con el lector PDF del equipo.')
        self.open_pdf.clicked.connect(self._open_pdf)
        controls.addWidget(self.open_pdf)
        layout.addLayout(controls)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.page = _ManualPage()
        self.page.link_selected.connect(self._follow_link)
        self.scroll.setWidget(self.page)
        layout.addWidget(self.scroll, 1)
        close = QPushButton('Cerrar')
        close.clicked.connect(self.close)
        bottom = QHBoxLayout(); bottom.addStretch(); bottom.addWidget(close)
        layout.addLayout(bottom)
        self._pixmap = QPixmap()
        try:
            self._document = json.loads((MANUAL_DIR/'pages.json').read_text(encoding='utf-8'))
            if hashlib.sha256((MANUAL_DIR/PDF_NAME).read_bytes()).hexdigest() != self._document['pdf_sha256']:
                raise ValueError('El PDF no coincide con las páginas del manual.')
            for number, title in enumerate(self._document['titles'], 1):
                self.pages.addItem(f'{number} · {title}')
            self.pages.currentIndexChanged.connect(self._show_page)
            self._show_page(0)
        except (OSError, ValueError, KeyError) as error:
            self.page.setText('No se ha podido abrir el manual incluido. ' + str(error))
            self.pages.setEnabled(False)
            self.open_pdf.setEnabled(False)

    def _show_page(self, index):
        links = self._document.get('links', [])
        self.page.set_links(links[index] if 0 <= index < len(links) else ())
        self._pixmap = QPixmap(str(MANUAL_DIR/f'page-{index+1:02d}.png'))
        if self._pixmap.isNull():
            self.page.setText('No se ha podido mostrar esta página. Utiliza Abrir PDF.')
            return
        self._fit_page()
        self.scroll.verticalScrollBar().setValue(0)

    def _fit_page(self):
        if not self._pixmap.isNull():
            width = max(200, self.scroll.viewport().width()-20)
            scaled = self._pixmap.scaledToWidth(width, Qt.SmoothTransformation)
            self.page.setPixmap(scaled)
            self.page.setMinimumHeight(scaled.height())

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, '_pixmap'):
            self._fit_page()

    def _follow_link(self, link):
        if 'page' in link:
            index = link['page']
            if 0 <= index < self.pages.count():
                self.pages.setCurrentIndex(index)
            return
        url = QUrl(link.get('url', ''))
        if url.scheme() == 'https' and url.host():
            QDesktopServices.openUrl(url)

    def _open_pdf(self):
        if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(MANUAL_DIR/PDF_NAME))):
            QMessageBox.warning(self, 'Manual de usuario',
                'El equipo no ha podido abrir el lector PDF. Puedes leer el manual en este diálogo.')
