"""Interfaz inicial de clasificación automática y revisión raster de incendios."""
from pathlib import Path
import numpy as np
from osgeo import gdal
from qgis.PyQt.QtCore import Qt, QPoint
from qgis.PyQt.QtGui import QColor, QImage, QPainter, QPen
from qgis.PyQt.QtWidgets import (QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QComboBox, QSpinBox, QMessageBox, QFileDialog, QSizePolicy, QWidget)
from .satellite_burn_classification import CLASSES, classify_burn_probability
from .satellite_burn_review import BurnReview, EXCLUDED, NO_DATA
from .satellite_fire_sources import SOURCES

_COLORS = ("#d9e8f5", "#83b8df", "#f2d66d", "#ed984c", "#c94c43")

class _RasterEditor(QLabel):
    def __init__(self, review, parent=None):
        super().__init__(parent)
        self.review = review
        self.class_code = 2
        self.radius = 2
        self.setMinimumSize(320, 220)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setAlignment(Qt.AlignCenter)
        self.setMouseTracking(True)
        self._dragging = False
        self.refresh()

    def refresh(self):
        classes = self.review.reviewed
        h, w = classes.shape
        rgb = np.zeros((h, w, 3), dtype=np.uint8)
        rgb[:] = (65, 72, 78)
        for code, colour in enumerate(_COLORS):
            rgb[classes == code] = tuple(QColor(colour).getRgb()[:3])
        image = QImage(rgb.data, w, h, 3 * w, QImage.Format_RGB888).copy()
        self._source = image
        self._display()
    def _display(self):
        self.setPixmap(self._source.scaled(self.size(), Qt.KeepAspectRatio, Qt.FastTransformation))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "_source"): self._display()

    def _pixel(self, pos):
        pix = self.pixmap()
        if pix is None: return None
        x0 = (self.width() - pix.width()) / 2
        y0 = (self.height() - pix.height()) / 2
        x, y = pos.x() - x0, pos.y() - y0
        if not (0 <= x < pix.width() and 0 <= y < pix.height()): return None
        h, w = self.review.reviewed.shape
        return min(h - 1, int(y * h / pix.height())), min(w - 1, int(x * w / pix.width()))

    def _paint(self, pos):
        point = self._pixel(pos)
        if point is None: return
        row, col = point
        h, w = self.review.reviewed.shape
        mask = np.zeros((h, w), dtype=bool)
        y0, y1 = max(0, row-self.radius), min(h, row+self.radius+1)
        x0, x1 = max(0, col-self.radius), min(w, col+self.radius+1)
        yy, xx = np.ogrid[y0:y1, x0:x1]
        mask[y0:y1, x0:x1] = (yy-row)**2 + (xx-col)**2 <= self.radius**2
        mask &= self.review.automatic != NO_DATA
        if mask.any():
            self.review.assign(mask, self.class_code)
            self.refresh()

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self._dragging = True
            self._paint(event.pos())

    def mouseMoveEvent(self, event):
        if self._dragging and event.buttons() & Qt.LeftButton: self._paint(event.pos())

    def mouseReleaseEvent(self, event):
        self._dragging = False

