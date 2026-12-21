"""Vector guides and editable list for the supervised raster. No guides enter the raster."""
from qgis.PyQt.QtCore import Qt, QPointF
from qgis.PyQt.QtGui import QBrush, QColor, QPainterPath, QPen, QPolygonF
from qgis.PyQt.QtWidgets import (QComboBox, QDialog, QGraphicsItem, QGridLayout, QLabel,
                                 QMessageBox, QPushButton)

from .satellite_burn_classification import BASIC_CLASSES
from .satellite_burn_icons import review_item
from .satellite_burn_io import BASIC_COLORS
from .satellite_burn_review import EXCLUDED
from .polygon_history_panel import PolygonHistoryPanel
from .polygon_drawing import PolygonDraft


def _outline(points):
    return QPolygonF([QPointF(*p) for p in points])


def class_button(code, text):
    button = QPushButton(text)
    button.setCheckable(True)
    button.setAutoDefault(False)
    button.setCursor(Qt.PointingHandCursor)
    colour = QColor(*BASIC_COLORS[code]).name()
    button.setStyleSheet(
        'QPushButton {background:' + colour + '; color:#0a1116; padding:3px;'
        'border:2px solid transparent; border-radius:3px;}'
        'QPushButton:enabled:hover, QPushButton:focus {border-color:white;}'
        'QPushButton:checked {border-color:#102a38;}')
    return button


