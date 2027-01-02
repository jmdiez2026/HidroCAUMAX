"""Choose an included basin project or ask to open a local file."""

from dataclasses import dataclass
from functools import partial

from qgis.PyQt.QtCore import QSize, Qt, QTimer
from qgis.PyQt.QtGui import QIcon
from qgis.PyQt.QtWidgets import (
    QAbstractItemView, QDialog, QHBoxLayout, QHeaderView, QLabel,
    QPushButton, QTableWidget, QTableWidgetItem, QToolButton, QVBoxLayout,
)

from .native_decimal import format_decimal


@dataclass(frozen=True)
class ProjectExample:
    key: str
    name: str
    area_km2: float
    slope_pct: float
    tc_h: float
    icon: QIcon | None = None
    reference_values: tuple[tuple[str, str], ...] = ()

    def summary_values(self):
        return (
            ('Área', f'{format_decimal(self.area_km2, ".2f")} km²'),
            ('Pendiente', f'{format_decimal(self.slope_pct, ".2f")} %'),
            ('Tiempo de concentración', f'{format_decimal(self.tc_h, ".2f")} h'),
        )


_PICKER_STYLE = '''
QDialog#HidroCAUMAXProjectPicker { background-color: #fafbf7; }
QLabel { color: #233b30; }
QLabel#includedHeading { color: #185646; font-size: 11pt; font-weight: bold; }
QLabel#projectName { color: #18382a; font-weight: bold; }
QLabel#projectHint, QLabel#projectMetrics { color: #40564b; }
QPushButton, QToolButton { color: #234032; border-radius: 5px; }
QPushButton#exampleProject { background-color: #fff; border: 1px solid #d7e2d4; }
QPushButton#otherProject {
    background-color: #215e4e; border: 1px solid #215e4e; color: #fff;
    font-weight: bold; padding: 5px 11px;
}
QPushButton#otherProject:hover { background-color: #286d5c; }
QPushButton#otherProject:pressed { background-color: #19493d; }
QPushButton#otherProject:focus { border-color: #122f28; }
QPushButton#exampleProject:hover { background-color: #edf6ec; border-color: #a2b99f; }
QPushButton#exampleProject:pressed { background-color: #dcebd9; }
QPushButton#exampleProject:focus, QToolButton#projectReferenceToggle:focus {
    border-color: #538463;
}
QToolButton#projectReferenceToggle {
    border: 1px solid transparent; text-align: left; padding: 2px 5px;
    font-weight: bold;
}
QToolButton#projectReferenceToggle:hover { background-color: #e0eddd; }
QTableWidget#projectReferenceValues {
    background-color: #fcfefa; alternate-background-color: #f0f6ee;
    color: #233b30; border: 1px solid #d5e0d1; gridline-color: #d5e0d1;
    selection-background-color: #dcebd9; selection-color: #18382a;
}
QTableWidget#projectReferenceValues QHeaderView::section {
    background-color: #e2eee0; color: #233b30; border: 0; padding: 2px 4px;
}
'''