class BurnReviewDialog(QDialog):
    def __init__(self, automatic, geotransform, projection, output_folder, dates, parent=None, score=None):
        super().__init__(parent)
        self.setWindowTitle("HidroCAUMAX · Zonas quemadas · Clasificación y supervisión")
        self.resize(1050, 760)
        self.review = BurnReview(automatic)
        self.score = None if score is None else np.asarray(score, dtype=np.float32).copy()
        if self.score is not None and self.score.shape != self.review.automatic.shape:
            raise ValueError('La puntuación debe compartir la malla de clasificación.')
        self.geotransform, self.projection = geotransform, projection
        self.output_folder = Path(output_folder)
        root = QVBoxLayout(self)
        root.addWidget(QLabel("Clasificación automática preliminar · " + " / ".join(dates)))
        self.info = QLabel("Puntuación heurística de evidencia, no probabilidad calibrada. dNBR y severidad se consultan por separado.")
        self.info.setWordWrap(True)
        root.addWidget(self.info)
        source_text = "Fuentes consideradas: " + "; ".join(item["name"] for item in SOURCES)
        self.sources = QLabel(source_text + ". Las fuentes térmicas y los productos regionales son contraste contextual, no etiquetas de píxel.")
        self.sources.setWordWrap(True)
        root.addWidget(self.sources)
        row = QHBoxLayout()
        self.class_choice = QComboBox()
        for i, name in enumerate(CLASSES): self.class_choice.addItem(name, i)
        self.class_choice.addItem("Excluir / no concluyente", EXCLUDED)
        self.brush = QSpinBox(); self.brush.setRange(0, 30); self.brush.setValue(2); self.brush.setSuffix(" píxeles")
        row.addWidget(QLabel("Asignar clase")); row.addWidget(self.class_choice)
        row.addWidget(QLabel("Radio del pincel")); row.addWidget(self.brush)
        row.addStretch()
        root.addLayout(row)
        self.editor = _RasterEditor(self.review)
        root.addWidget(self.editor, 1)
        self.class_choice.currentIndexChanged.connect(self._class_changed)
        self.editor.review = self.review
        self.brush.valueChanged.connect(self._brush_changed)
        buttons = QHBoxLayout()
        self.confirm = QPushButton("Confirmar clasificación original")
        self.confirm.clicked.connect(self._confirm_all)
        self.revert = QPushButton("Revertir supervisión")
        self.revert.clicked.connect(self._revert_all)
        self.save = QPushButton("Guardar clasificación automática y supervisada")
        self.save.clicked.connect(self._save)
        buttons.addWidget(self.confirm); buttons.addWidget(self.revert); buttons.addStretch(); buttons.addWidget(self.save)
        root.addLayout(buttons)

    def _class_changed(self, index): self.editor.class_code = int(self.class_choice.currentData())
    def _brush_changed(self, value): self.editor.radius = value
    def _confirm_all(self):
        mask = self.review.automatic >= 0
        if mask.any(): self.review.confirm(mask)
        self.editor.refresh()
    def _revert_all(self):
        mask = self.review.automatic >= 0
        if mask.any(): self.review.revert(mask)
        self.editor.refresh()
    def _write(self, path, array, description):
        driver = gdal.GetDriverByName("GTiff")
        ds = driver.Create(str(path), array.shape[1], array.shape[0], 1, gdal.GDT_Byte,
                           options=["TILED=YES", "COMPRESS=DEFLATE"] )
        if ds is None: raise OSError("No se pudo crear " + str(path))
        ds.SetGeoTransform(self.geotransform); ds.SetProjection(self.projection)
        ds.SetMetadata({"HIDROCAUMAX_PRODUCT":"BURNT_AREA_CLASSIFICATION", "CLASSIFICATION":description, "CODE_NO_DATA":"255", "CODE_EXCLUDED":"254", "CODE_VERY_LOW":"0", "CODE_LOW":"1", "CODE_MEDIUM":"2", "CODE_HIGH":"3", "CODE_VERY_HIGH":"4"})
        ds.GetRasterBand(1).SetNoDataValue(255)
        ds.GetRasterBand(1).WriteArray(np.where(array == NO_DATA, 255, array).astype(np.uint8))
        ds.FlushCache(); ds = None
        if not path.is_file() or path.stat().st_size == 0: raise OSError("No se verificó el archivo " + str(path))
    def _write_score(self, path):
        if self.score is None:
            return
        ds = gdal.GetDriverByName("GTiff").Create(str(path), self.score.shape[1], self.score.shape[0], 1, gdal.GDT_Float32, options=["TILED=YES", "COMPRESS=DEFLATE", "PREDICTOR=3"])
        if ds is None: raise OSError("No se pudo crear la puntuación de evidencia.")
        ds.SetGeoTransform(self.geotransform); ds.SetProjection(self.projection)
        ds.SetMetadata({"HIDROCAUMAX_PRODUCT":"BURNT_AREA_EVIDENCE", "SCORE_KIND":"HEURISTIC_NOT_CALIBRATED_PROBABILITY"})
        band = ds.GetRasterBand(1); band.SetNoDataValue(-9999.)
        band.WriteArray(np.where(np.isfinite(self.score), self.score, -9999.).astype(np.float32))
        ds.FlushCache(); ds = None
    def _save(self):
        folder = self.output_folder / "revision_incendios"
        folder.mkdir(parents=True, exist_ok=True)
        try:
            self._write(folder / "clasificacion_automatica.tif", self.review.automatic, "AUTOMATIC_HEURISTIC")
            self._write(folder / "clasificacion_supervisada.tif", self.review.reviewed, "USER_REVIEWED")
            self._write_score(folder / "puntuacion_evidencia_heuristica.tif")
            import json
            (folder / "historial_revision.json").write_text(json.dumps(self.review.snapshot()["history"], ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception as error:
            QMessageBox.critical(self, "Error al guardar", str(error)); return
        QMessageBox.information(self, "Clasificación guardada", "Se han guardado las dos clasificaciones y el historial en:\n" + str(folder))
