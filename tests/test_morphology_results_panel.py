"""The free-basin results pane can fold without losing selection or sizing."""
from dataclasses import replace
import unittest

from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtTest import QTest
from qgis.PyQt.QtWidgets import QLabel, QPushButton

import test_morphology_link as fixture


class MorphologyResultsPanelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        fixture.MorphologyLinkTests.setUpClass()

    def setUp(self):
        self.viewer = fixture.MorphologyLinkTests()
        self.addCleanup(self.viewer.doCleanups)
        self.viewer.setUp()

    def test_only_free_basin_can_fold_results(self):
        for basin in self.viewer.dialogs:
            with self.subTest(source=basin.query.source_kind):
                dialog = self.viewer.open_viewer(basin)
                self.assertFalse(any(b.text() == 'Panel de resultados'
                                     for b in dialog.findChildren(QPushButton)))
                self.assertGreater(dialog.interval.y(), dialog.mode.y())
                self.assertEqual(dialog.highlight_transparency.width(), 104)
                self.assertTrue(dialog.table.isVisible())
                dialog.close()

    def test_free_basin_keeps_analysis_and_map_controls_on_two_rows(self):
        f = self.viewer.fixture
        f.query = replace(f.query, flow=None, period=None, source_kind='free_basin')
        d = self.viewer.open_viewer(f.make_dialog())
        self.addCleanup(d.close)
        d.resize(1060,790)
        f.app.processEvents()
        def verify_row(*widgets):
            centres = [w.geometry().center().y() for w in widgets]
            self.assertLessEqual(max(centres)-min(centres),2)
            for left,right in zip(widgets,widgets[1:]):
                self.assertLess(left.geometry().right(),right.geometry().left())
            self.assertTrue(all(w.isVisible() and w.parent() is d for w in widgets))

        verify_row(d.mode,d.plot_metric,d.interval_label,d.interval,d.automatic,
                   d.threshold_filter,d.show_contours,d.contour_interval)
        label = next(w for w in d.findChildren(QLabel) if w.buddy() is d.highlight_transparency)
        self.assertEqual(label.text(),'Transparencia')
        self.assertLess(d.highlight_transparency.width(),104)
        verify_row(d.view,d.background,label,d.highlight_transparency,d.highlight_percentage,
                   d.rotate,d.show_buffer,d.buffer_width)
        self.assertLess(d.mode.y(),d.view.y())
        self.assertLess(d.view.y(),d.split.y())

    def test_fold_preserves_width_and_map_selection_even_after_manual_resize(self):
        f = self.viewer.fixture
        f.query = replace(f.query, flow=None, period=None, source_kind='free_basin')
        dialog = self.viewer.open_viewer(f.make_dialog())
        self.addCleanup(dialog.close)
        dialog.resize(1340, 860)
        f.app.processEvents()
        toggle = dialog.results_toggle
        parts = dialog.table, dialog.statistics_box, dialog.interpretation.panel
        self.assertTrue(toggle.isChecked())
        self.assertTrue(all(w.isVisible() for w in parts))
        sizes = dialog.split.sizes()
        widths = dialog.map.width(), dialog.chart.width()
        dialog.select_row(1)
        QTest.mouseClick(toggle, Qt.LeftButton)
        f.app.processEvents()
        self.assertFalse(toggle.isChecked())
        self.assertFalse(any(w.isVisible() for w in parts))
        self.assertEqual(dialog.split.sizes(), [dialog.split.width(), 0])
        self.assertGreater(dialog.map.width(), widths[0])
        self.assertGreater(dialog.chart.width(), widths[1])
        self.assertEqual(dialog.selected, 1)
        self.viewer.click_cell(dialog, 2, 2)
        selected = int(dialog.field.image[2, 2]) - 1
        self.assertEqual(dialog.selected, selected)
        toggle.click()
        f.app.processEvents()
        self.assertEqual(dialog.split.sizes(), sizes)
        self.assertTrue(all(w.isVisible() for w in parts))
        self.assertTrue(dialog.table.item(selected, 0).isSelected())

        dialog.split.moveSplitter(sizes[0] - 100, 1)
        manual_width = dialog.table.width()
        self.assertGreater(manual_width, sizes[1])
        toggle.click()
        dialog.resize(1450, 860)
        dialog.mode.setCurrentText('Dimensiones')
        f.app.processEvents()
        self.assertFalse(any(w.isVisible() for w in parts))
        toggle.click()
        f.app.processEvents()
        self.assertEqual(dialog.table.width(), manual_width)
        self.assertTrue(all(w.isVisible() for w in parts))
