"""Add basin access and verified PDF opening to CAUMAX's own flow dialog.

CAUMAX functions, globals, and installed files are never modified. Only the
original report slot on each observed dialog is temporarily replaced, with
an equivalent function using a private globals dictionary for that call.
"""
from dataclasses import dataclass
import functools
import math
import os
from pathlib import Path
import sys
import types
from typing import Optional, Union

from osgeo import gdal, osr
from qgis.PyQt.QtCore import QObject, QEvent, QSize, QTimer, Qt, QUrl
from qgis.PyQt.QtGui import QDesktopServices, QFont, QFontInfo, QIcon, QImage, QPixmap
from qgis.PyQt.QtWidgets import (
    QApplication, QBoxLayout, QComboBox, QDialog, QGridLayout, QHBoxLayout,
    QLabel, QLineEdit, QPushButton, QSizePolicy,
)
from qgis.core import (
    Qgis, QgsCoordinateReferenceSystem, QgsMessageLog, QgsRasterLayer,
)

from .grid import cell_at_point
from .native_point_selector import restore_point_selector, style_point_selector
from .native_dialog_resize import SNZI_FOOTER_HEIGHT


BUTTON_NAME = 'btnCuencaHidrograficaAuxiliar'
_FOOTER_HEIGHT_SCALE = 1.10
_BLUE_BUTTON_HEIGHT_SCALE = 1.20
LOGO_PATH = Path(__file__).resolve().parent / 'assets' / 'gea_uva.png'
ANALYSIS_BUTTON_COLORS = '''
QPushButton { background-color: #174A79; color: #FFFFFF; }
QPushButton:hover { background-color: #205989; }
QPushButton:pressed { background-color: #11395F; }
QPushButton:disabled { background-color: #405D79; color: #DFE8F0; }
'''
BASIN_ANALYSIS_ACCENT = '''
QPushButton:enabled { color: #00E5FF; border-color: #00E5FF; }
QPushButton:enabled:hover { border-color: #9AF7FF; }
QPushButton:enabled:pressed { border-color: #00BCD4; }
QPushButton:enabled:focus { border-color: #C4FBFF; }
QPushButton:disabled { color: #86CFD8; border-color: #6DABB8; }
'''
BUTTON_STYLE = '''
QPushButton { border: 1px solid #12395F; border-radius: 3px; padding: 0px 9px; }
''' + ANALYSIS_BUTTON_COLORS + BASIN_ANALYSIS_ACCENT


def _gea_state_icon(logo):
    """Provide an explicitly muted, translucent icon for disabled buttons."""
    icon = QIcon()
    icon.addPixmap(logo, QIcon.Normal, QIcon.Off)
    image = logo.toImage().convertToFormat(QImage.Format_ARGB32)
    for y in range(image.height()):
        for x in range(image.width()):
            color = image.pixelColor(x, y)
            if color.alpha() == 0:
                continue
            luminance = round(0.2126 * color.red() + 0.7152 * color.green()
                              + 0.0722 * color.blue())
            # Cool grey with reduced contrast and opacity, preserving the logo.
            shade = round(0.40 * luminance + 0.60 * 190)
            color.setRed(max(0, min(255, shade - 5)))
            color.setGreen(max(0, min(255, shade)))
            color.setBlue(max(0, min(255, shade + 7)))
            color.setAlpha(round(color.alpha() * 0.57))
            image.setPixelColor(x, y, color)
    icon.addPixmap(QPixmap.fromImage(image), QIcon.Disabled, QIcon.Off)
    return icon


def _set_gea_icon(button):
    """Add the existing GEA image without replacing a native button or its slots."""
    logo = QPixmap(str(LOGO_PATH))
    if logo.isNull():
        return
    height = max(1, min(button.fontMetrics().height(), button.sizeHint().height() - 4))
    button.setIcon(_gea_state_icon(logo))
    button.setIconSize(QSize(max(1, round(height * logo.width() / logo.height())), height))


class _LogoBasinButton(QPushButton):
    """Keep the existing label and logo proportions in the taller footer."""
    SCALE = 1.10
    HEIGHT_SCALE = 1.10

    def __init__(self, text, parent=None):
        self._reference_button = None
        self._reference_height = 0
        self._logo = QPixmap()
        super().__init__(text, parent)
        self.setProperty(SNZI_FOOTER_HEIGHT, True)

    def match_reference_button(self, button, height):
        self._reference_button = button
        self._reference_height = height
        button.installEventFilter(self)
        self._update_relative_size()

    def _update_relative_size(self):
        try:
            if self._reference_button is None:
                return
            font = QFont(self._reference_button.font())
            points = font.pointSizeF()
            if points <= 0:
                points = QFontInfo(font).pointSizeF()
            font.setPointSizeF(points * self.SCALE)
            self.setFont(font)
            original_height = max(1, round(self._reference_height * self.SCALE))
            existing_height = round(round(original_height * self.HEIGHT_SCALE) * _FOOTER_HEIGHT_SCALE)
            self.setFixedHeight(max(1, round(existing_height * _BLUE_BUTTON_HEIGHT_SCALE)))
            if not self._logo.isNull():
                height = max(1, min(self.fontMetrics().height(), original_height - 4))
                width = max(1, round(height * self._logo.width() / self._logo.height()))
                self.setIconSize(QSize(width, height))
            # Native Qt painting keeps the font unchanged; the width includes
            # the complete label, logo, spacing and stylesheet padding.
            self.setMinimumWidth(super().sizeHint().width())
            self.updateGeometry()
        except RuntimeError:
            # A queued callback may outlive an already closed native dialog.
            return

    def eventFilter(self, watched, event):
        if event.type() in (QEvent.FontChange, QEvent.StyleChange):
            QTimer.singleShot(0, self._update_relative_size)
        return super().eventFilter(watched, event)

    def install_logo(self):
        """Load the logo and reserve enough width for it and the full label."""
        try:
            if not self._logo.isNull():
                return
            logo = QPixmap(str(LOGO_PATH))
            if logo.isNull():
                return
            self._logo = logo
            self.setIcon(_gea_state_icon(logo))
            self._update_relative_size()
        except RuntimeError:
            # A queued callback may outlive an already closed native dialog.
            return


