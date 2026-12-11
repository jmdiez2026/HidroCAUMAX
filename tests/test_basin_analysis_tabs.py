"""Verify the shared basin-analysis tabs in both native CAUMAX workflows."""
from copy import deepcopy
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np
from osgeo import gdal
from qgis.PyQt.QtCore import QPoint, Qt
from qgis.PyQt.QtTest import QSignalSpy, QTest
from qgis.PyQt.QtWidgets import QPushButton, QScrollArea, QTabWidget
from qgis.core import QgsApplication

import test_basin_hydrology_dialog as hydrology_fixture
from caumax_consulta.soil_basin_controller import SoilClipTask
from caumax_consulta.terrain import analyze_basin


class BasinAnalysisTabTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        hydrology_fixture.BasinHydrologyDialogTests.setUpClass()
        cls.terrain_task_manager = QgsApplication.taskManager()

    def setUp(self):
        outputs = TemporaryDirectory(prefix='hidrocaumax_tab_outputs_', ignore_cleanup_errors=True)
        self.addCleanup(outputs.cleanup)
        output_patch = patch('caumax_consulta.storage_layout.WINDOWS_RESULTS_ROOT', outputs.name)
        output_patch.start()
        self.addCleanup(output_patch.stop)
        self.fixture = hydrology_fixture.BasinHydrologyDialogTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.addCleanup(self.fixture.tearDown)
        skip_climate_download = patch('caumax_consulta.agroclimate_controller.AgroclimateController._start')
        skip_climate_download.start()
        self.addCleanup(skip_climate_download.stop)
        # IC-5.2 starts the relief summary when the first basin is displayed.
        # Run terrain tasks normally while the hydrology fixture holds its workers.
        self.enterContext(patch('caumax_consulta.terrain_raster_panel.QgsApplication',
                                SimpleNamespace(taskManager=lambda: self.terrain_task_manager)))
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

    def _assert_precipitation_page(self, dialog, hydrology):
        self.assertTrue(hydrology.rainfall_group.isVisible())
        self.assertFalse(hydrology.p0_group.isVisible())
        self.assertFalse(hydrology.soil_groups_table.isVisible())
        self.assertTrue(hydrology.rainfall_table.isVisible())
        self.assertEqual(float(hydrology.rainfall_table.item(4, 1).text().replace(',', '.')), 31.5)
        self.assertTrue(hydrology.plots.isVisible())
        _, values, charts = hydrology.plots.export_dataset()
        self.assertEqual(values, [(period, 27.5 + i) for i, period in enumerate(hydrology_fixture.PERIODS)])
        self.assertEqual([chart.title for chart in charts], ['Pd vs. T', 'T vs. Pd'])
        self.assertTrue(hydrology.pd_clip_button.isVisible())
        self.assertTrue(hydrology.pd_export_button.isVisible())
        self._assert_chart_export(hydrology.precipitation_export)
        climate = dialog._climate_panel
        self.assertIsNotNone(climate)
        self.assertTrue(climate.isVisible())
        self.assertIs(climate.parentWidget(), hydrology.rainfall_group)
        self.assertEqual(hydrology.rainfall_group.layout().indexOf(climate),
                         hydrology.rainfall_group.layout().indexOf(hydrology.precipitation_export) + 1)
        self.assertEqual(climate.rational_application, dialog._responsive_rational)
        self.assertEqual(climate.application_controls.isHidden(), not dialog._responsive_rational)
        self.assertEqual(climate.layer_tools.isHidden(), not dialog._responsive_rational)

    def _seed_soil_groups(self, dialog):
        codes = np.f