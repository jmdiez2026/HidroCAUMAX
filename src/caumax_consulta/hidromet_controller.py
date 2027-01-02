"""Station rainfall for both rational forms. Keep native CEDEX data independent."""

from html import escape

from qgis.PyQt import sip
from qgis.PyQt.QtCore import QEvent, QLocale, QObject, QSize, Qt
from qgis.PyQt.QtGui import QDoubleValidator, QIcon, QIntValidator
from qgis.PyQt.QtWidgets import QDialog, QLabel, QMessageBox, QPushButton

from .hidromet_dialog import HidrometDialog, choose_project_quantiles, open_hidromet_source
from .hidromet_project_rainfall import ProjectQuantiles
from .hidromet_rainfall import selected_pd
from .rational_manual import period_number
from .rational_precipitation_link import LOGO_PATH

estimate = selected_pd


def choose_hidromet(parent, period, previous_state=None, *, fill_table=False):
    """Nothing changes until the user applies a valid comparison."""
    if period is None:
        QMessageBox.information(parent, 'HidroMET',
                                'Selecciona un periodo de retorno entre 2 y 500 años sin activar la MCO.')
        return None
    years = period_number(period)
    if previous_state:
        package, choice = previous_state['package'], previous_state['choice']
    else:
        source = open_hidromet_source(parent, fill_table=fill_table)
        if source is None:
            return None
        if isinstance(source, ProjectQuantiles):
            values = choose_project_quantiles(parent, source)
            return {'quantiles': values} if values is not None else None
        package, choice = source, 'gumbel'
    dialog = HidrometDialog(package, years, choice, parent, fill_table=fill_table)
    try:
        if dialog.exec() == QDialog.Accepted:
            if dialog.saved_quantiles is not None:
                return {'quantiles': dialog.saved_quantiles}
            return dict(package=dialog.package, choice=dialog.choice, period=years, manual=None)
    finally:
        dialog.deleteLater()
    return None


def active_state(dialog):
    state = getattr(dialog, '_hidrocaumax_hidromet', None)
    if not state or state['choice'] == 'cedex':
        return None
    ordinary = getattr(dialog, 'chkOrdinaryMaxFlood', None)
    if ordinary is not None and ordinary.isChecked():
        return None
    try:
        period_number(dialog.comboReturnPeriod.currentText())
    except (AttributeError, ValueError):
        return None
    return state


def restore_hidromet(native, state):
    """Install validated project state without triggering a native recalculation."""
    native._hidrocaumax_hidromet = state
    edits = getattr(native, '_hidrocaumax_intermediate_edits', None)
    if edits is not None:
        edits.overrides.pop('pd', None)
        if state and state.get('manual') is not None:
            edits.overrides['pd'] = str(state['manual']).replace('.', ',')
        edits._signature = None
    controller = getattr(native, '_hidrocaumax_hidromet_controller', None)
    if controller is not None:
        controller.refresh()


def make_hidromet_button(parent, *, background='#edf8fb', keep_icon_color=False):
    logo = str(LOGO_PATH)
    icon = QIcon(logo)
    if keep_icon_color:
        for mode in (QIcon.Disabled, QIcon.Active, QIcon.Selected):
            icon.addFile(logo, QSize(), mode)
    button = QPushButton(icon, 'HidroMET', parent)
    button.setAccessibleName('Importar desde HidroMET')
    button.setAutoDefault(False)
    button.setCursor(Qt.PointingHandCursor)
    button.setStyleSheet('QPushButton {padding:0px 3px; color:#064e6b; border:1px solid #80aebe;'
                              f'background:{background}; border-radius:3px;}}'
                              'QPushButton:hover, QPushButton:focus {border:1px solid #007660;}')
    return button


class _PeriodValidator(QDoubleValidator):
    """Accept Spain's decimal comma while keeping float() in CAUMAX usable."""

    def __init__(self, parent):
        super().__init__(2., 500., 8, parent)
        locale = QLocale.c()
        locale.setNumberOptions(QLocale.RejectGroupSeparator)
        self.setLocale(locale)
        self.setNotation(QDoubleValidator.StandardNotation)

    def validate(self, text, pos):
        return super().validate(text.replace(',', '.'), pos)


class HidrometController(QObject):
    """Add an import action alongside the original hyperlink without moving the native grid."""

    def __init__(self, native, label, apply, period):
        super().__init__(label)
        self.native = native
        self.label = label
        self.apply = apply
        self.period = period
        self.combo = native.comboReturnPeriod
        self.original_validator = self.combo.validator()
        self.validator = None
        if self.combo.isEditable() and isinstance(self.original_validator, QIntValidator):
            self.validator = _PeriodValidator(self)
            self.combo.setValidator(self.validator)
        self.margins = label.contentsMargins()
        self.button = make_hidromet_button(label)
        self.button.setText('Abrir')
        self.button.setObjectName('HidroCAUMAXImportHidromet')
        self.button.clicked.connect(self.open)
        label.installEventFilter(self)
        self.button.show()
        native._hidrocaumax_hidromet_controller = self
        self.refresh()
        self._place()

    def refresh(self):
        state = active_state(self.native)
        link = getattr(self.label, '_hidrocaumax_precipitation_link', None)
        if link:
            link.set_source('HidroMET' if state else 'CEDEX')
        hint = 'Importar ajustes de HidroMET (.hidromet), comparar cuantiles o volver a CEDEX.'
        if state:
            hint = escape(state['package']['station']['name']) + ' · ' + hint
        self.button.setToolTip(hint)

    def open(self):
        try:
            state = choose_hidromet(self.native, self.period(),
                                    getattr(self.native, '_hidrocaumax_hidromet', None))
            if state is not None:
                self.apply(state)
        except (OSError, ValueError) as error:
            QMessageBox.warning(self.native, 'HidroMET', str(error))

    def eventFilter(self, watched, event):
        if watched is self.label and event.type() in (QEvent.Show, QEvent.Resize, QEvent.FontChange):
            self._place()
        return False

    def _place(self):
        w = self.button.sizeHint().width()
        h = min(self.button.sizeHint().height(), self.label.height())
        m = self.margins
        if self.label.contentsMargins().right() != m.right() + w + 4:
            self.label.setContentsMargins(m.left(), m.top(), m.right() + w + 4, m.bottom())
        self.button.setGeometry(self.label.width() - m.right() - w, (self.label.height()-h)//2, w, h)

    def dispose(self):
        if (self.validator is not None and not sip.isdeleted(self.combo)
                and self.combo.validator() is self.validator):
            self.combo.setValidator(self.original_validator)
        if not sip.isdeleted(self.label):
            self.label.removeEventFilter(self)
            self.button.hide()
            self.button.deleteLater()
            self.label.setContentsMargins(self.margins)
        self.native._hidrocaumax_hidromet_controller = None
        self.native._hidrocaumax_hidromet = None
        self.deleteLater()


def install_hidromet(native, apply, period):
    label = getattr(native, 'labelRainfall', None)
    if isinstance(label, QLabel) and hasattr(native, 'comboReturnPeriod'):
        return HidrometController(native, label, apply, period)
    return None