@dataclass(frozen=True)
class NativeQuery:
    flow: Optional[float]
    period: Optional[Union[int, float]]
    x: float
    y: float
    crs: QgsCoordinateReferenceSystem
    directions_path: str
    dem_path: str
    layername: str
    layer_id: str = ''
    flow_layer_path: str = ''
    cell: object = None
    source_kind: str = 'caumax_raster'
    rational_context: object = None


def _number(text):
    text = str(text).strip().replace('\u00a0', '').replace(' ', '')
    if ',' in text:
        text = text.replace('.', '').replace(',', '.')
    try:
        value = float(text)
    except (TypeError, ValueError, OverflowError) as error:
        raise ValueError('El resultado de CAUMAX no contiene un número válido.') from error
    if not math.isfinite(value):
        raise ValueError('El resultado de CAUMAX no es finito.')
    return value


def native_module(dialog):
    """Resolve an actual loaded MaxFlowDialog class, not a window title."""
    for name, module in tuple(sys.modules.items()):
        if module is None or not name.endswith('.maxflowdialog'):
            continue
        cls = getattr(module, 'MaxFlowDialog', None)
        if isinstance(cls, type) and isinstance(dialog, cls):
            return module
    return None


def _layers_module(module):
    package = module.__name__.rsplit('.', 1)[0]
    layers = sys.modules.get(package + '.layers')
    if layers is None:
        raise ValueError('No se encuentra la configuración activa de capas de CAUMAX.')
    if not all(hasattr(layers, name) for name in ('getLayerPath', 'MDT', 'FLOWDIRS')):
        raise ValueError('La versión de CAUMAX no expone sus capas de cálculo.')
    return layers


def _native_grid_at_point(dem_path, directions_path, x, y, point_crs):
    """Check the *actual* DEM/D8 grid before launching an asynchronous basin.

    This only reads georeferencing and one sample. A rational custom 25/5 m
    dataset may cover a different area from the official 500 m flow map.
    Do not move the click, resample any D8 codes, or change CAUMAX settings.
    """
    dem = directions = None
    try:
        dem = gdal.Open(str(dem_path).split('|', 1)[0], gdal.GA_ReadOnly)
        directions = gdal.Open(str(directions_path).split('|', 1)[0], gdal.GA_ReadOnly)
        if dem is None or directions is None or not dem.RasterCount or not directions.RasterCount:
            return False
        if ((dem.RasterXSize, dem.RasterYSize) !=
                (directions.RasterXSize, directions.RasterYSize)):
            return False
        geo_dem, geo_d8 = dem.GetGeoTransform(), directions.GetGeoTransform()
        if not all(math.isclose(float(a), float(b), abs_tol=1e-7, rel_tol=0)
                   for a, b in zip(geo_dem, geo_d8)):
            return False
        source, dem_crs, d8_crs = (osr.SpatialReference() for _ in range(3))
        if (source.ImportFromWkt(point_crs.toWkt()) != 0 or
                dem_crs.ImportFromWkt(dem.GetProjectionRef() or '') != 0 or
                d8_crs.ImportFromWkt(directions.GetProjectionRef() or '') != 0 or
                not dem_crs.IsSame(d8_crs)):
            return False
        source.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
        dem_crs.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
        px, py = osr.CoordinateTransformation(source, dem_crs).TransformPoint(
            float(x), float(y))[:2]
        inverse = gdal.InvGeoTransform(geo_dem)
        if inverse is None:
            return False
        col, row = gdal.ApplyGeoTransform(inverse, px, py)
        col, row = math.floor(col), math.floor(row)
        if not (0 <= col < dem.RasterXSize and 0 <= row < dem.RasterYSize):
            return False
        for dataset in (dem, directions):
            band = dataset.GetRasterBand(1)
            value = band.ReadAsArray(col, row, 1, 1)
            if value is None or not math.isfinite(float(value[0, 0])):
                return False
            nodata = band.GetNoDataValue()
            if nodata is not None and float(value[0, 0]) == float(nodata):
                return False
            if (not band.GetMaskFlags() & gdal.GMF_ALL_VALID
                    and band.GetMaskBand().ReadAsArray(col, row, 1, 1)[0, 0] == 0):
                return False
        return True
    except (OSError, RuntimeError, ValueError, TypeError, OverflowError):
        return False
    finally:
        dem = directions = None


def _effective_raster_paths(layers, x, y, point_crs):
    """Use only the *original* CAUMAX raster pair in maximum-flow queries.

    The native CAUMAX `Configurar capas de cálculo` menu controls the
    *rational method*. Its customized 25/5 m MDT and D8 may be cropped, even
    when the selected river point falls within those rasters. This bridge
    deliberately never borrows them for `Mapa de caudales máximos`.

    Resolve the original files from CAUMAX's own immutable defaults, validate
    their common grid and coverage, and leave CAUMAX's active layer settings
    entirely untouched. No 25/5 m fallback or implicit reconfiguration.
    """
    defaults = getattr(layers, '_defaultLayerPaths', None)
    if not isinstance(defaults, dict):
        raise ValueError('CAUMAX no expone las rutas de su MDT y D8 originales. '
                         'No se usarán capas personalizadas en Mapa de caudales máximos.')
    dem_path, d8_path = defaults.get(layers.MDT), defaults.get(layers.FLOWDIRS)
    if not all(isinstance(path, (str, os.PathLike)) and os.fspath(path)
               for path in (dem_path, d8_path)):
        raise ValueError('Falta el MDT o el D8 original de CAUMAX; '
                         'comprueba la instalación de CAUMAX.')
    original = (os.fspath(dem_path), os.fspath(d8_path))
    if not _native_grid_at_point(*original, x, y, point_crs):
        raise ValueError('El punto consultado no está cubierto por una pareja '
                         'válida de MDT y D8 originales de CAUMAX. '
                         'No se sustituirán por capas configuradas para '
                         'Método racional.')
    return original


