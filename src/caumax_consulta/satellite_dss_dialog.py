"""Configure the precipitation grids exported from a satellite sequence."""
import os
from pathlib import Path

from qgis.PyQt.QtCore import QSignalBlocker, Qt, QUrl
from qgis.PyQt.QtGui import QDesktopServices
from qgis.PyQt.QtWidgets import (QCheckBox, QComboBox, QDialog, QFileDialog, QDoubleSpinBox,
                                 QFormLayout, QHBoxLayout, QLabel, QLineEdit, QMessageBox,
                                 QPushButton, QSpinBox, QVBoxLayout, QWidget)

from . import satellite_dss


def _label(text=''):
    label = QLabel(text)
    label.setTextFormat(Qt.PlainText)
    label.setWordWrap(True)
    return label


def _combo(entries):
    combo = QComboBox()
    for title, value in entries:
        combo.addItem(title, value)
    return combo


class DssOptionsDialog(QDialog):
    def __init__(self, root, manifest, frames, first, last, parent):
        super().__init__(parent)
        self.root, self.manifest, self.frames = Path(root), manifest, frames
        self.product = satellite_dss.product_for(root, frames)
        if self.product not in satellite_dss.PRODUCTS:
            raise ValueError('Este producto no ofrece una estimación de precipitación exportable a HEC-DSS.')
        self.minutes, self.kind = satellite_dss.PRODUCTS[self.product]
        self.arguments = None
        self.setWindowTitle('HEC-DSS · Precipitación para ModClark')
        layout = QVBoxLayout(self)
        layout.addWidget(_label(f'{manifest["product"]} · DSS-7 · Lámina acumulada en mm · horas UTC'))
        form = QFormLayout()
        layout.addLayout(form)

        self.basin = QLineEdit('CUENCA')
        self.event = QLineEdit(f'{self.product.upper()}-{frames[first - 1]["day"][:10]}')
        for field in (self.basin, self.event):
            field.setMaxLength(48)
        form.addRow('Nombre de cuenca (B)', self.basin)
        form.addRow('Nombre de episodio (F)', self.event)
        self.first = QSpinBox()
        self.last = QSpinBox()
        for item, initial in ((self.first, first), (self.last, last)):
            item.setRange(1, len(frames))
            item.setValue(initial)
        self.first.setMaximum(last)
        self.last.setMinimum(first)
        self.first.valueChanged.connect(self._set_range)
        self.last.valueChanged.connect(self._set_range)
        dates = QHBoxLayout()
        dates.addWidget(self.first)
        dates.addWidget(QLabel('a'))
        dates.addWidget(self.last)
        dates.addStretch(1)
        form.addRow('Imágenes del episodio', dates)

        self.step = QComboBox()
        for step in (10, 15, 20, 30, 60, 120, 180, 240, 360, 720, 1440):
            if step >= self.minutes and step % self.minutes == 0:
                self.step.addItem(f'{step} min' if step < 60 else f'{step // 60} h', step // self.minutes)
        form.addRow('Intervalo de salida', self.step)
        self.control = QComboBox()
        self.step.currentIndexChanged.connect(self._control_steps)
        self._control_steps()
        form.addRow('Paso de cálculo en HEC-HMS', self.control)
        self.rate = _combo([('Intervalo anterior a la toma', False), ('Intervalo posterior a la toma', True)])
        if self.kind in ('rate', 'reflectivity'):
            form.addRow('Asignar intensidad a', self.rate)
        self.classes = _combo([('Límite inferior de cada clase', 'lower'),
                               ('Punto medio si hay límite superior', 'midpoint')])
        if self.kind in ('class', 'reflectivity'):
            form.addRow('Valores de AEMET', self.classes)
        self.zr_a, self.zr_b = QDoubleSpinBox(), QDoubleSpinBox()
        self.zr_a.setRange(.01, 100000.)
        self.zr_b.setRange(.1, 10.)
        self.zr_a.setValue(200.)
        self.zr_b.setValue(1.6)
        if self.kind == 'reflectivity':
            zr = QHBoxLayout()
            zr.addWidget(QLabel('a'))
            zr.addWidget(self.zr_a)
            zr.addWidget(QLabel('b'))
            zr.addWidget(self.zr_b)
            form.addRow('Relación Z = a · Rᵇ', zr)

        self.grid = _combo([('Conservar proyección de la secuencia', 'native'),
                            ('Alinear con un GeoTIFF del modelo', 'reference'),
                            ('SHG · EPSG:5070', 'shg')])
        form.addRow('Malla HEC-HMS', self.grid)
        self.size = QSpinBox()
        self.size.setRange(0, 100000)
        self.size.setSpecialValueText('Usar tamaño de la secuencia')
        self.size.setSuffix(' m')
        self.size.setSingleStep(100)
        form.addRow('Tamaño de celda', self.size)
        self.reference = QLineEdit()
        self.reference_row = self._picker(self.reference, 'Malla de referencia', 'GeoTIFF (*.tif *.tiff)')
        form.addRow('GeoTIFF del modelo', self.reference_row)

        self.buffer = QCheckBox('Conservar el buffer de la secuencia')
        self.buffer.setChecked(True)
        form.addRow(self.buffer)
        self.missing = _combo([('Detener si falta cobertura dentro de la cuenca', 'strict'),
                               ('Conservar las celdas ausentes como Sin datos', 'keep'),
                               ('Completar las celdas ausentes de la cuenca con 0 mm', 'zero')])
        form.addRow('Datos ausentes', self.missing)
        self.engine = QLineEdit()
        self.engine.setPlaceholderText('Detección automática · instalación aislada al primer uso')
        filters = 'Ejecutables Python (*.exe);;Todos (*)' if os.name == 'nt' else 'Todos (*)'
        form.addRow('Python del motor DSS', self._picker(self.engine, 'Seleccionar ejecutable de Python', filters))
        self.engine.setToolTip('En el primer uso se descargan las bibliotecas del motor desde PyPI. '
                               'La instalación queda separada de QGIS.')

        self.note = _label()
        layout.addWidget(self.note)
        bar = QHBoxLayout()
        cancel = QPushButton('Cancelar')
        cancel.clicked.connect(self.reject)
        self.save = QPushButton('Elegir carpeta y exportar…')
        self.save.clicked.connect(self._accept)
        bar.addStretch(1)
        bar.addWidget(cancel)
        bar.addWidget(self.save)
        layout.addLayout(bar)

        for widget in (self.grid, self.step, self.rate, self.missing):
            widget.currentIndexChanged.connect(self._update)
        self._update()
        self.resize(655, self.sizeHint().height())

    def _control_steps(self, *_):
        old = self.control.currentData()
        interval = self.step.currentData() * self.minutes
        with QSignalBlocker(self.control):
            self.control.clear()
            for step in satellite_dss.HMS_STEPS:
                if interval % step == 0:
                    self.control.addItem(f'{step} min' if step < 60 else f'{step // 60} h', step)
            index = self.control.findData(old)
            self.control.setCurrentIndex(index if index >= 0 else self.control.count() - 1)

    def _picker(self, field, title, mask):
        widget = QWidget()
        row = QHBoxLayout(widget)
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(field)
        browse = QPushButton('Elegir…')
        row.addWidget(browse)

        def select():
            path, _ = QFileDialog.getOpenFileName(self, title, field.text(), mask)
            if path:
                field.setText(path)

        browse.clicked.connect(select)
        return widget

    def _set_range(self, *_):
        self.last.setMinimum(self.first.value())
        self.first.setMaximum(self.last.value())
        self._update()

    def _update(self, *_):
        reference = self.grid.currentData() == 'reference'
        self.reference_row.setEnabled(reference)
        self.size.setEnabled(not reference)
        try:
            groups, dropped = satellite_dss.plan(self.frames[self.first.value()-1:self.last.value()],
                                                self.product, self.step.currentData(), self.rate.currentData())
            tip = (f'{len(groups)} mallas · Desde {groups[0][0]:%d/%m/%Y %H:%M} hasta '
                   f'{groups[-1][1]:%d/%m/%Y %H:%M} UTC. {dropped} tomas intermedias omitidas.')
            if self.kind in ('class', 'reflectivity'):
                tip += ' Las clases de AEMET solo permiten una estimación aproximada.'
            if self.missing.currentData() == 'zero':
                tip += ' El informe indicará cuántas celdas se han completado con cero por intervalo.'
            self.save.setEnabled(True)
        except ValueError as error:
            tip = str(error)
            self.save.setEnabled(False)
        self.note.setText(tip)

    def _accept(self):
        try:
            basin, event = [satellite_dss.name_part(w.text().strip().upper()) for w in (self.basin, self.event)]
            if self.grid.currentData() == 'reference' and not Path(self.reference.text()).is_file():
                raise ValueError('Elige el GeoTIFF de referencia de ModClark.')
            if self.engine.text().strip() and not Path(self.engine.text().strip()).is_file():
                raise ValueError('Elige un ejecutable de Python válido para el motor DSS.')
        except ValueError as error:
            self.note.setText(str(error))
            return
        dest = QFileDialog.getExistingDirectory(self, 'Guardar datos de precipitación para HEC-HMS', str(self.root))
        if not dest:
            return
        options = satellite_dss.Options(
            basin=basin, event=event, grid=self.grid.currentData(), size=self.size.value(),
            multiplier=self.step.currentData(), rate_after=self.rate.currentData(),
            missing=self.missing.currentData(), classes=self.classes.currentData(),
            reference=self.reference.text(), zr_a=self.zr_a.value(), zr_b=self.zr_b.value(),
            include_buffer=self.buffer.isChecked(), control_minutes=self.control.currentData())
        self.arguments = (self.root, self.manifest, self.frames[self.first.value()-1:self.last.value()],
                          options, Path(dest), self.engine.text().strip())
        self.accept()


def show_result(parent, folder):
    box = QMessageBox(parent)
    box.setWindowTitle('Exportación HEC-DSS completa')
    box.setTextFormat(Qt.PlainText)
    box.setText('Se han verificado el DSS de lluvia, las horas, la malla y los valores.')
    box.setInformativeText(str(folder / 'LluviaRadar.dss'))
    open_dir = box.addButton('Abrir carpeta', QMessageBox.ActionRole)
    guide = box.addButton('Ver instrucciones de HEC-HMS', QMessageBox.ActionRole)
    box.addButton(QMessageBox.Close)
    box.exec_()
    if box.clickedButton() is open_dir:
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))
    elif box.clickedButton() is guide:
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder / 'LEEME_HEC-HMS.txt')))