class PortableProjectPicker(QDialog):
    """Display catalogue entries. Opening project files belongs to the caller."""

    def __init__(self, parent, examples):
        super().__init__(parent)
        self.choice = None
        self.setObjectName('HidroCAUMAXProjectPicker')
        self.setWindowTitle('Abrir proyecto HidroCAUMAX')
        self.setWindowFlags(self.windowFlags() & ~Qt.WindowContextHelpButtonHint)
        self.setStyleSheet(_PICKER_STYLE)
        self.setMinimumWidth(430)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 8, 16, 8)
        layout.setSpacing(4)

        examples = tuple(examples)
        if examples:
            self._add_included_projects(layout, examples)

        other = QPushButton('Abrir otro archivo…', self)
        other.setObjectName('otherProject')
        other.clicked.connect(partial(self._choose, 'other', None))
        layout.addWidget(other)
        caption = QLabel('Selecciona un archivo .hidrocuenca de tu equipo.', self)
        caption.setObjectName('projectHint')
        caption.setAlignment(Qt.AlignCenter)
        caption.setWordWrap(True)
        layout.addWidget(caption)
        self.resize(513, self.sizeHint().height())
        self._fit_height()

    def _add_included_projects(self, layout, examples):
        heading = QLabel('Ejemplos', self)
        heading.setObjectName('includedHeading')
        layout.addWidget(heading)
        for example in examples:
            layout.addWidget(self._example_button(example))
        legend = QLabel('A Área · S Pendiente · Tc Tiempo de concentración', self)
        legend.setObjectName('projectHint')
        legend.setWordWrap(True)
        layout.addWidget(legend)

        disclosure = QToolButton(self)
        disclosure.setObjectName('projectReferenceToggle')
        disclosure.setText('Ver los valores de cálculo de los proyectos')
        disclosure.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        disclosure.setArrowType(Qt.RightArrow)
        disclosure.setCheckable(True)
        layout.addWidget(disclosure, alignment=Qt.AlignLeft)
        self._references = self._reference_table(examples)
        self._references.hide()
        layout.addWidget(self._references)
        disclosure.toggled.connect(partial(self._show_reference_values, disclosure))

    def _example_button(self, example):
        row = QPushButton(self)
        row.setObjectName('exampleProject')
        row.setProperty('exampleKey', example.key)
        row.setAccessibleName(example.name)
        row.setAutoDefault(True)
        row.clicked.connect(partial(self._choose, 'sample', example.key))
        row.setCursor(Qt.PointingHandCursor)
        layout = QHBoxLayout(row)
        layout.setContentsMargins(10, 3, 10, 3)
        layout.setSpacing(12)

        icon = QLabel(row)
        icon.setFixedSize(QSize(60, 44))
        icon.setAlignment(Qt.AlignCenter)
        icon.setAttribute(Qt.WA_TransparentForMouseEvents)
        if example.icon is not None:
            icon.setPixmap(example.icon.pixmap(icon.size()))
        layout.addWidget(icon)
        name = QLabel(example.name, row)
        name.setObjectName('projectName')
        name.setWordWrap(True)
        values = ' · '.join(f'{symbol}={value}' for symbol, (_, value) in
                            zip(('A', 'S', 'Tc'), example.summary_values()))
        metrics = QLabel(values, row)
        metrics.setObjectName('projectMetrics')
        metrics.setWordWrap(True)
        row.setAccessibleDescription(values)
        for label in (name, metrics):
            label.setAttribute(Qt.WA_TransparentForMouseEvents)
        text = QVBoxLayout()
        text.setContentsMargins(0, 0, 0, 0)
        text.setSpacing(2)
        text.setAlignment(Qt.AlignVCenter)
        text.addWidget(name)
        text.addWidget(metrics)
        layout.addLayout(text, 1)
        return row

    def _reference_table(self, examples):
        reference = [dict(example.reference_values) for example in examples]
        if not any(reference):
            reference = [dict(example.summary_values()) for example in examples]
        names = tuple(dict.fromkeys(name for values in reference for name in values))
        table = QTableWidget(len(names), len(examples) + 1, self)
        table.setObjectName('projectReferenceValues')
        table.setAccessibleName('Valores de cálculo de los proyectos')
        font = table.font()
        font.setPointSizeF(max(9., font.pointSizeF() - 1.))
        table.setFont(font)
        headers = [example.name.split(' (', 1)[0].removeprefix('Arroyo ') for example in examples]
        table.setHorizontalHeaderLabels(['Parámetro', *headers])
        for column, example in enumerate(examples, 1):
            table.horizontalHeaderItem(column).setToolTip(example.name)
        header = table.horizontalHeader()
        header.setFont(font)
        header.setSectionResizeMode(QHeaderView.Stretch)
        header.setSectionResizeMode(0, QHeaderView.Fixed)
        table.setColumnWidth(0, 145)
        table.verticalHeader().hide()
        table.verticalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        table.setAlternatingRowColors(True)
        for row, name in enumerate(names):
            field = QTableWidgetItem(name)
            field.setToolTip(name)
            table.setItem(row, 0, field)
            for column, values in enumerate(reference, 1):
                value = str(values.get(name, '—'))
                item = QTableWidgetItem(value)
                item.setTextAlignment(Qt.AlignCenter)
                item.setToolTip(value)
                table.setItem(row, column, item)
        table.resizeRowsToContents()
        content_height = header.sizeHint().height() + sum(table.rowHeight(row) for row in range(len(names)))
        table.setFixedHeight(min(content_height + 2 * table.frameWidth(), 212))
        return table

    def _show_reference_values(self, disclosure, visible):
        disclosure.setArrowType(Qt.DownArrow if visible else Qt.RightArrow)
        self._references.setVisible(visible)
        QTimer.singleShot(0, self._fit_height)

    def _fit_height(self):
        self._update_minimum_height()
        self.resize(self.width(), self.minimumHeight())

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if event.size().width() != event.oldSize().width():
            QTimer.singleShot(0, self._update_minimum_height)

    def _update_minimum_height(self):
        layout = self.layout()
        margins = layout.contentsMargins()
        width = self.width() - margins.left() - margins.right()
        # A QPushButton's size hint doesn't include the wrapped labels inside it.
        for row in self.findChildren(QPushButton, 'exampleProject'):
            contents = row.layout()
            height = max(contents.totalHeightForWidth(width), contents.minimumSize().height())
            row.setMinimumHeight(height)
        layout.activate()
        height = layout.totalHeightForWidth(self.width())
        self.setMinimumHeight(height if height >= 0 else self.sizeHint().height())

    def _choose(self, action, key, _checked=False):
        self.choice = (action, key)
        self.accept()


def choose_portable_project(parent, examples):
    """Return ('sample', key), ('other', None), or None on cancellation."""
    picker = PortableProjectPicker(parent, examples)
    try:
        return picker.choice if picker.exec_() == QDialog.Accepted else None
    finally:
        picker.deleteLater()