def make_native_query(dialog, module=None):
    """Freeze the successful native query; edited input fields are only checked.

    x/y always come from lastValidPoint, never from subsequently edited text.
    Cell metadata is optional and does not move or round that native point.
    """
    module = native_module(dialog) if module is None else module
    if module is None or not dialog.btnReport.isEnabled():
        raise ValueError('Primero consulta un caudal válido en CAUMAX.')
    point = getattr(dialog, 'lastValidPoint', None)
    if point is None:
        raise ValueError('Todavía no existe un punto consultado válido.')
    x, y = float(point.x()), float(point.y())
    if not math.isfinite(x) or not math.isfinite(y):
        raise ValueError('El punto consultado no tiene coordenadas válidas.')
    for entered, actual in ((dialog.txtX.text(), x), (dialog.txtY.text(), y)):
        if not math.isclose(_number(entered), actual, rel_tol=0, abs_tol=1e-7):
            raise ValueError('Las coordenadas han cambiado: vuelve a pulsar Consultar.')
    selected = [(button, key) for button, key in dialog.buttonsAndLayers.items()
                if button.isChecked()]
    if len(selected) != 1:
        raise ValueError('Selecciona un único periodo de retorno y consulta el caudal.')
    button, layer_key = selected[0]
    period_value = _number(dialog.txtResultReturnPeriod.text())
    if not period_value.is_integer() or period_value not in (2, 5, 10, 25, 100, 500):
        raise ValueError('El periodo de retorno consultado no es válido.')
    period = int(period_value)
    if _number(button.text()) != period:
        raise ValueError('El periodo de retorno ha cambiado: vuelve a pulsar Consultar.')
    flow = _number(dialog.txtResultFlow.text())
    layers = _layers_module(module)
    expected = getattr(layers, f'FLOW_{period}', None)
    if expected is not None and expected != layer_key:
        raise ValueError('La capa seleccionada no coincide con el periodo consultado.')
    get_layer = getattr(module, 'getLayer', None) or getattr(layers, 'getLayer', None)
    if not callable(get_layer):
        raise ValueError('CAUMAX no expone la capa del caudal consultado.')
    raster = get_layer(layer_key)
    if not isinstance(raster, QgsRasterLayer) or not raster.isValid():
        raise ValueError('La capa ráster del caudal consultado no es válida.')
    crs = QgsCoordinateReferenceSystem(raster.crs())
    if not crs.isValid():
        raise ValueError('La capa consultada no tiene un sistema de referencia válido.')
    cell = None
    extent = raster.extent()
    try:
        cell = cell_at_point(x, y, extent.xMinimum(), extent.yMinimum(),
                             extent.xMaximum(), extent.yMaximum(),
                             raster.width(), raster.height())
    except ValueError:
        # The successful native query remains authoritative. A cell estimate
        # must not silently replace its point with another point.
        pass
    selected_dem, selected_d8 = _effective_raster_paths(layers, x, y, crs)
    return NativeQuery(
        flow, period, x, y, crs,
        selected_d8, selected_dem,
        raster.name(), raster.id(), raster.source(), cell,
    )


class _ReportCapture:
    def __init__(self):
        self.selected = []
        self.exports = []


class _FileDialogProxy:
    def __init__(self, original, capture):
        self.original, self.capture = original, capture

    def getSaveFileName(self, *args, **kwargs):
        result = self.original.getSaveFileName(*args, **kwargs)
        if result and result[0]:
            self.capture.selected.append(os.fspath(result[0]))
        return result

    def __getattr__(self, name):
        return getattr(self.original, name)


class _ExporterProxy:
    def __init__(self, exporter, capture):
        self.exporter, self.capture = exporter, capture

    def exportToPdf(self, filename, *args, **kwargs):
        result = self.exporter.exportToPdf(filename, *args, **kwargs)
        self.capture.exports.append((os.fspath(filename), result))
        return result

    def __getattr__(self, name):
        return getattr(self.exporter, name)


class _ExporterFactory:
    def __init__(self, original, capture):
        self.original, self.capture = original, capture

    def __call__(self, *args, **kwargs):
        return _ExporterProxy(self.original(*args, **kwargs), self.capture)

    def __getattr__(self, name):
        return getattr(self.original, name)


def _clone_report(original, capture):
    function = getattr(original, '__func__', None)
    owner = getattr(original, '__self__', None)
    if not isinstance(function, types.FunctionType) or owner is None:
        raise ValueError('El informe de esta versión de CAUMAX no es compatible con la apertura automática.')
    namespace = function.__globals__.copy()
    if ('QFileDialog' not in namespace or 'QgsLayoutExporter' not in namespace
            or not {'QFileDialog', 'QgsLayoutExporter'}.issubset(function.__code__.co_names)):
        raise ValueError('El informe de esta versión de CAUMAX no expone el exportador esperado.')
    namespace['QFileDialog'] = _FileDialogProxy(namespace['QFileDialog'], capture)
    namespace['QgsLayoutExporter'] = _ExporterFactory(namespace['QgsLayoutExporter'], capture)
    clone = types.FunctionType(function.__code__, namespace, function.__name__,
                               function.__defaults__, function.__closure__)
    clone.__kwdefaults__ = (None if function.__kwdefaults__ is None
                           else function.__kwdefaults__.copy())
    clone.__annotations__ = function.__annotations__.copy()
    clone.__dict__.update(function.__dict__)
    clone.__module__, clone.__qualname__ = function.__module__, function.__qualname__
    clone.__doc__ = function.__doc__
    return types.MethodType(clone, owner)