class PolygonClassDialog(QDialog):
    """Request a class only after a gesture finishes the geometry."""
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle('Asignar clase al polígono')
        self.setWindowFlag(Qt.WindowContextHelpButtonHint, False)
        layout = QGridLayout(self)
        layout.addWidget(QLabel('<b>¿Qué clase de probabilidad quieres asignar?</b>'), 0, 0, 1, 2)
        self.colours = {}
        self.code = None
        for i, (code, name) in enumerate(BASIC_CLASSES):
            button = self.colours[code] = class_button(code, name)
            button.setCheckable(False)
            button.setMinimumHeight(36)
            button.clicked.connect(lambda _, c=code: self.choose(c))
            layout.addWidget(button, 1 + i // 2, i % 2)
        layout.addWidget(QLabel('Al elegir una clase se confirman también los píxeles pendientes.'), 3, 0, 1, 2)
        cancel = QPushButton('Cancelar')
        cancel.setAutoDefault(False)
        cancel.clicked.connect(self.reject)
        layout.addWidget(cancel, 4, 1, Qt.AlignRight)

    def choose(self, code):
        self.code = code
        self.accept()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Escape:
            self.reject()
            self.parent().editor.clear_polygon()
            return
        super().keyPressEvent(event)


def _pen(colour, width, style=Qt.SolidLine):
    pen = QPen(QColor(colour), width, style)
    pen.setCosmetic(True)
    return pen


class PolygonGuides(PolygonDraft):
    """The selected outline, existing boundaries and snap target have separate lifetimes."""
    def __init__(self, editor):
        self.editor = editor
        self.items = []
        scene = editor.scene()
        self.preview = scene.addPath(QPainterPath(), _pen('#fff67a', 2, Qt.DashLine))
        self.preview.setZValue(4)
        editor._highlight = scene.addPolygon(QPolygonF(), _pen('#ffdf35', 3))
        editor._highlight.setZValue(2)
        editor._highlight.hide()
        self.marker = scene.addEllipse(-5, -5, 10, 10, _pen('#122839', 2), QBrush(QColor('#ffed64')))
        self.marker.setFlag(QGraphicsItem.ItemIgnoresTransformations)
        self.marker.setZValue(5)
        super().__init__()

    def clear(self):
        super().clear()
        self.marker.hide()
        self.preview.hide()
        self.editor._polygon.setPen(_pen('#ffffff', 2))

    def toggle(self, checked):
        super().toggle(checked)
        self.marker.hide()
        self.preview.hide()
        self.editor.setMouseTracking(checked)

    def draw(self, polygons):
        scene = self.editor.scene()
        for item in self.items:
            scene.removeItem(item)
        self.items.clear()
        self.set_polygons(polygons)
        for number, row in enumerate(polygons, 1):
            if not row['enabled']:
                continue
            vertices = row['vertices']
            shape = _outline(vertices)
            for colour, width in (('#0c3442', 3), ('#6bfaff', 1.5)):
                outline = scene.addPolygon(shape, _pen(colour, width))
                outline.setAcceptedMouseButtons(Qt.NoButton)
                self.items.append(outline)
            centre = shape.boundingRect().center()
            if not shape.containsPoint(centre, Qt.OddEvenFill):
                centre = shape.first()
            code = row['assigned_code']
            has_colour = code in range(len(BASIC_COLORS))
            colour = QColor(*BASIC_COLORS[code]) if has_colour else QColor('#0c3442')
            tag = scene.addRect(0, 0, 1, 1, _pen('#0c3442' if has_colour else '#6bfaff', 2), QBrush(colour))
            tag.setFlag(QGraphicsItem.ItemIgnoresTransformations)
            tag.setZValue(3)
            tag.setPos(centre)
            label = scene.addSimpleText(str(number))
            label.setBrush(QBrush(Qt.black if has_colour else Qt.white))
            font = label.font()
            font.setBold(True)
            label.setFont(font)
            label.setParentItem(tag)
            rect = label.boundingRect()
            label.setPos(-rect.center())
            tag.setRect(rect.translated(-rect.center()).adjusted(-4, -1, 4, 1))
            self.items.append(tag)
    def highlight(self, row, locate=False):
        item = self.editor._highlight
        item.setVisible(row is not None)
        if row is None:
            return
        shape = _outline(row['vertices'])
        item.setPolygon(shape)
        item.setPen(_pen('#ffdf35', 3, Qt.SolidLine if row['enabled'] else Qt.DashLine))
        if locate:
            bounds = shape.boundingRect()
            if not self.editor.viewport().rect().contains(self.editor.mapFromScene(bounds).boundingRect()):
                self.editor.fitInView(bounds.adjusted(-2, -2, 2, 2), Qt.KeepAspectRatio)
            self.editor.centerOn(bounds.center())

    def hover(self, point):
        self.marker.hide()
        self.preview.hide()
        if point is None or self.closed or not self.follow:
            return
        path, first, snap, _, closed = self.plan(point, 10 / self.editor.transform().m11())
        if snap or (self.inside and first):
            self.marker.setPos(*(snap or first)[1][1])
            self.marker.show()
        if len(path) >= 2:
            preview = QPainterPath()
            preview.addPolygon(_outline(path))
            if closed:
                preview.closeSubpath()
            self.preview.setPath(preview)
            self.preview.show()

    def append(self, point, freehand=False):
        super().append(point, 10 / self.editor.transform().m11(), freehand)
        self._render()

    def undo(self):
        super().undo()
        self._render()

    def resume(self):
        super().resume()
        self._render()

    def _render(self):
        self.preview.hide()
        self.marker.hide()
        self.editor._polygon.setPolygon(_outline(self.points))
        self.editor._polygon.setPen(_pen('#fff67a', 3) if self.closed else _pen('#ffffff', 2))


_NAMES = dict(BASIC_CLASSES)
_NAMES[EXCLUDED] = 'Excluir'
_NAMES[1] = _NAMES[2]


class PolygonHistory(PolygonHistoryPanel):
    def __init__(self, dialog):
        super().__init__(dialog)
        self.revision = None
        layout = self.body
        colours = QGridLayout()
        colours.setSpacing(3)
        self.colours = {}
        for i, (code, name) in enumerate(BASIC_CLASSES):
            button = self.colours[code] = class_button(code, name)
            button.setToolTip('Asignar al polígono seleccionado · ' + name)
            button.clicked.connect(lambda _, c=code: self.change(code=c))
            colours.addWidget(button, i // 2, i % 2)
        layout.addLayout(colours)
        self.target = QComboBox()
        for code, name in BASIC_CLASSES:
            review_item(self.target, name, code, f'new_{code}')
        review_item(self.target, 'Excluir', EXCLUDED, 'new_excluded')
        self.target.setAccessibleName('Nueva clase del polígono seleccionado')
        layout.addWidget(self.target)
        self.add_actions('Modificar clase')
        self.modify.clicked.connect(lambda: self.change(code=self.target.currentData()))

    def select(self, locate=False):
        row = super().select(locate)
        self.dialog.editor.guides.highlight(row, locate)
        self.target.setEnabled(self.modify.isEnabled())
        for code, button in self.colours.items():
            button.setEnabled(self.target.isEnabled())
            button.setChecked(bool(row and row['assigned_code'] == code))
        if not row:
            return
        code = row['assigned_code']
        if code is None:
            code = self.dialog.class_choice.currentData()
        self.target.setCurrentIndex(self.target.findData(2 if code == 1 else code))

    def change(self, **kwargs):
        row = self.current()
        if row and self.dialog.editor.view_kind == 'reviewed':
            if kwargs.get('code') is not None and kwargs['code'] == row['assigned_code']:
                self.select()
                return
            try:
                self.dialog.review.edit_polygon(row['sequence'], **kwargs)
            except ValueError as error:
                self.select()
                QMessageBox.warning(self, 'No se pudo modificar el polígono', str(error))
                return
            self.dialog.editor.refresh()

    def update_history(self):
        view = self.dialog.editor
        active = view.mode == 'polygon' and view.view_kind == 'reviewed'
        revision = (id(view.review), len(view.review.history), active)
        if revision == self.revision:
            return
        previous = self.current() if self.revision and revision[0] == self.revision[0] else None
        self.revision = revision
        self.rows = view.review.polygons() if active else []
        view.guides.draw(self.rows)
        self.setVisible(bool(self.rows))
        self.dialog.follow_edge.setEnabled(bool(view.guides.edges))
        if not view.guides.edges:
            self.dialog.follow_edge.setChecked(False)
        self.populate(self.rows, previous)

    @staticmethod
    def describe(row):
        counts = {}
        for code, count in row['from_classes'].items():
            name = _NAMES[int(code)]
            counts[name] = counts.get(name, 0) + count
        before = next(iter(counts)) if len(counts) == 1 else f'Varias ({len(counts)})'
        after = {'confirm': 'Confirmar', 'revert': 'Revertir'}.get(row['action'])
        if after is None:
            after = _NAMES[row['assigned_code']]
        tip = '\n'.join(f'{name} · {count}' for name, count in counts.items())
        tip += '\n' + after
        code = row['assigned_code']
        colour = QColor(*BASIC_COLORS[code]) if code in range(len(BASIC_COLORS)) else None
        return before, after, tip, colour
