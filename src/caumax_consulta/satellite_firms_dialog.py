"""Optional FIRMS context query: no credentials persisted, no pixel labels."""
from qgis.PyQt.QtCore import QDate
from qgis.PyQt.QtWidgets import (QDialog, QVBoxLayout, QFormLayout, QLabel, QDateEdit,
    QComboBox, QLineEdit, QDialogButtonBox)
from qgis.core import QgsTask
from .satellite_fire_sources import FIRMS_SENSORS, fetch_firms_day


class FirmsOptions(QDialog):
    def __init__(self, dates, parent):
        super().__init__(parent)
        self.setWindowTitle('NASA FIRMS · Focos térmicos')
        layout = QVBoxLayout(self)
        note = QLabel('Consulta opcional de un día entre ambas escenas. Los focos son evidencia '
                      'contextual de resolución más gruesa; no clasifican directamente los píxeles. '
                      'Introduce una MAP_KEY gratuita de NASA FIRMS (no se guarda).')
        note.setWordWrap(True)
        layout.addWidget(note)
        form = QFormLayout()
        self.day = QDateEdit(QDate.fromString(dates[-1], 'yyyy-MM-dd'))
        self.day.setCalendarPopup(True)
        self.day.setDateRange(QDate.fromString(dates[0], 'yyyy-MM-dd'), QDate.fromString(dates[-1], 'yyyy-MM-dd'))
        self.sensor = QComboBox(); self.sensor.addItems(FIRMS_SENSORS)
        self.key = QLineEdit(); self.key.setEchoMode(QLineEdit.Password)
        form.addRow('Fecha UTC', self.day); form.addRow('Sensor / archivo', self.sensor); form.addRow('MAP_KEY', self.key)
        layout.addLayout(form)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setEnabled(False)
        self.key.textChanged.connect(lambda value: buttons.button(QDialogButtonBox.Ok).setEnabled(bool(value.strip())))
        buttons.accepted.connect(self.accept); buttons.rejected.connect(self.reject); layout.addWidget(buttons)


class FirmsTask(QgsTask):
    def __init__(self, bbox, day, sensor, key, callback):
        super().__init__('HidroCAUMAX · NASA FIRMS', QgsTask.CanCancel)
        self.bbox, self.day, self.sensor, self._key = bbox, day, sensor, key
        self.callback, self.rows, self.error = callback, [], ''

    def run(self):
        try:
            if self.isCanceled():
                return False
            self.rows = fetch_firms_day(self.bbox, self.day, self._key, source=self.sensor)
            return not self.isCanceled()
        except Exception:
            self.error = 'No se pudo consultar NASA FIRMS. Comprueba conexión, clave, fecha y sensor.'
            return False
        finally:
            self._key = None

    def finished(self, ok):
        callback, self.callback = self.callback, None
        if callback is not None:
            callback(self, ok)


class EmsTask(QgsTask):
    def __init__(self, code, dates, bbox, callback):
        super().__init__('HidroCAUMAX · Copernicus EMS', QgsTask.CanCancel)
        self.code, self.dates, self.bbox, self.callback = code, dates, bbox, callback
        self.rows, self.error = [], ''

    def run(self):
        from .satellite_fire_reference import ems_products
        try:
            self.rows = ems_products(self.code, self.dates, self.bbox, self.isCanceled)
            return not self.isCanceled()
        except (ValueError, RuntimeError) as error:
            self.error = str(error); return False
        except InterruptedError:
            return False

    def finished(self, ok):
        callback, self.callback = self.callback, None
        if callback is not None:
            callback(self, ok)


class FireCataloguesTask(QgsTask):
    """Run bounded public catalogue lookups outside the Qt GUI thread."""
    def __init__(self, dates, bbox, callback):
        super().__init__('HidroCAUMAX · Catálogos de incendios', QgsTask.CanCancel)
        self.dates, self.bbox, self.callback = dates, bbox, callback
        self.rows, self.error = [], ''

    def run(self):
        from .satellite_fire_catalogues import query_catalogues
        try:
            self.rows = query_catalogues(self.dates,self.bbox,cancel=self.isCanceled,progress=self.setProgress)
            return not self.isCanceled()
        except (ValueError,TypeError,RuntimeError) as error:
            self.error = str(error); return False
        except InterruptedError:
            return False

    def finished(self, ok):
        callback, self.callback = self.callback, None
        if callback is not None:
            callback(self, ok)