def _canonical(path):
    return os.path.normcase(os.path.realpath(os.path.abspath(path)))


def report_with_auto_open(original, notify=lambda text: None,
                          allow_open=lambda: True, opener=None):
    """Return a targeted Qt slot preserving the original report implementation.

    opener is injectable for isolated tests. A selected destination, exporter
    Success and a real %PDF header are all required; old files never suffice.
    """
    _clone_report(original, _ReportCapture())  # Check compatibility before disconnecting.

    @functools.wraps(original)
    def wrapped(_checked=False):
        capture = _ReportCapture()
        try:
            clone = _clone_report(original, capture)
            result = clone()
            exporter_class = original.__func__.__globals__['QgsLayoutExporter']
            if allow_open() and capture.selected:
                selected = {_canonical(path) for path in capture.selected}
                for path, status in reversed(capture.exports):
                    if status != exporter_class.Success or _canonical(path) not in selected:
                        continue
                    try:
                        with open(path, 'rb') as pdf:
                            valid = pdf.read(4) == b'%PDF'
                    except OSError:
                        valid = False
                    if valid:
                        opened = (opener or QDesktopServices.openUrl)(QUrl.fromLocalFile(os.path.abspath(path)))
                        if opened is False:
                            notify('El PDF está guardado, pero el sistema no ha podido abrir su visor: ' + os.path.abspath(path))
                        break
            return result
        except Exception as error:
            notify('No se ha podido completar el informe de CAUMAX: ' + str(error))
            return None

    return wrapped


def _pack_native_grid_row(grid, widgets, *, stretch_before=(), spacing=4):
    """Move native controls into one reversible, compact left-to-right row."""
    if (not isinstance(grid, QGridLayout)
            or any(widget is None or grid.indexOf(widget) < 0 for widget in widgets)):
        return None
    positions = [(widget, grid.getItemPosition(grid.indexOf(widget)),
                  grid.itemAt(grid.indexOf(widget)).alignment()) for widget in widgets]
    first_row = min(position[0] for _, position, _ in positions)
    first_column = min(position[1] for _, position, _ in positions)
    last_row = max(position[0] + position[2] for _, position, _ in positions)
    last_column = max(position[1] + position[3] for _, position, _ in positions)
    row = QHBoxLayout()
    row.setContentsMargins(0, 0, 0, 0)
    row.setSpacing(spacing)
    for widget in widgets:
        if widget in stretch_before:
            row.addStretch(1)
        grid.removeWidget(widget)
        row.addWidget(widget)
    grid.addLayout(row, first_row, first_column,
                   last_row - first_row, last_column - first_column)
    grid.invalidate()
    return grid, row, positions


def _restore_native_grid_rows(rows):
    for grid, row, positions in reversed(rows):
        try:
            if grid is None or row is None:
                continue
            while row.count():
                row.takeAt(0)
            grid.removeItem(row)
            row.deleteLater()
            for widget, position, alignment in positions:
                grid.addWidget(widget, *position, alignment)
            grid.invalidate()
        except RuntimeError:
            continue


def _remember_widget_size(widget, constraints):
    constraints.append((widget, widget.minimumSize(), widget.maximumSize(), widget.sizePolicy(),
                        widget.property(SNZI_FOOTER_HEIGHT)))


def _restore_widget_sizes(constraints):
    for widget, minimum, maximum, policy, footer_property in reversed(constraints):
        try:
            widget.setMinimumSize(0, 0)
            widget.setMaximumSize(maximum)
            widget.setMinimumSize(minimum)
            widget.setSizePolicy(policy)
            widget.setProperty(SNZI_FOOTER_HEIGHT, footer_property)
        except RuntimeError:
            continue


def _compact_native_dialog_controls(dialog):
    """Align river search and map coordinates like the rational dialog."""
    packed_rows, size_constraints = [], []
    point_style = None

    name = next((label for label in dialog.findChildren(QLabel)
                 if label.text().strip().rstrip(':').casefold() == 'nombre'), None)
    river = dialog.findChild(QComboBox, 'comboRiverName')
    zoom = dialog.findChild(QPushButton, 'btnZoomToRiverName')
    if name is not None and river is not None and zoom is not None:
        grid = name.parentWidget().layout()
        if isinstance(grid, QGridLayout) and all(grid.indexOf(widget) >= 0
                                                  for widget in (name, river, zoom)):
            for widget in (river, zoom):
                _remember_widget_size(widget, size_constraints)
            river.ensurePolished()
            zoom.ensurePolished()
            text_width = river.fontMetrics().horizontalAdvance(river.currentText()) + 38
            river_width = max(145, min(220, text_width))
            river.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Fixed)
            river.setFixedWidth(river_width)
            zoom.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Fixed)
            zoom.setFixedHeight(river.sizeHint().height())
            zoom.setProperty(SNZI_FOOTER_HEIGHT, True)
            packed = _pack_native_grid_row(grid, (name, river, zoom), spacing=4)
            if packed is not None:
                packed_rows.append(packed)

    x_label = dialog.findChild(QLabel, 'label_3')
    y_label = dialog.findChild(QLabel, 'label_4')
    x_field = dialog.findChild(QLineEdit, 'txtX')
    y_field = dialog.findChild(QLineEdit, 'txtY')
    picker = dialog.findChild(QPushButton, 'btnGetPoint')
    if all(widget is not None for widget in (x_label, y_label, x_field, y_field, picker)):
        grid = x_field.parentWidget().layout()
        if isinstance(grid, QGridLayout) and all(grid.indexOf(widget) >= 0
                                                  for widget in (x_label, y_label,
                                                                 x_field, y_field, picker)):
            for widget in (x_field, y_field, picker):
                _remember_widget_size(widget, size_constraints)
            requested_width = max(
                110,
                x_field.fontMetrics().horizontalAdvance('9999999,99999999') + 12,
                y_field.fontMetrics().horizontalAdvance('9999999,99999999') + 12,
                x_field.fontMetrics().horizontalAdvance(x_field.text()) + 10,
                y_field.fontMetrics().horizontalAdvance(y_field.text()) + 10,
            )
            # Keep the one-line X/Y/map row inside the existing query dialog.
            # The line edits remain editable; long coordinates can be scrolled.
            width = min(142, requested_width)
            for field in (x_field, y_field):
                field.setFixedWidth(width)
            picker.ensurePolished()
            point_style = style_point_selector(picker)
            picker.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Fixed)
            picker.setFixedHeight(max(x_field.sizeHint().height(), y_field.sizeHint().height(),
                                      round(picker.sizeHint().height() * .95)))
            picker.setProperty(SNZI_FOOTER_HEIGHT, True)
            packed = _pack_native_grid_row(
                grid, (x_label, x_field, y_label, y_field, picker),
                stretch_before=(picker,), spacing=4)
            if packed is not None:
                packed_rows.append(packed)

    return packed_rows, size_constraints, (picker, point_style) if point_style is not None else None


