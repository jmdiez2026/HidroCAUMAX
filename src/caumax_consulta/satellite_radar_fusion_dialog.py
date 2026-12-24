"""Options and worker for AEMET–OPERA rainfall redistribution."""
from qgis.PyQt.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox,
                                 QDoubleSpinBox, QFormLayout, QLabel, QVBoxLayout)
from qgis.core import QgsTask

from . import satellite_radar_fusion as fusion


class FusionDialog(QDialog):
    def __init__(self, frames, parent):
        super().__init__(parent)
        self.setWindowTitle('Combinar AEMET + OPERA')
        periods, skipped = fusion.windows(frames)
        self.period_count = len(periods)
        layout = QVBoxLayout(self)
        heading = QLabel(f'{self.period_count} bloques de 30 min alineados en UTC · {skipped} tomas fuera de los bloques')
        heading.setWordWrap(True)
        layout.addWidget(heading)
        form = QFormLayout()
        layout.addLayout(form)
        self.step = QComboBox()
        self.step.addItem('10 min · Conserva el total de OPERA de cada 30 min', 10)
        self.step.addItem('15 min · Conserva cada toma OPERA; usa solapes de 5 min', 15)
        form.addRow('Salida', self.step)
        self.mesh = QComboBox()
        for value in (500, 400, 250, 1000):
            self.mesh.addItem(f'{value} m · Celdas interiores de cada píxel OPERA', value)
        form.addRow('Píxel', self.mesh)
        self.a, self.b = QDoubleSpinBox(), QDoubleSpinBox()
        self.a.setRange(.01, 100000.)
        self.b.setRange(.1, 10.)
        self.a.setValue(200.)
        self.b.setValue(1.6)
        form.addRow('Relación Z–R · a', self.a)
        form.addRow('Relación Z–R · b', self.b)
        self.fallback = QCheckBox('Reparto uniforme donde falte un patrón AEMET completo')
        form.addRow(self.fallback)
        self.zero = QCheckBox('Usar 0 mm para «sin detección» de OPERA')
        self.zero.setToolTip('Se conserva como ausente el valor que OPERA marca explícitamente como Sin datos.')
        form.addRow(self.zero)
        self.note = QLabel()
        self.note.setWordWrap(True)
        layout.addWidget(self.note)
        self.buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        self.buttons.button(QDialogButtonBox.Ok).setText('Combinar')
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        self.step.currentIndexChanged.connect(self._update)
        layout.addWidget(self.buttons)
        self._update()

    def _update(self, *_):
        count = self.period_count * (30 // self.step.currentData())
        text = f'{count} imágenes de salida. Se expresan en mm por intervalo.'
        if not 2 <= count <= 120:
            text = 'Selecciona en el reproductor un tramo con bloques completos de 30 minutos y hasta 120 imágenes de salida.'
        self.note.setText(text)
        self.buttons.button(QDialogButtonBox.Ok).setEnabled(2 <= count <= 120)

    def options(self):
        return fusion.Options(self.step.currentData(), self.mesh.currentData(),
                              self.fallback.isChecked(), self.zero.isChecked(), self.a.value(), self.b.value())


class FusionTask(QgsTask):
    def __init__(self, args, callback):
        super().__init__('HidroCAUMAX · Combinar AEMET + OPERA', QgsTask.CanCancel)
        self.args, self.callback = args, callback
        self.result = None
        self.error = ''

    def run(self):
        try:
            self.result = fusion.combine(*self.args, self.isCanceled, self.setProgress)
            return True
        except InterruptedError:
            return False
        except (ValueError, KeyError, TypeError, RuntimeError, OSError) as exc:
            self.error = str(exc)
            return False

    def finished(self, ok):
        if self.callback is not None:
            self.callback(self, ok)
