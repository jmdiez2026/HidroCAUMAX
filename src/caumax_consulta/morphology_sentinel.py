"""The dated Sentinel-2 catalogue of a Cuenca delineado morphology view."""

from qgis.core import QgsApplication
from qgis.PyQt.QtCore import QDate, QDateTime, QSignalBlocker, Qt
from qgis.PyQt.QtWidgets import QComboBox, QHBoxLayout, QLabel, QSizePolicy, QSpinBox, QWidget

from .morphology_background import sentinel_catalogue_window
from .outlet_sentinel import SENTINEL_MAX_SEARCH_DAYS, SENTINEL_SEARCH_DAYS, SentinelCatalogTask


class SentinelSearchRow(QWidget):
    def __init__(self, dialog, date_label, anchor):
        super().__init__(dialog)
        self.dialog, self.anchor = dialog, anchor
        self.anchor.setMaximumDate(QDateTime.currentDateTimeUtc().date())
        self.anchor.setToolTip('Fecha UTC de referencia de la búsqueda.')
        self.before = self._days('Días antes de la fecha Sentinel-2', SENTINEL_SEARCH_DAYS)
        self.after = self._days('Días después de la fecha Sentinel-2', 0)
        self.images = QComboBox(self)
        self.images.setAccessibleName('Imagen Sentinel-2')
        self.images.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.images.setMinimumContentsLength(10)
        self.images.setPlaceholderText('—')
        self.images.setEnabled(False)
        self.notice = QLabel(self)
        self.notice.setTextFormat(Qt.PlainText)
        self.notice.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(4)
        row.addWidget(date_label)
        row.addWidget(anchor)
        for caption, widget in (('Antes', self.before), ('Después', self.after), ('Imagen', self.images)):
            label = QLabel(caption, self)
            label.setBuddy(widget)
            row.addWidget(label)
            row.addWidget(widget)
        row.addWidget(self.notice, 1)
        self._task = self._completed = self._view = None
        self._scenes = {}
        self._preferred_day = None
        self._limit_days()
        self.anchor.dateChanged.connect(self._inputs_changed)
        self.before.valueChanged.connect(self._inputs_changed)
        self.after.valueChanged.connect(self._inputs_changed)
        self.images.currentIndexChanged.connect(self._select_image)
        date_label.show()
        anchor.show()
        self.hide()

    def _days(self, name, value):
        widget = QSpinBox(self)
        widget.setAccessibleName(name)
        widget.setSuffix(' d')
        widget.setRange(0, SENTINEL_MAX_SEARCH_DAYS - 1)
        widget.setValue(value)
        widget.setMaximumWidth(widget.sizeHint().width())
        widget.setKeyboardTracking(False)
        widget.setToolTip('Hasta 90 días UTC en total, con la fecha elegida incluida.')
        return widget

    def _limit_days(self):
        last = SENTINEL_MAX_SEARCH_DAYS - 1
        with QSignalBlocker(self.before), QSignalBlocker(self.after):
            self.before.setMaximum(last - self.after.value())
            self.after.setMaximum(last - self.before.value())

    def _inputs_changed(self, *_):
        self._limit_days()
        self.dialog.map.refresh()

    @property
    def date(self):
        return self.images.currentData()

    def cancel(self):
        if self._task is not None:
            task, self._task = self._task, None
            task.callback = None
            task.cancel()

    def request(self, bounds, crs_wkt, size):
        try:
            window = sentinel_catalogue_window(bounds, crs_wkt, size)
        except ValueError as error:
            self.unavailable(str(error))
            return
        self._view = bounds, crs_wkt, size
        anchor = self.anchor.date().toString(Qt.ISODate)
        before, after = self.before.value(), self.after.value()
        key = window.bounds, anchor, before, after
        if self._completed == key:
            self.images.setEnabled(bool(self._scenes))
            self._select_image()
            return
        self.cancel()
        self.images.setEnabled(False)
        self._notify('Buscando imágenes Sentinel-2…')
        self.dialog.map.sentinel_catalogue_loading()
        def finish(task, success):
            self._finished(task, success, key)
        self._task = SentinelCatalogTask(anchor, before, window, finish, days_after=after)
        if not QgsApplication.taskManager().addTask(self._task):
            self.unavailable('No se pudo iniciar la búsqueda de imágenes Sentinel-2.')

    def _finished(self, task, success, key):
        if self._task is not task:
            return
        self._task = None
        if not success:
            self.unavailable(task.error or 'Búsqueda de Sentinel-2 cancelada.')
            return
        self._completed = key
        self._scenes = {scene['date']: scene for scene in task.result}
        self._fill_images()
        self._select_image()

    def _fill_images(self):
        with QSignalBlocker(self.images):
            self.images.clear()
            for day in self._scenes:
                self.images.addItem(QDate.fromString(day, Qt.ISODate).toString('dd/MM/yyyy'), day)
            preferred = self.images.findData(self._preferred_day)
            self.images.setCurrentIndex(max(0, preferred) if self._scenes else -1)
        self.images.setEnabled(bool(self._scenes))

    def _select_image(self, *_):
        day = self.date
        if day is None:
            self._notify('Sin imágenes Sentinel-2 en la zona y el intervalo visibles.')
            self.dialog.map.show_sentinel_scene()
            return
        self._preferred_day = day
        count = len(self._scenes)
        self._notify(f'{count} fechas UTC' if count > 1 else '1 fecha UTC')
        self.dialog.map.show_sentinel_scene(self._scenes[day], *self._view)

    def _notify(self, text):
        self.notice.setText(text)
        self.notice.setToolTip(text)

    def unavailable(self, reason):
        self.cancel()
        self._completed = None
        self._scenes.clear()
        self._fill_images()
        self._notify(reason)
        self.dialog.map.show_sentinel_scene()