def _compact_flow_window(binding):
    """Reflow the native four-group form without replacing its controls."""
    d = binding.dialog
    result = d.txtResultFlow.parentWidget().layout()
    footer = binding.layout
    picker = d.findChild(QPushButton, 'btnGetPoint')
    point = next(((grid, row) for grid, row, _ in binding.packed_rows
                  if picker is not None and row.indexOf(picker) >= 0), None)
    if (not point or not isinstance(result, QHBoxLayout) or result.count() != 4
            or result.indexOf(d.txtResultReturnPeriod) < 0
            or any(result.itemAt(i).widget() is None for i in range(4))
            or len(binding.footer_constraints) != 3):
        return False
    grid, row = point
    saved = []
    margins = []
    for layout in (d.layout(), grid, result, footer, getattr(d, 'gridLayout', None),
                   getattr(d, 'gridLayout_2', None)):
        if layout is not None:
            margins.append((layout, layout.contentsMargins(), layout.spacing()))
            layout.setContentsMargins(*( (6, 5, 6, 5) if layout is d.layout() else (3, 2, 3, 2) ))
            layout.setSpacing(3)
    row.removeWidget(picker)
    grid.addWidget(picker, 2, 0, 1, -1, Qt.AlignRight)
    for box in (result, footer):
        items = [box.takeAt(0) for _ in range(box.count())]
        compact = QGridLayout()
        compact.setContentsMargins(0, 0, 0, 0)
        compact.setSpacing(3)
        widgets = [item.widget() for item in items if item.widget() is not None]
        for i, widget in enumerate(widgets):
            compact.addWidget(widget, i // 2, i % 2)
        compact.setColumnStretch(1, 1)
        box.addLayout(compact)
        saved.append((box, compact, items))
    binding.compact_state = (saved, margins, grid, picker)
    return True


def _restore_flow_window(binding):
    saved, margins, grid, picker = binding.compact_state
    grid.removeWidget(picker)
    for box, compact, items in saved:
        while compact.count():
            compact.takeAt(0)
        box.removeItem(compact)
        compact.deleteLater()
        for item in items:
            box.addItem(item)
    for layout, old, spacing in margins:
        layout.setContentsMargins(old)
        layout.setSpacing(spacing)


@dataclass
class _Binding:
    dialog: object
    module: object
    button: object
    layout: object
    connections: list
    original_report: object = None
    wrapper: object = None
    query: object = None
    query_dirty: bool = False
    settle_pending: bool = False
    observed_signature: object = None
    auto_reselection: bool = False
    reselect_connections: list = None
    footer_constraints: tuple = ()
    packed_rows: tuple = ()
    widget_constraints: tuple = ()
    point_picker_state: object = None
    original_dialog_size: object = None
    resized_dialog_size: object = None
    compact_state: object = None
    opening_pending: bool = True


class CaumaxBridge(QObject):
    """Watch native MaxFlowDialog instances; start/stop are idempotent."""
    def __init__(self, iface, on_basin_requested, on_query_started=None):
        super().__init__(iface.mainWindow())
        self.iface = iface
        self.on_basin_requested = on_basin_requested
        self.on_query_started = on_query_started
        self._running = False
        self._bindings = {}
        self._notified = set()
        self._timer = QTimer(self)
        self._timer.setInterval(250)
        self._timer.timeout.connect(self.scan)

    def _notify(self, message):
        if message in self._notified:
            return
        self._notified.add(message)
        QgsMessageLog.logMessage(message, 'CAUMAX · Consulta', Qgis.Info)
        try:
            self.iface.messageBar().pushMessage('CAUMAX', message, level=Qgis.Info, duration=8)
        except (AttributeError, RuntimeError):
            pass

    def start(self):
        if self._running:
            return
        self._running = True
        self.scan()
        self._timer.start()

    def stop(self):
        self._running = False
        self._timer.stop()
        for key in tuple(self._bindings):
            self._detach(key)

    @staticmethod
    def _report_layout(dialog):
        layouts = [dialog.layout()] + dialog.findChildren(QBoxLayout)
        for layout in layouts:
            if isinstance(layout, QBoxLayout) and layout.indexOf(dialog.btnReport) >= 0:
                return layout
        return None

    def scan(self):
        if not self._running:
            return
        for key, binding in tuple(self._bindings.items()):
            try:
                self._sync(key)
            except RuntimeError:
                self._detach(key)
        for dialog in QApplication.topLevelWidgets():
            try:
                if (not isinstance(dialog, QDialog) or not dialog.isVisible()
                        or id(dialog) in self._bindings):
                    continue
                module = native_module(dialog)
                if module is None:
                    continue
                required = ('btnReport', 'btnCalculate', 'buttonsAndLayers',
                            'txtResultFlow', 'txtResultReturnPeriod', 'txtX', 'txtY')
                if not all(hasattr(dialog, name) for name in required):
                    self._notify('La ventana de consulta de esta versión de CAUMAX no es compatible con la ampliación.')
                    continue
                if dialog.findChild(QPushButton, BUTTON_NAME) is not None:
                    continue
                self._attach(dialog, module)
            except RuntimeError:
                continue

    def _attach(self, dialog, module):
        layout = self._report_layout(dialog)
        if layout is None:
            self._notify('No se encuentra la botonera de consulta de CAUMAX; se conserva la ventana original.')
            return
        original_dialog_size = dialog.size()
        try:
            packed_rows, widget_constraints, point_picker_state = _compact_native_dialog_controls(dialog)
        except (AttributeError, RuntimeError, TypeError, ValueError):
            packed_rows, widget_constraints, point_picker_state = (), (), None
        button = _LogoBasinButton('SNCZI-Análisis Cuenca', dialog)
        button.setObjectName(BUTTON_NAME)
        button.setStyleSheet(BUTTON_STYLE)
        button.setToolTip('Delimitar la cuenca del último punto consultado correctamente en CAUMAX')
        button.setEnabled(False)
        native_buttons = tuple(control for name in ('btnReport', 'btnCalculate', 'btnClose')
                               if isinstance(control := getattr(dialog, name, None), QPushButton)
                               and layout.indexOf(control) >= 0)
        heights = tuple(control.height() if control.isVisible() else control.sizeHint().height()
                        for control in native_buttons)
        button.match_reference_button(dialog.btnReport, max(heights, default=dialog.btnReport.sizeHint().height()))
        footer_constraints = tuple((control, control.minimumSize(), control.maximumSize(),
                                    control.sizePolicy(), layout.itemAt(layout.indexOf(control)).alignment())
                                   for control in native_buttons)
        for control, _minimum, _maximum, _policy, alignment in footer_constraints:
            control.setProperty(SNZI_FOOTER_HEIGHT, True)
            layout.setAlignment(control, (alignment & ~Qt.AlignVertical_Mask) | Qt.AlignVCenter)
        layout.insertWidget(layout.indexOf(dialog.btnReport), button, alignment=Qt.AlignVCenter)
        key = id(dialog)
        binding = _Binding(
            dialog, module, button, layout, [], footer_constraints=footer_constraints,
            packed_rows=tuple(packed_rows), widget_constraints=tuple(widget_constraints),
            point_picker_state=point_picker_state, original_dialog_size=original_dialog_size)
        self._bindings[key] = binding
        dialog.btnReport.installEventFilter(self)

        def connect(signal, slot):
            signal.connect(slot)
            binding.connections.append((signal, slot))

        connect(button.clicked, lambda _checked=False, key=key: self._request(key))
        connect(dialog.finished, lambda *_args, key=key: self._detach(key))
        connect(dialog.destroyed, lambda *_args, key=key: self._detach(key))
        for widget in (dialog.txtX, dialog.txtY):
            connect(widget.textChanged, lambda *_args, key=key: self._begin_query(key))
        for widget in (dialog.txtResultFlow, dialog.txtResultReturnPeriod):
            connect(widget.textChanged, lambda *_args, key=key: self._sync(key))
        for radio in dialog.buttonsAndLayers:
            connect(radio.toggled, lambda *_args, key=key: self._sync(key))
        # A manual click can enter a nested dialog before clicked is delivered.
        connect(dialog.btnCalculate.pressed, lambda: setattr(binding, 'opening_pending', False))
        connect(dialog.btnCalculate.clicked, lambda *_args, key=key: self._begin_query(key))
        try:
            original = dialog.createReport
            wrapper = report_with_auto_open(
                original, self._notify,
                allow_open=lambda key=key: self._running and key in self._bindings,
            )
            # Never disconnect unrelated plugins' or CAUMAX's other slots.
            dialog.btnReport.clicked.disconnect(original)
            try:
                dialog.btnReport.clicked.connect(wrapper)
            except Exception:
                dialog.btnReport.clicked.connect(original)
                raise
            binding.original_report, binding.wrapper = original, wrapper
        except (AttributeError, TypeError, ValueError, RuntimeError) as error:
            self._notify('Se conserva el informe original: ' + str(error))
        # A newly opened native query is a new point context, even if CAUMAX
        # filled its coordinates before this bridge attached to the window.
        self._begin_query(key)
        QTimer.singleShot(0, lambda key=key: self._finish_attachment_layout(key))
        # A project opener restores its point and period synchronously after
        # scan(). Give it precedence over any defaults in the native form.
        QTimer.singleShot(0, lambda: self._calculate_on_open(binding))

    def calculate_restored_flow(self, dialog):
        """Consult the official Q(T) raster once, after restoring X/Y and T."""
        binding = self._bindings.get(id(dialog))
        return binding is not None and self._calculate_on_open(binding)

    def _calculate_on_open(self, binding):
        dialog = binding.dialog
        if (not self._running or self._bindings.get(id(dialog)) is not binding
                or not binding.opening_pending):
            return False
        try:
            if not dialog.isVisible() or not dialog.btnCalculate.isEnabled():
                return False
            if dialog.btnReport.isEnabled():
                return True  # CAUMAX has already calculated the current point.
            if not all(math.isfinite(float(field.text())) for field in (dialog.txtX, dialog.txtY)):
                return False
            selected = [button for button in dialog.buttonsAndLayers if button.isChecked()]
            if len(selected) != 1 or _number(selected[0].text()) not in (2, 5, 10, 25, 100, 500):
                return False
            # A native lookup may open a modal message box and reenter Qt.
            binding.opening_pending = False
            dialog.btnCalculate.click()
            return dialog.btnReport.isEnabled()
        except (AttributeError, RuntimeError, TypeError, ValueError, OverflowError):
            return False

    def _finish_attachment_layout(self, key):
        binding = self._bindings.get(key)
        if binding is None:
            return
        try:
            button = binding.button
            button.install_logo()
            if binding.compact_state is not None:
                return
            if _compact_flow_window(binding):
                dialog = binding.dialog
                button.SCALE = 1.0
                button._update_relative_size()
                height = max(25, button.fontMetrics().height() + 10)
                button.setFixedHeight(height)
                for control, *_ in binding.footer_constraints:
                    control.setFixedHeight(height)
                dialog.layout().invalidate()
                dialog.layout().activate()
                def settle():
                    if self._bindings.get(key) is not binding:
                        return
                    try:
                        dialog.layout().activate()
                        dialog.resize(max(360, dialog.minimumSizeHint().width()), dialog.sizeHint().height())
                        binding.resized_dialog_size = dialog.size()
                    except RuntimeError:
                        pass
                QTimer.singleShot(0, settle)
                return
            width = max(button.minimumWidth(), button.sizeHint().width())
            height = max(1, button.height(), button.minimumHeight())
            for name in ('btnReport', 'btnCalculate', 'btnClose'):
                control = getattr(binding.dialog, name, None)
                if isinstance(control, QPushButton) and binding.layout.indexOf(control) >= 0:
                    if control.size() != QSize(width, height):
                        control.setFixedSize(width, height)
            binding.layout.invalidate()
            binding.layout.activate()
            dialog_layout = binding.dialog.layout()
            if dialog_layout is not None:
                dialog_layout.invalidate()
                dialog_layout.activate()
                required = binding.dialog.minimumSizeHint().expandedTo(dialog_layout.sizeHint())
                current = binding.dialog.size()
                if required.width() > current.width() or required.height() > current.height():
                    binding.dialog.resize(max(current.width(), required.width()),
                                          max(current.height(), required.height()))
            binding.resized_dialog_size = binding.dialog.size()
        except RuntimeError:
            return

    def eventFilter(self, obj, event):
        if event.type() == QEvent.EnabledChange:
            for key, binding in tuple(self._bindings.items()):
                if obj is binding.dialog.btnReport:
                    self._sync(key)
                    break
        elif event.type() in (QEvent.FontChange, QEvent.StyleChange):
            for key, binding in tuple(self._bindings.items()):
                if obj is binding.dialog.btnReport:
                    QTimer.singleShot(0, lambda key=key: self._finish_attachment_layout(key))
                    break
        return False

    @staticmethod
    def _quick_signature(dialog, module=None):
        """Track only the native result; rational-layer edits are independent."""
        point = getattr(dialog, 'lastValidPoint', None)
        coordinates = (float(point.x()), float(point.y())) if point is not None else None
        return (
            bool(dialog.btnReport.isEnabled()),
            dialog.txtX.text(), dialog.txtY.text(),
            dialog.txtResultFlow.text(), dialog.txtResultReturnPeriod.text(),
            coordinates,
            tuple((id(button), bool(button.isChecked()))
                  for button in dialog.buttonsAndLayers),
        )

    def _sync(self, key):
        binding = self._bindings.get(key)
        if binding is None or not self._running:
            return
        # CAUMAX's own calculation remains authoritative. Polling should not
        # repeatedly open its huge official Q(T) raster while Qt is rendering
        # or processing a query that has not changed.
        signature = self._quick_signature(binding.dialog, binding.module)
        if signature == binding.observed_signature:
            return
        binding.observed_signature = signature
        try:
            binding.query = make_native_query(binding.dialog, binding.module)
        except (AttributeError, TypeError, ValueError, RuntimeError, OSError):
            binding.query = None
        binding.button.setEnabled(binding.query is not None)
        if binding.query is not None and binding.query_dirty and not binding.settle_pending:
            binding.settle_pending = True
            QTimer.singleShot(0, lambda key=key: self._settle_query(key))

    def _begin_query(self, key):
        """Invalidate old results once for the native X/Y update sequence."""
        binding = self._bindings.get(key)
        if binding is None or not self._running:
            return
        if not binding.query_dirty:
            # Set before closing windows: Qt callbacks can re-enter the bridge.
            binding.query_dirty = True
            if self.on_query_started is not None:
                self.on_query_started(binding.dialog)
        # Re-query was explicitly requested, even when the native result text
        # happens to be unchanged from the previous calculation.
        binding.observed_signature = None
        self._sync(key)

    def auto_reselection_pending(self, native_dialog):
        """True only while our new-selection map action is active."""
        binding = self._bindings.get(id(native_dialog))
        return bool(binding is not None and binding.auto_reselection)

    def start_auto_reselection(self, native_dialog):
        """Invoke CAUMAX's original Seleccionar en mapa tool, never a fake point.

        The original MaxFlowDialog connects tool.canvasClicked to updatePoint,
        which calls its own calculate(). After that calculation has succeeded
        we open a fresh detailed watershed using its verified NativeQuery.
        """
        binding = self._bindings.get(id(native_dialog))
        if binding is None or not self._running:
            return False
        selector = getattr(native_dialog, 'btnGetPoint', None)
        tool = getattr(native_dialog, 'tool', None)
        if (selector is None or not callable(getattr(selector, 'click', None))
                or not callable(getattr(selector, 'isChecked', None))
                or tool is None or not hasattr(tool, 'canvasClicked')):
            self._notify('Esta versión de CAUMAX no ofrece una herramienta compatible de selección en mapa.')
            return False
        if binding.auto_reselection:
            return True
        binding.auto_reselection = True
        binding.reselect_connections = []
        # The native point handler was connected first, in MaxFlowDialog.
        # This connection observes the completed native point calculation.
        def observe_click(*unused, key=id(native_dialog)):
            QTimer.singleShot(0, lambda key=key: self._finish_auto_reselection(key))
        def observe_toggle(checked, key=id(native_dialog)):
            if not checked:
                self._stop_auto_reselection(key)
        try:
            tool.canvasClicked.connect(observe_click)
            binding.reselect_connections.append((tool.canvasClicked, observe_click))
            selector.toggled.connect(observe_toggle)
            binding.reselect_connections.append((selector.toggled, observe_toggle))
            if not selector.isChecked():
                selector.click()
            else:
                # A checked native button can survive a temporary map-tool
                # change. Restore it using CAUMAX's own public slot.
                if (self.iface.mapCanvas().mapTool() is not tool
                        and callable(getattr(native_dialog, 'getPointClicked', None))):
                    native_dialog.getPointClicked()
            if self.iface.mapCanvas().mapTool() is not tool:
                self._stop_auto_reselection(id(native_dialog))
                self._notify('CAUMAX no ha podido activar «Seleccionar en mapa».')
                return False
            return True
        except (RuntimeError, AttributeError, TypeError) as error:
            self._stop_auto_reselection(id(native_dialog))
            self._notify('No se pudo iniciar «Nueva selección»: ' + str(error))
            return False

    def _stop_auto_reselection(self, key):
        binding = self._bindings.get(key)
        if binding is None:
            return
        binding.auto_reselection = False
        for signal, slot in (binding.reselect_connections or ()):
            try:
                signal.disconnect(slot)
            except (RuntimeError, TypeError):
                pass
        binding.reselect_connections = []

    def _finish_auto_reselection(self, key):
        binding = self._bindings.get(key)
        if binding is None or not binding.auto_reselection or not self._running:
            return
        self._sync(key)
        # CAUMAX's calculate() and enabled state, rather than a stale text
        # widget, are the authority. Failed clicks do not reopen the basin.
        try:
            verified = make_native_query(binding.dialog, binding.module)
        except (AttributeError, TypeError, ValueError, RuntimeError, OSError):
            return
        binding.query = verified
        binding.query_dirty = False
        binding.settle_pending = False
        binding.observed_signature = self._quick_signature(binding.dialog, binding.module)
        self._stop_auto_reselection(key)
        # One click = one new basin. Restore CAUMAX's previous map tool via
        # its own checkable button, not by overriding the native signal.
        selector = getattr(binding.dialog, 'btnGetPoint', None)
        if selector is not None and selector.isChecked():
            selector.click()
        self._request(key)

    def _settle_query(self, key):
        """Rearm after both coordinates and the native result are consistent."""
        binding = self._bindings.get(key)
        if binding is None or not self._running:
            return
        binding.settle_pending = False
        try:
            make_native_query(binding.dialog, binding.module)
        except (AttributeError, TypeError, ValueError, RuntimeError, OSError):
            return
        binding.query_dirty = False

    def _request(self, key):
        binding = self._bindings.get(key)
        if binding is None or not self._running:
            return
        self._sync(key)
        if binding.query is None:
            self._notify('Vuelve a consultar un caudal válido antes de abrir la cuenca hidrográfica.')
            return
        # Opening the result establishes this valid query immediately; a new
        # coordinate signal must invalidate it even before the next event turn.
        binding.query_dirty = False
        try:
            self.on_basin_requested(binding.dialog, binding.query)
        except Exception as error:
            self._notify('No se pudo abrir la cuenca hidrográfica: ' + str(error))

    def _detach(self, key):
        self._stop_auto_reselection(key)
        binding = self._bindings.pop(key, None)
        if binding is None:
            return
        restore_dialog_size = (
            binding.original_dialog_size is not None
            and binding.resized_dialog_size == binding.dialog.size()
        )
        try:
            binding.dialog.btnReport.removeEventFilter(self)
            if binding.wrapper is not None:
                binding.dialog.btnReport.clicked.disconnect(binding.wrapper)
                binding.dialog.btnReport.clicked.connect(binding.original_report)
        except (RuntimeError, TypeError):
            pass
        for signal, slot in binding.connections:
            try:
                signal.disconnect(slot)
            except (RuntimeError, TypeError):
                pass
        binding.connections.clear()
        if binding.compact_state is not None:
            try:
                _restore_flow_window(binding)
            except RuntimeError:
                pass
        _restore_native_grid_rows(binding.packed_rows)
        _restore_widget_sizes(binding.widget_constraints)
        if binding.point_picker_state is not None:
            try:
                restore_point_selector(*binding.point_picker_state)
            except RuntimeError:
                pass
        for control, minimum, maximum, policy, alignment in binding.footer_constraints:
            try:
                control.setMinimumSize(0, 0)
                control.setMaximumSize(maximum)
                control.setMinimumSize(minimum)
                control.setSizePolicy(policy)
                control.setProperty(SNZI_FOOTER_HEIGHT, None)
                binding.layout.setAlignment(control, alignment)
            except RuntimeError:
                pass
        try:
            binding.layout.removeWidget(binding.button)
            binding.button.setParent(None)
            binding.button.deleteLater()
        except RuntimeError:
            pass
        try:
            binding.layout.invalidate()
            binding.layout.activate()
            if restore_dialog_size:
                binding.dialog.resize(binding.original_dialog_size)
                # Qt may post a final layout request while the inserted footer
                # is being removed. Reapply the saved size after that request
                # so the native dialog settles at its original width.
                dialog = binding.dialog
                original_size = binding.original_dialog_size

                def restore_after_layout():
                    try:
                        if dialog.isVisible():
                            dialog.resize(original_size)
                    except RuntimeError:
                        pass

                QTimer.singleShot(0, restore_after_layout)
        except RuntimeError:
            pass
