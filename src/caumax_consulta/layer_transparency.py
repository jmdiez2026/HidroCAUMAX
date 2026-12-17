"""Compact independent transparency control for a panel's own map layers."""
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtWidgets import QHBoxLayout, QLabel, QSlider, QWidget
from qgis.core import QgsRasterLayer


class LayerTransparency(QWidget):
    def __init__(self, parent, name, initial):
        super().__init__(parent)
        self._targets = {}
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(4)
        row.addWidget(QLabel('Transparencia', self))
        self.slider = QSlider(Qt.Horizontal, self)
        self.slider.setObjectName('HidroCAUMAXTransparency' + name)
        self.slider.setAccessibleName('Transparencia de ' + name)
        self.slider.setRange(0, 100)
        self.slider.setInvertedAppearance(False)
        self.slider.setLayoutDirection(Qt.LeftToRight)
        self.slider.setValue(initial)
        self.slider.setToolTip('0 % opaco · 100 % transparente')
        row.addWidget(self.slider, 1)
        self.percent = QLabel(self)
        self.percent.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.percent.setMinimumWidth(self.fontMetrics().horizontalAdvance('100 %') + 3)
        row.addWidget(self.percent)
        self.slider.valueChanged.connect(self._update_layers)
        self._update_layers(initial)

    def bind(self, key, project, layer):
        self._targets[key] = (project, layer.id())
        self._apply(layer, self.slider.value())

    @staticmethod
    def _apply(layer, value):
        target = layer.renderer() if isinstance(layer, QgsRasterLayer) else layer
        if target is not None:
            target.setOpacity((100 - value) / 100.)
            layer.triggerRepaint()

    def _update_layers(self, value):
        self.percent.setText(f'{value} %')
        for key, (project, layer_id) in list(self._targets.items()):
            layer = project.mapLayer(layer_id)
            if layer is None:
                self._targets.pop(key, None)
            else:
                self._apply(layer, value)
