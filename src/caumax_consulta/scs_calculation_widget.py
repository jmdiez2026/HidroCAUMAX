"""Choose and exchange the calculation rainfall for a delineated basin."""

from pathlib import Path

from qgis.PyQt.QtCore import QEvent, QSignalBlocker, Qt, QTimer, pyqtSignal
from qgis.PyQt.QtGui import QIcon
from qgis.PyQt.QtWidgets import QBoxLayout, QComboBox, QLabel, QPushButton, QSizePolicy, QVBoxLayout, QWidget

from .storm_rain_export import save_for_modclark
from .user_rainfall_widget import UserRainfallWidget


class SCSCalculationWidget(QWidget):
    changed = pyqtSignal()

    def __init__(self, synthetic, parent=None):
        super().__init__(parent)
        self.synthetic = synthetic
        self.manual = UserRainfallWidget(self)

        self.mode_combo = QComboBox(self)
        self.mode_combo.setObjectName('HidroCAUMAXSCSRainfallMode')
        self.mode_combo.addItem('Sintético', 'synthetic')
        self.mode_combo.addItem('Definido por Usuario', 'manual')
        label = QLabel('Pluviograma de cálculo', self)
        label.setBuddy(self.mode_combo)
        label.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)
        self.save_button = QPushButton('Guardar pluviograma', self)
        self.save_button.setObjectName('HidroCAUMAXSCSRainfallSave')
        self.save_button.setIcon(QIcon(str(Path(__file__).parent / 'assets' / 'guardar_pluviograma.svg')))
        self.save_button.setToolTip('Guarda la lluvia incremental en un CSV para abrirlo en ModClark.')

        self._actions = QBoxLayout(QBoxLayout.LeftToRight)
        self._actions.setSpacing(5)
        self._actions.setAlignment(Qt.AlignLeft | Qt.AlignTop)
        self._actions.addWidget(self.mode_combo, alignment=Qt.AlignLeft)
        self._actions.addWidget(self.save_button, alignment=Qt.AlignLeft)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        layout.setAlignment(Qt.AlignTop)
        layout.addWidget(label)
        layout.addLayout(self._actions)
        layout.addWidget(self.synthetic)
        layout.addWidget(self.manual)

        self.mode_combo.currentIndexChanged.connect(self._mode_changed)
        self.save_button.clicked.connect(self._save)
        self.synthetic.result_changed.connect(self._refresh_save)
        self.manual.changed.connect(self._manual_changed)
        self.mode_combo.installEventFilter(self)
        self._fit_actions()
        self._set_page()

    def eventFilter(self, watched, event):
        if watched is self.mode_combo and event.type() in (QEvent.FontChange, QEvent.StyleChange, QEvent.Polish):
            QTimer.singleShot(0, self._fit_actions)
        return super().eventFilter(watched, event)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit_actions()

    def _fit_actions(self):
        self.save_button.setFixedHeight(self.mode_combo.sizeHint().height())
        needed = (self.mode_combo.sizeHint().width() + self.save_button.sizeHint().width()
                  + self._actions.spacing())
        self._actions.setDirection(QBoxLayout.LeftToRight if self.width() >= needed
                                   else QBoxLayout.TopToBottom)

    def _set_page(self):
        manual = self.mode_combo.currentData() == 'manual'
        if not manual:
            self.synthetic.show_runoff_on_entry()
        self.synthetic.setVisible(not manual)
        self.manual.setVisible(manual)
        self._refresh_save()

    def _mode_changed(self):
        self._set_page()
        self.changed.emit()

    def _manual_changed(self):
        self._refresh_save()
        self.changed.emit()

    def rainfall(self):
        if self.mode_combo.currentData() == 'manual':
            return self.manual.rainfall()
        result = self.synthetic.result
        if result is None:
            return None
        return (tuple(row.end_minutes for row in result.blocks),
                tuple(row.depth_mm for row in result.blocks))

    def _refresh_save(self):
        self.save_button.setEnabled(self.rainfall() is not None)

    def _save(self):
        rainfall = self.rainfall()
        if rainfall is not None:
            save_for_modclark(self, *rainfall)

    def user_rainfall_snapshot(self):
        return dict(self.manual.snapshot(), mode=self.mode_combo.currentData())

    def restore_user_rainfall(self, state):
        with QSignalBlocker(self.mode_combo):
            mode = (state or {}).get('mode', 'synthetic')
            self.mode_combo.setCurrentIndex(self.mode_combo.findData(mode))
        draft = {key: value for key, value in state.items() if key != 'mode'} if state else None
        self.manual.restore(draft)
        self._set_page()
