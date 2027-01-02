"""Choose a daily rainfall quantile without changing the rational form until acceptance."""
from copy import deepcopy
from html import escape

from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtGui import QIcon
from qgis.PyQt.QtWidgets import (
    QButtonGroup, QDialog, QFileDialog, QGridLayout, QHBoxLayout, QInputDialog, QLabel,
    QMessageBox, QPushButton, QRadioButton, QSizePolicy, QVBoxLayout,
)

from .hidromet_project_rainfall import ProjectQuantiles, load_table_rainfall
from .hidromet_rainfall import load_package, quantiles
from .native_decimal import format_decimal
from .rational_precipitation_link import LOGO_PATH


_DISTRIBUTIONS = (('gumbel', 'Gumbel'), ('sqrt_et_max', 'SQRT-ET máx'),
                  ('log_pearson_iii', 'Log-Pearson III'))
_SUMMARIES = (('max', 'Máximo'), ('mean', 'Media'), ('min', 'Mínimo'))
_FIT_FILTER = 'Precipitación máxima diaria (*.hidromet)'


def open_hidromet_source(parent, *, fill_table=False):
    options = 'Proyecto HidroMET (*.json);;' + _FIT_FILTER if fill_table else _FIT_FILTER
    title = 'Abrir HidroMET' if fill_table else 'Abrir ajustes de HidroMET'
    path, _ = QFileDialog.getOpenFileName(parent, title, '', options)
    if not path:
        return None
    return load_table_rainfall(path) if fill_table else load_package(path)


def choose_project_quantiles(parent, project):
    names = list(project.series)
    if len(names) == 1:
        return project.series[names[0]]
    index = names.index(project.preferred) if project.preferred in names else 0
    selected, confirmed = QInputDialog.getItem(parent, 'HidroMET', 'Ajuste de precipitación',
                                               names, index, False)
    return project.series[selected] if confirmed else None


class _Option(QRadioButton):
    """Keep the radio label and its right-aligned value a single click target."""

    def __init__(self, label):
        super().__init__(label)
        self.value = QLabel(self)
        self.value.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.value.setStyleSheet('background:transparent; color:#103c57; font-weight:bold;')
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 10, 0)
        layout.addStretch()
        layout.addWidget(self.value)
        self.setCursor(Qt.PointingHandCursor)
        self.setStyleSheet("""
            QRadioButton { background:white; color:#1e3545; border:1px solid #cbd9df;
                           border-radius:4px; padding:8px; spacing:6px; }
            QRadioButton:hover, QRadioButton:focus { border-color:#158398; }
            QRadioButton:checked { background:#e1f4f2; border-color:#087568; }
        """)

    def set_value(self, mm):
        text = format_decimal(mm, '.2f') + ' mm'
        self.value.setText(text)
        self.setAccessibleName(self.text() + ', ' + text)
        self.setMinimumWidth(self.sizeHint().width() + self.value.sizeHint().width() + 16)

    def hitButton(self, pos):
        return self.rect().contains(pos)


