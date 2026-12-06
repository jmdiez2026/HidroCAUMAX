"""Verify the shared basin-analysis tabs in both native CAUMAX workflows."""
from dataclasses import replace
import unittest
from unittest.mock import patch

import numpy as np
from osgeo import gdal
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

    def _seed_native_course_flows(self, dialog):
        dialog.analysis, terrain_query = self.fixture.course_fixture(25, [100, 102, 108, 119, 135])
        dialog.query = replace(dialog.query, directions_path=terrain_query.directions_path,
                               dem_path=terrain_query.dem_path)
        paths = [
            str(self.fixture.raster(f'q{period}.tif', np.full((5, 5), flow), gdal.GDT_Float32, -9999))
            for period, flow in zip(hydrology_fixture.PERIODS, [12, 24, 36, 48, 60, 72])
        ]
        with patch('caumax_consulta.flow_quantiles._source_paths', return_value=paths):
            dialog._display_analysis()
        profile = dialog.quantiles_widget.course_profile
        task = profile._task
        self.assertIn(task, self.fixture.manager.tasks)
        self.assertTrue(task.run(), task.error)
        task.finished(True)

    def test_tabs_show_the_same_widget_instances_with_existing_results_in_both_modes(self):
        for dialog in self.dialogs:
            with self.subTest(source=dialog.query.source_kind):
                snczi = dialog.query.source_kind != 'rational'
                if snczi:
                    self._seed_native_course_flows(dialog)
                self._show(dialog)
                state = self.fixture.seed_results(dialog, mean=27.5)
                query, analysis = dialog.query, dialog.analysis
                quantiles = dialog.quantiles_widget
                course_flows = quantiles.course_profile
                if snczi:
                    quantiles.period_spin.setValue(25)
                flow_state = quantiles.snapshot()
                profile_state = course_flows.snapshot()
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
                labels = [f'Pestaña {n}' for n in range(1, 5)]
                if snczi:
                    self.assertEqual(dialog.windowTitle(), 'HidroCAUMAX · SNCZI-Análisis Cuenca')
                    labels[0] = 'Caudales Máximos (Qci-n)'
                else:
                    self.assertEqual(dialog.windowTitle(), 'HidroCAUMAX v.1.0 · IC-5.2 Análisis Cuenca')
                self.assertEqual([tabs.tabText(i) for i in range(4)], labels)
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
                flow_changes = QSignalSpy(quantiles.changed)
                layer_ids = set(self.fixture.project.mapLayers())
                with patch.object(dialog, '_calculate_basin_hydrology') as recalculate:
                    for index in (0, 1, 2, 3, 0):
                        self._select_tab(dialog, index)
                        self.assertIs(tabs.currentWidget(), pages[index])
                        self.assertTrue(pages[index].isAncestorOf(dialog.analysis_content))
                        self.assertTrue(pages[index].isAncestorOf(footer))
                        self.assertEqual(footer.isVisible(), not (snczi and index == 0))
                        self.assertTrue(all(pages[index].isAncestorOf(section)
                                            for section in sections))
                        visible_sections = tuple(section for section in sections
                                                 if not section.isHidden())
                        if snczi and index == 0:
                            self.assertEqual(visible_sections, (quantiles,))
                            self.assertTrue(quantiles.table.isVisible())
                            self.assertTrue(quantiles.isAncestorOf(course_flows))
                            self.assertTrue(course_flows.graph.isVisible())
                            self.assertTrue(course_flows.specific_graph.isVisible())
                            self.assertEqual(course_flows._flows, [48] * 5)
                        else:
                            self.assertEqual(visible_sections, sections[:-1])
                        for other in (page for page in pages if page is not pages[index]):
                            self.assertFalse(other.isAncestorOf(scroll))
                        self.assertIs(dialog.body_scroll, scroll)
                        self.assertIs(dialog.analysis, analysis)
                        self.assertIs(dialog.query, query)
                        self.assertEqual(dialog.context_mdt.text(), context)
                        self.assertEqual(dialog.basin_hydrology_widget.snapshot(), state)
                        self.assertEqual(quantiles.snapshot(), flow_state)
                        self.assertEqual(course_flows.snapshot(), profile_state)
                    recalculate.assert_not_called()
                self.assertEqual(len(changes), 0)
                self.assertEqual(len(flow_changes), 0)
                self.assertEqual(set(self.fixture.project.mapLayers()), layer_ids)
                dialog.hide()

    def test_each_tab_retains_its_scroll_position_with_header_and_footer_pinned(self):
        for dialog in self.dialogs:
            with self.subTest(source=dialog.query.source_kind):
                self._show(dialog)
                snczi = dialog.query.source_kind != 'rational'
                scroll = dialog.body_scroll
                header = dialog.analysis_header
                footer = dialog.report_button.parentWidget()
                positions = {}
                for index in range(4):
                    self._select_tab(dialog, index)
                    bar = scroll.verticalScrollBar()
                    show_footer = not (snczi and index == 0)
                    self.assertTrue(header.isVisible())
                    self.assertEqual(footer.isVisible(), show_footer)
                    header_position = header.mapTo(dialog, QPoint())
                    if show_footer:
                        footer_position = footer.mapTo(dialog, QPoint())
                        self.assertGreater(bar.maximum(), 10)
                    if bar.maximum() > 0:
                        bar.setValue(max(1, round(bar.maximum() * (index + 1) / 5)))
                    self.fixture.app.processEvents()
                    positions[index] = bar.value()
                    self.assertEqual(header.mapTo(dialog, QPoint()), header_position)
                    if show_footer:
                        self.assertEqual(footer.mapTo(dialog, QPoint()), footer_position)
                shared_tabs = range(1 if snczi else 0, 4)
                self.assertEqual(len({positions[index] for index in shared_tabs}), len(shared_tabs))

                for index in (2, 1, 0, 3):
                    self._select_tab(dialog, index)
                    self.assertEqual(scroll.verticalScrollBar().value(), positions[index])
                    self.assertTrue(header.isVisible())
                    self.assertEqual(footer.isVisible(), not (snczi and index == 0))
                dialog.hide()
