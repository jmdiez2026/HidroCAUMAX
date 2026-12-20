"""Shared controls for the satellite and supervised P₀ comparison windows."""
from pathlib import Path

from qgis.PyQt.QtCore import QLocale, QSize, Qt
from qgis.PyQt.QtGui import QIcon
from qgis.PyQt.QtWidgets import (QCheckBox, QComboBox, QDoubleSpinBox, QFrame, QGridLayout,
                                QHBoxLayout, QLabel, QPushButton, QSizePolicy)


COMPARISON_STYLE = """
    QDialog#satelliteDialog, QWidget#satBody { background: #f3f6f7; }
    QWidget#satBody QLabel {color: #193745;}
    QFrame#satCard {background: white; border: 1px solid #cbd9df; border-radius: 5px;}
    QLabel#satTitle {font-size: 15px; font-weight: bold; color: #115b50;}
    QLabel#satInfo {background: #e8f4f2; color: #104f49; border-left: 3px solid #178578; padding: 5px;}
    QPushButton {padding: 4px 8px; border: 1px solid #a9c2ce; border-radius: 4px;
                 background: #f3f9fc; color: #154e69;}
    QPushButton:hover {background: #e0f0f8;}
    QPushButton#satSave {background: #106d51; color: white; font-weight: bold; border-color: #106d51;}
    QPushButton#satSave:hover {background: #22816f;}
    QPushButton:disabled, QPushButton#satSave:disabled
        {color: #77868d; background: #eaf0f3; border-color: #d3dee3;}
    QComboBox, QSpinBox, QDoubleSpinBox, QDateEdit, QLineEdit {min-height: 23px;}
"""


def _label(text=''):
    label = QLabel(text)
    label.setTextFormat(Qt.PlainText)
    label.setWordWrap(True)
    label.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
    return label


def _button(text, slot, kind='', icon=None):
    button = QPushButton(text)
    button.setAutoDefault(False)
    button.clicked.connect(slot)
    if kind:
        button.setObjectName(kind)
    if icon:
        button.setIcon(QIcon(str(Path(__file__).parent / 'assets' / 'satellite_actions' / (icon + '.png'))))
        button.setIconSize(QSize(14, 14))
    return button


def _box(card=None):
    if card is None:
        card = QFrame()
    card.setObjectName('satCard')
    grid = QGridLayout(card)
    grid.setContentsMargins(10, 8, 10, 8)
    grid.setHorizontalSpacing(8)
    grid.setVerticalSpacing(5)
    return card, grid


class BalanceCard(QFrame):
    def __init__(self, parent, export_slot, *, default, maximum, unit=''):
        super().__init__(parent)
        _, g = _box(self)
        self.zone = QComboBox()
        self.zone.setAccessibleName('Zona de cálculo de las estadísticas')
        self.zone.setToolTip('La tabla y el visor se ajustan a la zona seleccionada. Los GeoTIFF conservan el recorte completo.')
        self.emphasize = QCheckBox('Resaltar zona')
        self.emphasize.setChecked(True)
        self.emphasize.setToolTip('Atenúa el resto de la imagen solo en el visor.')
        self.tolerance = QDoubleSpinBox()
        self.tolerance.setLocale(QLocale(QLocale.Spanish, QLocale.Spain))
        self.tolerance.setDecimals(3)
        self.tolerance.setRange(0., maximum)
        self.tolerance.setValue(default)
        self.tolerance.setSingleStep(.01)
        self.tolerance.setKeyboardTracking(False)
        if unit:
            self.tolerance.setSuffix(' ' + unit)
        self.tolerance.setAccessibleName('Tolerancia de cambio en ' + unit if unit else 'Tolerancia de cambio del índice')
        self.tolerance.setToolTip('Se considera estable si el valor absoluto de la diferencia no supera la tolerancia. '
                                  'Solo cambia la clasificación del resumen y del CSV.')
        self.export = _button('Exportar CSV', export_slot)
        self.export.setToolTip('Guardar las estadísticas de todas las zonas con la tolerancia actual.')
        fields = QHBoxLayout()
        fields.setSpacing(7)
        for widget in (QLabel('Zona'), self.zone, QLabel('Tolerancia ±'), self.tolerance):
            fields.addWidget(widget)
        fields.addWidget(self.emphasize)
        fields.addStretch()
        fields.addWidget(self.export)
        g.addLayout(fields, 0, 0, 1, 3)
        self.balance_labels = {}
        for col, (name, color, background) in enumerate((
                ('loss', '#873b26', '#fceee4'), ('stable', '#36546a', '#eef3f6'),
                ('gain', '#006358', '#e3f5ef'))):
            label = self.balance_labels[name] = _label()
            label.setAlignment(Qt.AlignCenter)
            label.setStyleSheet(f'color:{color}; background:{background}; padding:3px; border-radius:3px;')
            label.setToolTip('Superficie estimada a partir de los píxeles válidos en ambos escenarios.')
            g.setColumnStretch(col, 1)
            g.addWidget(label, 1, col)
        # Measure with the dialog style before relaxing its minimum heights locally.
        for control in (self.zone, self.tolerance, self.export):
            control.ensurePolished()
            height = max(control.minimumHeight(), control.sizeHint().height())
            control.setStyleSheet('padding: 2px 8px;' if control is self.export else 'min-height: 0px;')
            control.setFixedHeight(round(height * .9))