class HidrometDialog(QDialog):
    """Preview fits for the current T. The caller reads package and choice on accept."""

    def __init__(self, package, period, choice='gumbel', parent=None, *, fill_table=False):
        super().__init__(parent)
        self.period = float(period)
        self.fill_table = fill_table
        self.package = deepcopy(package)
        self.choice = choice
        self.saved_quantiles = None
        self.setWindowTitle('HidroMET · Precipitación máxima diaria')
        self.setWindowFlag(Qt.WindowContextHelpButtonHint, False)
        icon = QIcon(str(LOGO_PATH))
        self.setWindowIcon(icon)
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(10)

        heading = QHBoxLayout()
        logo = QLabel()
        logo.setPixmap(icon.pixmap(32, 32))
        heading.addWidget(logo)
        title = QLabel('Precipitación máxima diaria')
        font = title.font()
        font.setBold(True)
        if font.pointSizeF() > 0:
            font.setPointSizeF(font.pointSizeF() * 1.2)
        title.setFont(font)
        heading.addWidget(title, 1)
        self.period_label = QLabel()
        self.period_label.setStyleSheet('background:#174d69; color:white; padding:6px 12px;'
                                       'border-radius:4px; font-weight:bold;')
        self.period_label.setToolTip('Este periodo sirve para comparar los ajustes.' if fill_table else
                                     'Cambia el periodo de retorno en Método racional.')
        heading.addWidget(self.period_label)
        root.addLayout(heading)

        info = QGridLayout()
        info.setVerticalSpacing(3)
        info.setColumnStretch(0, 1)
        self.station = QLabel()
        self.station.setTextFormat(Qt.PlainText)
        self.station.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.station.setStyleSheet('font-weight:bold;')
        self.sample = QLabel()
        self.sample.setTextFormat(Qt.PlainText)
        self.open_file = QPushButton('Abrir otro archivo…')
        self.open_file.setAutoDefault(False)
        self.open_file.clicked.connect(self._open)
        info.addWidget(self.station, 0, 0)
        info.addWidget(self.sample, 1, 0)
        info.addWidget(self.open_file, 0, 1, 2, 1)
        root.addLayout(info)

        self.group = QButtonGroup(self)
        self.options = {}
        grid = QGridLayout()
        grid.setHorizontalSpacing(12)
        for column, (caption, options) in enumerate((
                ('Distribuciones por L-momentos', _DISTRIBUTIONS),
                ('Resumen de los tres cuantiles', _SUMMARIES))):
            grid.setColumnStretch(column, 1)
            grid.addWidget(QLabel('<b>' + caption + '</b>'), 0, column)
            for row, (key, label) in enumerate(options, 1):
                button = self.options[key] = _Option(label)
                button.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
                self.group.addButton(button)
                grid.addWidget(button, row, column)
        root.addLayout(grid)
        cedex = self.options['cedex'] = QRadioButton('Volver a CEDEX')
        self.group.addButton(cedex)
        root.addWidget(cedex)
        cedex.setVisible(not fill_table)
        note = QLabel('El ajuste elegido rellena las celdas vacías de Pd-Externo para cada periodo de la tabla.'
                      if fill_table else 'Se aplicará la Pd-T en mm antes del factor reductor de área (FRA). '
                      'Puedes editar el valor en la celda de Método racional.')
        note.setWordWrap(True)
        root.addWidget(note)

        footer = QHBoxLayout()
        self.summary = QLabel()
        self.summary.setStyleSheet('font-weight:bold;')
        self.apply = QPushButton('Aplicar')
        self.apply.setStyleSheet('QPushButton {background:#087568; color:white; padding:6px 18px;'
                                 'border-radius:4px; font-weight:bold;}'
                                 'QPushButton:hover, QPushButton:focus {background:#055850;}')
        self.apply.setDefault(True)
        self.apply.clicked.connect(self.accept)
        self.cancel = QPushButton('Cancelar')
        self.cancel.setAutoDefault(False)
        self.cancel.clicked.connect(self.reject)
        footer.addWidget(self.summary, 1)
        footer.addWidget(self.apply)
        footer.addWidget(self.cancel)
        root.addLayout(footer)
        self.options[choice].setChecked(True)
        self.group.buttonToggled.connect(self._selection)
        self._preview(self.package)
        self.resize(max(550, self.minimumSizeHint().width()), self.sizeHint().height())

    def _preview(self, package):
        # Resolve all six values before replacing the current selection.
        period = self.period
        try:
            values = quantiles(package, period)
        except ValueError:
            if not self.fill_table:
                raise
            period = 10.
            values = quantiles(package, period)
        caption = 'Ejemplo T = ' if self.fill_table else 'T = '
        self.period_label.setText(caption + format_decimal(period) + ' años')
        station, sample = package['station'], package['sample']
        name = station['name']
        code = str(station.get('id') or '')
        if code and code != name and not name.endswith(' (' + code + ')'):
            name += ' · ' + code
        self.station.setText(name)
        self.station.setToolTip(escape(name))
        details = f"{sample['first_year']}–{sample['last_year']} · {sample['n']} máximos anuales"
        filled = sample.get('filled_years', [])
        if filled:
            details += ' · 1 año completado' if len(filled) == 1 else f' · {len(filled)} años completados'
        self.sample.setText(details)
        self.sample.setToolTip(', '.join(map(str, filled)))
        for key, _ in _DISTRIBUTIONS + _SUMMARIES:
            self.options[key].set_value(values[key])
        self._pending_package = package
        self._selection(self.group.checkedButton(), True)

    def _selection(self, button, checked):
        if checked:
            self.summary.setText('Pd-T · ' + ('CEDEX' if button is self.options['cedex']
                                              else button.text() + ' · ' + button.value.text()))

    def _open(self):
        try:
            source = open_hidromet_source(self, fill_table=self.fill_table)
            if isinstance(source, ProjectQuantiles):
                self.saved_quantiles = choose_project_quantiles(self, source)
                if self.saved_quantiles is not None:
                    super().accept()
            elif source is not None:
                self._preview(source)
        except (OSError, ValueError) as error:
            QMessageBox.warning(self, 'No se pudo abrir el archivo de HidroMET', str(error))

    def accept(self):
        self.package = self._pending_package
        self.choice = next(key for key, button in self.options.items() if button.isChecked())
        super().accept()
