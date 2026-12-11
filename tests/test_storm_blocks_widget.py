"""Qt interaction with exact storm duration and the compact vertical layout."""
from copy import deepcopy
import math
import os
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from qgis.PyQt import sip
from qgis.PyQt.QtCore import QEvent, QPoint, QPointF, QRectF, Qt
from qgis.PyQt.QtGui import QColor, QFont, QImage, QMouseEvent, QPainter, QWheelEvent
from qgis.PyQt.QtTest import QSignalSpy, QTest
from qgis.PyQt.QtWidgets import (
    QBoxLayout, QCheckBox, QComboBox, QHBoxLayout, QPushButton, QScrollArea,
)
from qgis.core import QgsApplication

from caumax_consulta import storm_blocks_widget as ui
from caumax_consulta.storm_blocks import STORM_PATTERNS, calculate_storm
from caumax_consulta.storm_blocks_state import normalise_controls


def native_inputs(**changes):
    values = dict(area_km2=15.93012345, precipitation_mm=80.76123456,
                  concentration_time_h=4.1112345, torrentiality=9.1234567,
                  return_period=35.)
    values.update(changes)
    return values


class StormBlocksWidgetTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QgsApplication.instance() or QgsApplication([], False)
        cls.app.initQgis()

    def setUp(self):
        self.original_font = self.app.font()
        self.app.setFont(QFont('DejaVu Sans', 9))
        self.widget = ui.StormBlocksWidget()
        self.widget.resize(670, 900)
        self.widget.show()
        self.app.processEvents()

    def tearDown(self):
        self.widget.dispose()
        self.widget.close()
        if not sip.isdeleted(self.widget):
            sip.delete(self.widget)
        self.app.sendPostedEvents(None, QEvent.DeferredDelete)
        self.app.processEvents()
        self.app.setFont(self.original_font)

    def ready(self, **changes):
        self.widget.set_inputs(native_inputs(**changes))
        self.widget.recalculate()
        self.app.processEvents()
        self.assertIsNotNone(self.widget.result)
        return self.widget.result

    def test_requested_controls_and_vertical_order_with_details_table_open_by_default(self):
        w = self.widget
        self.assertEqual(w.duration_label.text(), 'Duración (h)')
        self.assertEqual(w.duration_mode_combo.currentData(), 'tc')
        self.assertEqual([w.duration_mode_combo.itemText(i) for i in range(2)], ['Tc', 'Otra (h)'])
        self.assertLessEqual(w.duration_mode_combo.width(), 100)
        self.assertTrue(w.duration_hours.isHidden())
        self.assertEqual(w.block_count.value(), 10)
        self.assertIsNone(w.snapshot()['block_minutes'])
        self.assertEqual([(w.pattern_combo.itemData(i), w.pattern_combo.itemText(i))
                          for i in range(w.pattern_combo.count())], list(STORM_PATTERNS))
        self.assertEqual(w.export_button.text(), 'Exportar Aguacero e IDF')
        self.assertEqual(w.export_button.height(), 17)
        self.assertEqual(w.panels_layout.direction(), QBoxLayout.TopToBottom)
        self.assertLess(w.panels_layout.indexOf(w.block_panel), w.panels_layout.indexOf(w.idf_panel))
        self.assertLess(w.block_panel.layout().indexOf(w.block_plot),
                        w.block_panel.layout().indexOf(w.block_table_section))
        self.assertLess(w.idf_panel.layout().indexOf(w.idf_plot),
                        w.idf_panel.layout().indexOf(w.idf_table_section))
        self.assertFalse(w.block_table.isHidden())
        self.assertTrue(w.idf_table.isHidden())
        self.assertEqual(w.pluviogram_disclosure.text(), 'Detalles del cálculo')
        self.assertEqual(w.idf_disclosure.text(), 'Valores de la curva IDF')
        self.assertTrue(w.snapshot()['pluviogram_table_expanded'])
        self.assertFalse(w.export_button.isEnabled())
        self.assertNotIn('HidroMet', w.source_label.text())
        self.assertNotIn('Cuadrícula', [control.text() for control in w.findChildren(QCheckBox)])
        self.assertFalse({'Formato', 'Restablecer vista'} &
                         {control.text() for control in w.findChildren(QPushButton)})
        for removed in ('grid_check', 'idf_format_button', 'block_format_button',
                        'idf_reset_button', 'block_reset_button'):
            self.assertFalse(hasattr(w, removed))
        controls = (w.ordinate_label, w.ordinate_combo, w.labels_check,
                    w.accumulated_check, w.scs_runoff_check)
        self.assertIsInstance(w._block_controls, QHBoxLayout)
        self.assertEqual([w._block_controls.itemAt(i).widget() for i in (0, 1)],
                         list(controls[:2]))
        self.assertIsNone(w._block_controls.itemAt(2).widget())
        self.assertEqual([w._block_controls.itemAt(i).widget() for i in (3, 4, 5)],
                         list(controls[2:]))
        self.assertTrue(all(left.geometry().right() < right.geometry().left()
                            for left, right in zip(controls, controls[1:])))
        centers = [control.geometry().