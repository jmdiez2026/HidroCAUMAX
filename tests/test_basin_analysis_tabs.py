"""Verify the shared basin-analysis tabs in both native CAUMAX workflows."""
from dataclasses import replace
import unittest
from unittest.mock import patch

from qgis.PyQt.QtCore import QPoint
from qgis.PyQt.QtTest import QSignalSpy, QTest
from qgis.PyQt.QtWidgets import QScrollArea, QTabWidget

import test_basin_hydrology_dialog as hydrology_fixture


class BasinAnalysisTabTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        hydrology_fixture.BasinHydrologyDialogTests.setUpClass()

    def setUp(self):
        self.fixture = hydrology_fixture.BasinHydrologyDialogTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.addCleanup(self.fixture.tearDown)
        snzi = self.fixture.dialog
        self.fixture.query = replace(self.fixture.query, source_kind='rational')
        self.dialogs = (snzi, self.fixture.make_dialog())

    def _show(self, dialog):
        dialog.resize(700, 630)
        dialog.show()
        QTest.qWait(20)
        dialog._auto_hydrology_timer.stop()
        self.fixture.app.processEvents()

    def _select_tab(self, dialog, index):
        dialog.analysis_tabs.setCurrentIndex(index)
        self.fixture.app.processEvents()
        QTest.qWait(20)

    def test_tabs_show_the_same_widget_instances_with_existing_results_in_both_modes(self):
        for dialog in self.dialogs:
            with self.subTest(source=dialog.query.source_kind):
                self._show(dialog)
                state = self.fixture.seed_results(dialog, mean=27.5)
                query, analysis = dialog.query, dialog.analysis
                context = dialog.context_mdt.text()
                tabs, scroll = dialog.analysis_tabs, dialog.body_scroll
                header = dialog.analysis_header
                smoothing = dialog.export_button.parentWidget()
                footer = dialog.report_button.parentWidget()
                sections = (dialog.morphology_group, dialog.hypsometry_widget,
                            dialog.course_terrain_widget, dialog.quantiles_widget,
                            dialog.basin_hydrology_widget, dialog.progress)

                self.assertIsInstance(tabs, QTabWidget)
                self.assertIsInstance(scroll, QScrollArea)
                self.assertEqual(tabs.count(), 4)
                self.assertEqual(tabs.currentIndex(), 0)
                self.assertEqual([tabs.tabText(i) for i in range(4)],
                                 [f'Pestaña {n}' for n in range(1, 5)])
                pages = tuple(tabs.widget(i) for i in range(tabs.count()))
                self.assertLess(dialog.layout().indexOf(dialog.analysis_header_scroll), dialog.layout().indexOf(tabs))
                self.assertIs(header.layout().itemAt(0).widget(), dialog.resolution_group)
                self.assertIs(header.layout().itemAt(1).widget(), smoothing)
                self.assertFalse(tabs.isAncestorOf(header))
                self.assertFalse(scroll.isAncestorOf(header))
                self.assertFalse(scroll.isAncestorOf(footer))
                self.assertEqual([scroll.widget().layout().itemAt(i).widget()
                                  for i in range(len(sections))], list(sections))

                changes = QSignalSpy(dialog.basin_hydrology_widget.changed)
                layer_ids = set(self.fixture.project.mapLayers())
                with patch.object(dialog, '_calculate_basin_hydrology') as recalculate:
                    for index in (1, 2, 3, 0):
                        self._select_tab(dialog, index)
                        self.assertIs(tabs.currentWidget(), pages[index])
                        self.assertTrue(pages[index].isAncestorOf(dialog.analysis_content))
                        self.assertTrue(pages[index].isAncestorOf(footer))
                        self.assertTrue(all(pages[index].isAncestorOf(section)
                                            for section in sections))
                        for other in (page for page in pages if page is not pages[index]):
                            self.assertFalse(other.isAncestorOf(scroll))
                        self.assertIs(dialog.body_scroll, scroll)
                        self.assertIs(dialog.analysis, analysis)
                        self.assertIs(dialog.query, query)
                        self.assertEqual(dialog.context_mdt.text(), context)
                        self.assertEqual(dialog.basin_hydrology_widget.snapshot(), state)
                    recalculate.assert_not_called()
                self.assertEqual(len(changes), 0)
                self.assertEqual(set(self.fixture.project.mapLayers()), layer_ids)
                dialog.hide()

    def test_each_tab_retains_its_scroll_position_with_header_and_footer_pinned(self):
        for dialog in self.dialogs:
            with self.subTest(source=dialog.query.source_kind):
                self._show(dialog)
                scroll = dialog.body_scroll
                header = dialog.analysis_header
                footer = dialog.report_button.parentWidget()
                positions = {}
                for index in range(4):
                    self._select_tab(dialog, index)
                    bar = scroll.verticalScrollBar()
                    self.assertTrue(header.isVisible())
                    self.assertTrue(footer.isVisible())
                    header_position = header.mapTo(dialog, QPoint())
                    footer_position = footer.mapTo(dialog, QPoint())
                    self.assertGreater(bar.maximum(), 10)
                    bar.setValue(round(bar.maximum() * (index + 1) / 5))
                    self.fixture.app.processEvents()
                    positions[index] = bar.value()
                    self.assertEqual(header.mapTo(dialog, QPoint()), header_position)
                    self.assertEqual(footer.mapTo(dialog, QPoint()), footer_position)
                self.assertEqual(len(set(positions.values())), 4)

                for index in (2, 1, 0, 3):
                    self._select_tab(dialog, index)
                    self.assertEqual(scroll.verticalScrollBar().value(), positions[index])
                    self.assertTrue(header.isVisible())
                    self.assertTrue(footer.isVisible())
                dialog.hide()
