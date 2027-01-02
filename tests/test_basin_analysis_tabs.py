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
        self.assertFalse(hydrology.soil_groups_box.isVisible())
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
        codes = np.full((5, 5), 3, np.uint8)
        codes[:, 2:] = 12
        raster = self.fixture.raster('hysogs-course.tif', codes, gdal.GDT_Byte, 255)
        dem = gdal.Open(dialog.query.dem_path)
        data = gdal.Open(str(raster), gdal.GA_Update)
        data.SetGeoTransform(dem.GetGeoTransform())
        data = dem = None
        controller = dialog._soil_basin_controller
        controller._summary_timer.stop()
        controller._cancel_summary()
        task = SoilClipTask(dialog.analysis, raster, None)
        self.assertTrue(task.run(), task.error)
        controller._show_summary(task)

    def _assert_runoff_page(self, hydrology, expected_soils):
        self.assertTrue(hydrology.p0_group.isVisible())
        self.assertTrue(hydrology.soil_groups_box.isVisible())
        groups = hydrology.group_comparison
        self.assertIs(groups, hydrology.soil_groups_box)
        self.assertEqual(groups.checks['hysogs'].accessibleName(), 'Grupos hidrológicos HYSOGs (250x250m)')
        self.assertEqual(groups.checks['igme'].accessibleName(), 'Grupos hidrológicos IGME-Permeabilidad (1:200.000)')
        self.assertTrue(groups.buttons.exclusive())
        self.assertTrue(groups.checks['igme'].isChecked())
        self.assertFalse(groups.checks['hysogs'].isChecked())
        # The fixture supplies HYSOGs, so select that comparison explicitly.
        groups.checks['hysogs'].click()
        self.assertTrue(groups.table.isVisible())
        self.assertEqual([groups.table.item(i, 0).text() for i in range(groups.table.rowCount())],
                         list('ABCD'))
        groups.checks['igme'].click()
        pair = hydrology.layout().itemAt(hydrology.layout().indexOf(groups) - 1).layout()
        self.assertIs(pair.itemAt(0).widget(), hydrology.clc2000_widget)
        self.assertIs(pair.itemAt(1).widget(), hydrology.siose_widget)
        self.assertTrue(groups.isAncestorOf(hydrology.soil_groups_clip_button))
        self.assertTrue(hydrology.soil_groups_export_button.isHidden())
        panel = hydrology._internal_panel
        self.assertTrue(panel.details_button.isHidden())
        self.assertFalse(panel.rules_button.isVisible())
        active = hydrology.selected_po_source()
        self.assertIn(active, ('miteco500', 'adr100'))
        for source,section in hydrology.po_reference_panels.items():
            self.assertEqual(section.isVisible(), source == active)
            self.assertTrue(section.details_button.isHidden())
        self.assertFalse(hydrology.rainfall_group.isVisible())
        self.assertFalse(hydrology.rainfall_table.isVisible())
        self.assertFalse(hydrology.plots.isVisible())
        if active=='adr100':
            self.assertIn('27,50 mm', hydrology.p0_label.text())
            self.assertNotIn('28,50 mm', hydrology.po_miteco_label.text())
        else:
            self.assertIn('28,50 mm', hydrology.po_miteco_label.text())
            self.assertNotIn('27,50 mm', hydrology.p0_label.text())
        prefix = 'po' if active == 'adr100' else 'po_miteco'
        self.assertTrue(getattr(hydrology, prefix + '_clip_button').isEnabled())
        self.assertTrue(hydrology.soil_groups_clip_button.isEnabled())
        self.assertFalse(hydrology.soil_groups_export_button.isEnabled())
        for control in (hydrology.p0_label, hydrology.p0_statistics_label,
                        hydrology.po_miteco_label, hydrology.po_miteco_statistics_label,
                        hydrology.soil_groups_clip_button,
                        *(getattr(hydrology, prefix + '_' + suffix) for suffix in
                          ('ramp_button', 'export_button', 'buffer_check', 'edit_button'))):
            self.assertTrue(control.isVisible())
        table = hydrology.soil_groups_table
        self.assertFalse(table.isVisible())
        self.assertFalse(hydrology.clc2000_widget.table.isVisible())
        self.assertFalse(hydrology.po_internal_table.isVisible())
        self.assertTrue(hydrology.po_source_checks['internal'].isVisible())
        self.assertEqual(table.rowCount(), 4)
        self.assertEqual({table.item(row, 0).text(): table.item(row, 2).text()
                          for row in range(table.rowCount())}, {'A': '0', 'B': '0', **expected_soils})

    def _assert_chart_export(self, export):
        button = export.button
        self.assertTrue(button.isVisible())
        self.assertTrue(button.isEnabled())
        with patch('caumax_consulta.chart_export.QFileDialog.getSaveFileName',
                   return_value=('', '')) as chooser:
            button.click()
        chooser.assert_called_once()

    def _assert_morphology_page(self, dialog):
        self.assertTrue(dialog.morphology_button.isVisible())
        self.assertEqual(dialog.morphology_button.text(), 'Visor 3D')
        self.assertTrue(dialog.table.isVisible())
        self.assertGreater(dialog.table.rowCount(), 0)
        self.assertNotEqual(dialog.table.item(0, 1).text(), 'Calculando…')
        curve = dialog.hypsometry_widget
        terrain = dialog.course_terrain_widget
        for control in (curve.contours_check, curve.contour_interval, curve.dimensionless_check,
                        terrain.central_check, terrain.slope_check, terrain.plot):
            self.assertTrue(control.isVisible())
        self.assertTrue(curve.plot_data()['available'])
        self.assertEqual(terrain.axis_title, 'Pendiente (m/m)')
        for export in (curve.export, terrain.export):
            _, values, charts = export.dataset()
            self.assertGreater(len(values), 1)
            self.assertEqual(len(charts), 1)
            self._assert_chart_export(export)

    def test_bare_terrain_review_in_both_modes(self):
        from caumax_consulta.siose_ar_dialog import review
        from caumax_consulta.siose_wfs import tagged, decision_status
        from qgis.PyQt.QtWidgets import QDialog, QTableWidget, QDialogButtonBox
        rock, bare = (tagged(352), ()), (tagged(354), ())
        inventory = ({}, {}, {rock: 6000., bare: 4000.}, 10000.)

        def inspect(dlg):
            table = dlg.findChild(QTableWidget)
            button = dlg.findChild(QDialogButtonBox).button(QDialogButtonBox.Ok)
            # Old automatic CLC 331 selections must be reassessed.
            boxes = [table.cellWidget(i, 3) for i in range(2)]
            self.assertEqual([b.currentData() for b in boxes], ['33200','33300'])
            # Explicit alternative is still available and remains a hypothesis.
            boxes[0].setCurrentIndex(boxes[0].findData('33120'))
            button.click()
            return dlg.result()

        for dialog in self.dialogs:
            with self.subTest(source=dialog.query.source_kind), patch.object(QDialog, 'exec_', inspect):
                notes = {}
                chosen = review(dialog, inventory, notes, approved={rock:'33120',bare:'33120'},
                                prior_reasons={rock:'Auxiliar WFS · CLC2018 331',bare:'Auxiliar WFS · CLC2018 331'})
                self.assertEqual(chosen, {rock:'33120',bare:'33300'})
                self.assertEqual(decision_status(rock[0],chosen[rock],notes[rock]),'provisional')
                self.assertEqual(decision_status(bare[0],chosen[bare],notes[bare]),'provisional')

    def test_wetland_review_in_both_modes(self):
        from caumax_consulta.siose_ar_dialog import review
        from caumax_consulta.siose_wfs import tagged
        from qgis.PyQt.QtWidgets import QDialog, QTableWidget, QDialogButtonBox, QMessageBox
        salt, wet = (423, ()), (tagged(411), ())
        inventory = ({}, {}, {salt: 6000., wet: 4000.}, 10000.)

        def inspect(dlg):
            table = dlg.findChild(QTableWidget)
            button = dlg.findChild(QDialogButtonBox).button(QDialogButtonBox.Ok)
            mine, marsh = [table.cellWidget(i, 3) for i in range(2)]
            first, second = [table.cellWidget(i, 5) for i in range(2)]
            self.assertIsNone(mine.currentData())
            self.assertEqual(marsh.currentData(), '41100')
            mine.setCurrentIndex(mine.findData('42200'))
            first.setText('Balsas de evaporación')
            mine.setCurrentIndex(mine.findData('13100'))
            self.assertFalse(first.text())
            second.setText('Humedal sin desglose')
            marsh.setCurrentIndex(marsh.findData('32400-empantanadas'))
            self.assertFalse(second.text())
            with patch.object(QMessageBox, 'warning') as warning:
                button.click()
                first.setText('Mina a cielo abierto, ejemplo 2017')
                button.click()
                self.assertEqual(warning.call_count, 2)
                self.assertNotEqual(dlg.result(), QDialog.Accepted)
                second.setText('Vegetación leñosa e inundación, ejemplo 2017')
                button.click()
            return dlg.result()

        for dialog in self.dialogs:
            with self.subTest(source=dialog.query.source_kind), patch.object(QDialog, 'exec_', inspect):
                chosen = review(dialog, inventory, {})
                self.assertEqual(chosen, {salt: '13100', wet: '32400-empantanadas'})

    def test_pool_and_channel_review_in_both_modes(self):
        from caumax_consulta.siose_ar_dialog import review
        from caumax_consulta.siose_wfs import tagged, AUTO_PREFIXES, decision_status
        from qgis.PyQt.QtWidgets import QDialog, QTableWidget, QDialogButtonBox, QMessageBox
        pool, channel = (105, ()), (tagged(514), ())
        inventory = ({}, {}, {pool: 6000., channel: 4000.}, 10000.)
        why = 'Vaso con agua, observación sintética 2016'

        def inspect(dlg):
            table = dlg.findChild(QTableWidget)
            button = dlg.findChild(QDialogButtonBox).button(QDialogButtonBox.Ok)
            box, field = table.cellWidget(0, 3), table.cellWidget(0, 5)
            self.assertEqual(box.currentData(), '14220')
            box.setCurrentIndex(box.findData('51210'))
            self.assertEqual(field.text(), '')
            self.assertTrue(field.property('required'))
            other = table.cellWidget(1, 3)
            other_note = table.cellWidget(1, 5)
            self.assertEqual(other_note.text(), 'Ficha del embalse')
            other.setCurrentIndex(other.findData('51120'))
            self.assertEqual(other_note.text(), '')
            other.setCurrentIndex(other.findData('51220'))
            self.assertEqual(other_note.text(), 'Ficha del embalse')
            other.setCurrentIndex(other.findData('51120'))
            with patch.object(QMessageBox, 'warning') as warning:
                button.click()
                warning.assert_called_once()
                self.assertNotEqual(dlg.result(), QDialog.Accepted)
                field.setText(why)
                button.click()
            return dlg.result()

        for dialog in self.dialogs:
            with self.subTest(source=dialog.query.source_kind), patch.object(QDialog, 'exec_', inspect):
                notes = {}
                chosen = review(dialog, inventory, notes, approved={pool: '14220', channel: '51220'},
                                prior_reasons={pool: 'Antigua ficha del recinto', channel: 'Ficha del embalse'})
                self.assertEqual(chosen, {pool: '51210', channel: '51120'})
                self.assertEqual(notes[pool], why)
                self.assertFalse(notes[channel].startswith(AUTO_PREFIXES))
                self.assertEqual(decision_status(channel[0], '51120', notes[channel]), 'stable')

    def test_nursery_review_in_both_modes(self):
        from caumax_consulta.siose_ar_dialog import review
        from caumax_consulta.siose_wfs import tagged
        from qgis.PyQt.QtWidgets import QDialog, QTableWidget, QDialogButtonBox, QMessageBox
        key = (tagged(122), ())
        inventory = ({}, {}, {key: 10000.}, 10000.)
        why = 'Ficha de prueba 2016, vivero en secano'

        def inspect(dlg):
            table = dlg.findChild(QTableWidget)
            button = dlg.findChild(QDialogButtonBox).button(QDialogButtonBox.Ok)
            box, field = table.cellWidget(0, 3), table.cellWidget(0, 5)
            self.assertEqual(box.currentData(), '12100')
            field.setText('Almacén de prueba')
            box.setCurrentIndex(box.findData('21100-viveros'))
            self.assertTrue(field.property('required'))
            self.assertEqual(field.text(), '')
            self.assertIn('0 mm', box.toolTip())
            with patch.object(QMessageBox, 'warning') as warning:
                button.click()
                warning.assert_called_once()
                self.assertNotEqual(dlg.result(), QDialog.Accepted)
                field.setText(why)
                box.setCurrentIndex(box.findData('12100'))
                self.assertEqual(field.text(), 'Almacén de prueba')
                box.setCurrentIndex(box.findData('21100-viveros'))
                self.assertEqual(field.text(), why)
                button.click()
            return dlg.result()

        for dialog in self.dialogs:
            with self.subTest(source=dialog.query.source_kind), patch.object(QDialog, 'exec_', inspect):
                notes = {}
                chosen = review(dialog, inventory, notes, approved={key: '21100-viveros'},
                                prior_reasons={key: 'Auxiliar WFS · CLC2018 211'})
                self.assertEqual(chosen, {key: '21100-viveros'})
                self.assertEqual(notes, {key: why})

    def test_siose_composite_review_in_both_modes(self):
        from caumax_consulta.siose_ar_dialog import review
        from caumax_consulta.siose_wfs import tagged, decision_status
        from qgis.PyQt.QtWidgets import QDialog
        from json import dumps
        def key(code, candidates):
            info = dict(detail='SIGPAC 2026 regadío declarado', candidate_rules=candidates,
                        temporal_difference=True)
            return (tagged(code), (), (), None, dumps(info))
        woody = key(236, ['24222'])
        mixed = key(250, ['24120'])
        fruit = key(232, ['22223', '22222'])
        inventory = ({}, {}, {woody: 4000., mixed: 4000., fruit: 2000.}, 10000.)
        old = {woody: '24222', mixed: '24120', fruit: '22222'}
        for dialog in self.dialogs:
            with self.subTest(source=dialog.query.source_kind), patch.object(
                    QDialog, 'exec_', return_value=QDialog.Accepted):
                prior = {woody: 'Auxiliar WFS · CLC2018', mixed: 'Provisional WFS · SIGPAC 2026',
                         fruit: 'Auxiliar WFS · SIGPAC 2026'}
                notes = {}
                automatic = review(dialog, inventory, notes, approved=old, prior_reasons=prior)
                self.assertEqual(automatic, {woody: '24212', mixed: '24230-R', fruit: '22210'})
                for k, rule in automatic.items():
                    self.assertEqual(decision_status(k[0], rule, notes[k]), 'provisional')
                    self.assertIn('SIGPAC 2026', notes[k])
                prior = {woody: 'Justificación de prueba, ficha 2016',
                         fruit: 'Ficha de prueba de tropicales en regadío, 2016',
                         mixed: 'Hipótesis WFS · alternativa escogida por el usuario sin evidencia externa.'}
                manual = review(dialog, inventory, notes, approved=old, prior_reasons=prior)
                self.assertEqual(manual, old)
                self.assertEqual(notes[woody], prior[woody])
                self.assertEqual(notes[fruit], prior[fruit])
                self.assertEqual(decision_status(mixed[0], manual[mixed], notes[mixed]), 'provisional')

    def test_siose_transport_review_in_both_modes(self):
        from caumax_consulta.siose_ar_dialog import review
        from caumax_consulta.siose_wfs import tagged, decision_status
        from qgis.PyQt.QtWidgets import QDialog, QTableWidget, QDialogButtonBox, QMessageBox
        from json import dumps
        airport=(tagged(163),(),(),None,dumps({'detail':'CLC2018 142',
                     'candidate_rules':['14200','14220'],'temporal_difference':False}))
        railway=(145,())
        inventory=({}, {}, {airport:5000.,railway:5000.},10000.)
        old={airport:'14220',railway:'12220'}
        def inspect(dlg):
            table=dlg.findChild(QTableWidget)
            boxes={table.item(i,0).text().split(' · ')[0]:i for i in range(table.rowCount())}
            a,b=boxes['CODIIGE 163'],boxes['145']
            airport_box,rail_box=[table.cellWidget(i,3) for i in (a,b)]
            self.assertEqual(airport_box.currentData(),'12400')
            self.assertIsNone(rail_box.currentData())
            rail_box.setCurrentIndex(rail_box.findData('12220'))
            airport_box.setCurrentIndex(airport_box.findData('14220'))
            self.assertTrue(table.cellWidget(a,5).property('required'))
            self.assertTrue(table.cellWidget(b,5).property('required'))
            with patch.object(QMessageBox,'warning'):
                dlg.findChild(QDialogButtonBox).button(QDialogButtonBox.Ok).click()
                self.assertNotEqual(dlg.result(),QDialog.Accepted)
            for i in (a,b):
                table.cellWidget(i,5).setText('Ficha documental sintética 2017')
            dlg.findChild(QDialogButtonBox).button(QDialogButtonBox.Ok).click()
            return dlg.result()
        for dialog in self.dialogs:
            with self.subTest(source=dialog.query.source_kind),patch.object(QDialog,'exec_',inspect):
                notes={}
                selected=review(dialog,inventory,notes,approved=old,
                    prior_reasons={airport:'Auxiliar WFS · CLC2018',railway:''})
                self.assertEqual(selected,old)
                self.assertEqual(decision_status(airport[0],selected[airport],notes[airport]),'supervisada')
                self.assertEqual(notes[railway],'Ficha documental sintética 2017')

    def test_siose_linear_road_review_in_both_modes(self):
        from caumax_consulta.siose_ar_dialog import review
        from caumax_consulta.siose_wfs import tagged, decision_status
        from qgis.PyQt.QtWidgets import QDialog, QTableWidget, QDialogButtonBox, QMessageBox
        web=(tagged(161),()); path=(144,(),(4111,)); street=(143,(),(5000,))
        inventory=({}, {}, {web:5000.,path:3000.,street:2000.},10000.)
        old={web:'12220',path:'33300',street:'11200'}
        result={web:'12220',path:'12200',street:'12200'}
        def inspect(dlg):
            table=dlg.findChild(QTableWidget)
            boxes=[table.cellWidget(i,3) for i in range(3)]
            self.assertEqual(boxes[0].currentData(),'12200')
            self.assertIsNone(boxes[1].currentData())
            self.assertIsNone(boxes[2].currentData())
            for i,rule in enumerate(result.values()):
                boxes[i].setCurrentIndex(boxes[i].findData(rule))
                self.assertTrue(table.cellWidget(i,5).property('required'))
            with patch.object(QMessageBox,'warning'):
                dlg.findChild(QDialogButtonBox).button(QDialogButtonBox.Ok).click()
                self.assertNotEqual(dlg.result(),QDialog.Accepted)
            field=table.cellWidget(1,5)
            field.setText('Ficha sintética de vía, firme, geometría y fecha 2017')
            boxes[1].setCurrentIndex(boxes[1].findData('33300'))
            self.assertEqual(field.text(),'')
            boxes[1].setCurrentIndex(boxes[1].findData('12200'))
            self.assertIn('Ficha sintética',field.text())
            for i in (0,2):
                table.cellWidget(i,5).setText('Ficha sintética de tipo de vía y firme, geometría y fecha 2017')
            dlg.findChild(QDialogButtonBox).button(QDialogButtonBox.Ok).click()
            return dlg.result()
        for dialog in self.dialogs:
            with self.subTest(source=dialog.query.source_kind),patch.object(QDialog,'exec_',inspect):
                notes={}
                selected=review(dialog,inventory,notes,approved=old,
                    prior_reasons={web:'Auxiliar WFS · CLC2018',path:'',street:''})
                self.assertEqual(selected,result)
                self.assertEqual(decision_status(web[0],selected[web],notes[web]),'supervisada')

    def test_po_soil_apply_defaults_to_igme_in_both_modes(self):
        for dialog in self.dialogs:
            with self.subTest(source=dialog.query.source_kind), \
                    patch.object(dialog._internal_po_controller, 'schedule'):
                self._show(dialog)
                self._select_tab(dialog, dialog.analysis_tab_ids.index(3))
                hydrology = dialog.basin_hydrology_widget
                hydrology.set_po_source('internal')
                soil = hydrology.po_soil_widget
                self.assertTrue(soil.checks['igme'].isChecked())
                self.assertTrue(soil.checks['hysogs'].isChecked())
                self.assertTrue(soil.apply.isVisible())
                self.assertTrue(soil.apply.isEnabled())
                self.assertEqual(soil.apply.currentText(), 'IGME-Permeabilidad')
                self.assertEqual(hydrology.po_soil_choice()['active'], 'igme')

                soil.apply.setCurrentIndex(soil.apply.findData('hysogs'))
                hydrology._refresh()
                self.assertEqual(soil.apply.currentText(), 'HYSOGs')
                self.assertEqual(hydrology.po_soil_choice()['active'], 'hysogs')

                soil.checks['igme'].click()
                self.assertFalse(soil.apply.isVisible())
                self.assertEqual(hydrology.po_soil_choice(), dict(checked=['hysogs'], active='hysogs'))
                soil.checks['igme'].click()
                self.assertTrue(soil.apply.isVisible())
                self.assertTrue(soil.checks['igme'].isChecked())
                self.assertTrue(soil.checks['hysogs'].isChecked())
                self.assertEqual(soil.apply.currentText(), 'IGME-Permeabilidad')
                self.assertEqual(hydrology.po_soil_choice()['active'], 'igme')
                dialog.hide()

    def test_po_busy_style_in_both_modes(self):
        from caumax_consulta.po_soil_widget import BUSY_STYLE, NEW_SOIL_CHOICE
        for dialog in self.dialogs:
            w = dialog.basin_hydrology_widget
            controls = w.siose_controls
            with self.subTest(source=dialog.query.source_kind), \
                    patch.object(w, 'selected_po_source', return_value='siose'), \
                    patch.object(w, 'po_soil_choice', return_value=NEW_SOIL_CHOICE):
                with patch.object(controls, 'calculation_state', return_value='En cálculo'):
                    controls.actions({})
                for label in (w.po_siose_label, w.po_siose_statistics_label):
                    self.assertIn(BUSY_STYLE, label.text())
                    self.assertIn('En cálculo', label.text())
                for label in w.po_soil_widget.values.values():
                    self.assertEqual(label.text(), 'Calculando')
                    self.assertEqual(label.styleSheet(), BUSY_STYLE)
                controls.status.setText('Descargando cubiertas SIOSE AR 2017 (WFS) y calculando P₀…')
                self.assertEqual(controls.status.styleSheet(), BUSY_STYLE)
                controls.status.setText('Consulta terminada.')
                self.assertEqual(controls.status.styleSheet(), '')
                with patch.object(controls, 'calculation_state', return_value='En espera'):
                    controls.actions({})
                self.assertNotIn(BUSY_STYLE, w.po_siose_label.text())
                for label in w.po_soil_widget.values.values():
                    self.assertEqual(label.styleSheet(), '')

    def test_nave_review_in_both_modes(self):
        from caumax_consulta.siose_ar_dialog import review
        from qgis.PyQt.QtWidgets import QDialog,QTableWidget,QDialogButtonBox,QMessageBox
        for key,rule,evidence in [
                ((101,(27,),(4200,)),'12100','Ensayo 2017, nave logística, cubierta sellada y drenaje según plano.'),
                ((101,(27,)),'12100-granjas','Ensayo 2017, explotación ganadera acreditada, cubierta y drenaje según plano.')]:
            inventory=({}, {}, {key:2500.},2500.)
            def inspect(dlg):
                table=dlg.findChild(QTableWidget)
                box=table.cellWidget(0,3)
                self.assertIsNone(box.currentData())
                self.assertGreaterEqual(box.findData(rule),0)
                box.setCurrentIndex(box.findData(rule))
                field=table.cellWidget(0,5)
                self.assertTrue(field.property('required'))
                ok=dlg.findChild(QDialogButtonBox).button(QDialogButtonBox.Ok)
                with patch.object(QMessageBox,'warning') as warning:
                    ok.click()
                    warning.assert_called_once()
                    self.assertNotEqual(dlg.result(),QDialog.Accepted)
                field.setText(evidence)
                ok.click()
                return dlg.result()
            for dialog in self.dialogs:
                with self.subTest(source=dialog.query.source_kind,rule=rule),patch.object(QDialog,'exec_',inspect):
                    notes={}
                    selected=review(dialog,inventory,notes,approved={key:rule},prior_reasons={key:''})
                    self.assertEqual(selected,{key:rule})
                    self.assertEqual(notes[key],evidence)

    def test_native_community_review_in_both_modes(self):
        from caumax_consulta.siose_ar_dialog import review
        from qgis.PyQt.QtWidgets import QDialog,QTableWidget,QDialogButtonBox,QMessageBox
        key=(104,(),(3410,)); rule='14220'
        evidence='Ensayo sintético: recinto cultural, pavimento identificado, geometría, fecha y fuente.'
        inventory=({}, {}, {key:2500.},2500.)
        def inspect(dlg):
            table=dlg.findChild(QTableWidget); box=table.cellWidget(0,3)
            self.assertIsNone(box.currentData())
            self.assertGreaterEqual(box.findData(rule),0)
            box.setCurrentIndex(box.findData(rule))
            field=table.cellWidget(0,5); self.assertTrue(field.property('required'))
            ok=dlg.findChild(QDialogButtonBox).button(QDialogButtonBox.Ok)
            with patch.object(QMessageBox,'warning') as warning:
                ok.click(); warning.assert_called_once()
                self.assertNotEqual(dlg.result(),QDialog.Accepted)
            field.setText(evidence); ok.click()
            return dlg.result()
        for dialog in self.dialogs:
            with patch.object(QDialog,'exec_',inspect):
                notes={}
                self.assertEqual(review(dialog,inventory,notes),{key:rule})
                self.assertEqual(notes[key],evidence)

    def test_native_utility_review_in_both_modes(self):
        from caumax_consulta.siose_ar_dialog import review
        from qgis.PyQt.QtWidgets import QDialog,QTableWidget,QDialogButtonBox,QMessageBox
        key=(104,(),(4332,)); rule='12120'
        evidence='Ensayo sintético: recinto de reciclaje, pavimento identificado, geometría, fecha y fuente.'
        inventory=({}, {}, {key:2500.},2500.)
        def inspect(dlg):
            table=dlg.findChild(QTableWidget); box=table.cellWidget(0,3)
            self.assertIsNone(box.currentData())
            self.assertGreaterEqual(box.findData(rule),0)
            box.setCurrentIndex(box.findData(rule))
            field=table.cellWidget(0,5); self.assertTrue(field.property('required'))
            ok=dlg.findChild(QDialogButtonBox).button(QDialogButtonBox.Ok)
            with patch.object(QMessageBox,'warning') as warning:
                ok.click(); warning.assert_called_once()
                self.assertNotEqual(dlg.result(),QDialog.Accepted)
            field.setText(evidence); ok.click()
            return dlg.result()
        for dialog in self.dialogs:
            with patch.object(QDialog,'exec_',inspect):
                notes={}
                self.assertEqual(review(dialog,inventory,notes),{key:rule})
                self.assertEqual(notes[key],evidence)

    def test_vessel_and_waste_review_in_both_modes(self):
        from caumax_consulta.siose_ar_dialog import review
        from caumax_consulta.siose_wfs import tagged
        from qgis.PyQt.QtWidgets import QDialog,QTableWidget,QDialogButtonBox,QMessageBox
        for key,initial,alt in [((106,(),(4321,)),None,'12120'),((tagged(172),()),'13200','12120')]:
            inventory=({}, {}, {key:2500.},2500.)
            evidence='Ensayo 2017: vaso de tratamiento biológico, actividad, perímetro, cubierta y fuente.'
            def inspect(dlg):
                table=dlg.findChild(QTableWidget)
                box=table.cellWidget(0,3)
                field=table.cellWidget(0,5)
                self.assertEqual(box.currentData(),initial)
                box.setCurrentIndex(box.findData(alt))
                self.assertTrue(field.property('required'))
                self.assertFalse(field.text())
                ok=dlg.findChild(QDialogButtonBox).button(QDialogButtonBox.Ok)
                with patch.object(QMessageBox,'warning') as warning:
                    ok.click()
                    warning.assert_called_once()
                    self.assertNotEqual(dlg.result(),QDialog.Accepted)
                field.setText(evidence)
                box.setCurrentIndex(box.findData('51220' if initial is None else '13200'))
                self.assertFalse(field.text())
                box.setCurrentIndex(box.findData(alt))
                self.assertEqual(field.text(),evidence)
                ok.click()
                return dlg.result()
            for dialog in self.dialogs:
                with self.subTest(source=dialog.query.source_kind,key=key),patch.object(QDialog,'exec_',inspect):
                    notes={}
                    chosen=review(dialog,inventory,notes,approved={key:alt},
                        prior_reasons={key:'Auxiliar WFS · CLC2018 121'})
                    self.assertEqual(chosen,{key:alt})
                    self.assertEqual(notes[key],evidence)

    def test_energy_review_in_both_modes(self):
        from caumax_consulta.siose_ar_dialog import review
        from caumax_consulta.siose_wfs import tagged
        from qgis.PyQt.QtWidgets import QDialog,QTableWidget,QDialogButtonBox,QMessageBox
        for key,initial in [((111,(),(2442,)),None),((tagged(171),()),'12120')]:
            inventory=({}, {}, {key:2500.},2500.)
            evidence='Ensayo 2017: producción solar, cubierta y suelo inferior, perímetro y drenaje según planos.'
            def inspect(dlg):
                table=dlg.findChild(QTableWidget)
                box=table.cellWidget(0,3)
                field=table.cellWidget(0,5)
                self.assertEqual(box.currentData(),initial)
                self.assertGreaterEqual(box.findData('12110'),0)
                box.setCurrentIndex(box.findData('12110'))
                self.assertTrue(field.property('required'))
                self.assertFalse(field.text())
                ok=dlg.findChild(QDialogButtonBox).button(QDialogButtonBox.Ok)
                with patch.object(QMessageBox,'warning') as warning:
                    ok.click()
                    warning.assert_called_once()
                    self.assertNotEqual(dlg.result(),QDialog.Accepted)
                field.setText(evidence)
                ok.click()
                return dlg.result()
            for dialog in self.dialogs:
                with self.subTest(source=dialog.query.source_kind,key=key),patch.object(QDialog,'exec_',inspect):
                    notes={}
                    selected=review(dialog,inventory,notes,approved={key:'12110'},prior_reasons={key:'Auxiliar WFS · CLC2018 121'})
                    self.assertEqual(selected,{key:'12110'})
                    self.assertEqual(notes[key],evidence)

    def test_siose_channel_review_in_both_modes(self):
        from caumax_consulta.siose_ar_dialog import review
        from qgis.PyQt.QtWidgets import QDialog, QTableWidget, QDialogButtonBox, QMessageBox
        canopy=(320,(46,)); intermittent=(511,(52,))
        inventory=({}, {}, {canopy:6000.,intermittent:4000.},10000.)
        old={canopy:'32300',intermittent:'51110'}
        result={canopy:'51110',intermittent:'51110'}
        def inspect(dlg):
            table=dlg.findChild(QTableWidget)
            boxes=[table.cellWidget(i,3) for i in range(2)]
            for i,box in enumerate(boxes):
                self.assertIsNone(box.currentData())
                box.setCurrentIndex(box.findData('51110'))
                self.assertTrue(table.cellWidget(i,5).property('required'))
            with patch.object(QMessageBox,'warning'):
                dlg.findChild(QDialogButtonBox).button(QDialogButtonBox.Ok).click()
                self.assertNotEqual(dlg.result(),QDialog.Accepted)
            field=table.cellWidget(0,5)
            field.setText('Prueba sintética: toda la superficie de la firma es cauce confirmado; fecha 2017.')
            boxes[0].setCurrentIndex(boxes[0].findData('32300'))
            self.assertEqual(field.text(),'')
            boxes[0].setCurrentIndex(boxes[0].findData('51110'))
            self.assertIn('cauce confirmado',field.text())
            table.cellWidget(1,5).setText('Prueba sintética: lecho estacional comprobado, fecha 2017.')
            dlg.findChild(QDialogButtonBox).button(QDialogButtonBox.Ok).click()
            return dlg.result()
        for dialog in self.dialogs:
            with self.subTest(source=dialog.query.source_kind),patch.object(QDialog,'exec_',inspect):
                notes={}
                selected=review(dialog,inventory,notes,approved=old,prior_reasons={canopy:'',intermittent:''})
                self.assertEqual(selected,result)
                self.assertIn('cauce confirmado',notes[canopy])

    def test_siose_rural_review_in_both_modes(self):
        from caumax_consulta.siose_ar_dialog import review
        from caumax_consulta.siose_wfs import tagged, decision_status
        from qgis.PyQt.QtWidgets import QDialog, QTableWidget, QDialogButtonBox, QMessageBox
        farm=(tagged(121),()); rural=(101,(26,),(1120,)); open_area=(122,())
        inventory=({}, {}, {farm:5000.,rural:3000.,open_area:2000.},10000.)
        old={farm:'12100',rural:'12100-granjas',open_area:'33300'}
        def inspect(dlg):
            table=dlg.findChild(QTableWidget)
            boxes=[table.cellWidget(i,3) for i in range(3)]
            self.assertEqual(boxes[0].currentData(),'12100-granjas')
            self.assertIsNone(boxes[1].currentData())
            self.assertIsNone(boxes[2].currentData())
            for i,rule in enumerate(old.values()):
                boxes[i].setCurrentIndex(boxes[i].findData(rule))
                self.assertTrue(table.cellWidget(i,5).property('required'))
            with patch.object(QMessageBox,'warning'):
                dlg.findChild(QDialogButtonBox).button(QDialogButtonBox.Ok).click()
                self.assertNotEqual(dlg.result(),QDialog.Accepted)
            field=table.cellWidget(0,5)
            field.setText('Ficha sintética del recinto industrial 2017')
            boxes[0].setCurrentIndex(boxes[0].findData('12100-granjas'))
            self.assertEqual(field.text(),'')
            boxes[0].setCurrentIndex(boxes[0].findData('12100'))
            self.assertEqual(field.text(),'Ficha sintética del recinto industrial 2017')
            for i in (1,2):
                table.cellWidget(i,5).setText('Ficha sintética de geometría, cubierta y fecha 2017')
            dlg.findChild(QDialogButtonBox).button(QDialogButtonBox.Ok).click()
            return dlg.result()
        for dialog in self.dialogs:
            with self.subTest(source=dialog.query.source_kind),patch.object(QDialog,'exec_',inspect):
                notes={}
                selected=review(dialog,inventory,notes,approved=old,
                    prior_reasons={farm:'Auxiliar WFS · CLC2018',rural:'',open_area:''})
                self.assertEqual(selected,old)
                self.assertEqual(decision_status(farm[0],selected[farm],notes[farm]),'supervisada')

    def test_native_mining_review_reopens_old_profile_in_both_modes(self):
        from caumax_consulta.siose_ar_dialog import review
        from qgis.PyQt.QtWidgets import QDialog,QTableWidget,QDialogButtonBox,QMessageBox
        for key,old_rule,choice,other in [((132,(26,),(1330,)),'13100','23100','33300'),
                                         ((133,(),(1330,)),'13200','13100','13200'),
                                         ((101,(),(1330,)),'13100','12110','13100')]:
            inventory=({}, {}, {key:10000.},10000.)
            reason='Ensayo: actividad, material y cubierta efectiva delimitados, dato 2017.'
            def inspect(dlg):
                table=dlg.findChild(QTableWidget)
                box,field=table.cellWidget(0,3),table.cellWidget(0,5)
                self.assertIsNone(box.currentData())
                box.setCurrentIndex(box.findData(choice))
                self.assertTrue(field.property('required'))
                self.assertFalse(field.text())
                ok=dlg.findChild(QDialogButtonBox).button(QDialogButtonBox.Ok)
                with patch.object(QMessageBox,'warning') as warning:
                    ok.click()
                    warning.assert_called_once()
                    self.assertNotEqual(dlg.result(),QDialog.Accepted)
                field.setText(reason)
                box.setCurrentIndex(box.findData(other))
                self.assertFalse(field.text())
                box.setCurrentIndex(box.findData(choice))
                self.assertEqual(field.text(),reason)
                ok.click()
                return dlg.result()
            for dialog in self.dialogs:
                with self.subTest(source=dialog.query.source_kind,key=key),patch.object(QDialog,'exec_',inspect):
                    notes={}
                    chosen=review(dialog,inventory,notes,approved={key:old_rule},
                        prior_reasons={key:'Auxiliar WFS · CLC2018 131'})
                    self.assertEqual(chosen,{key:choice})
                    self.assertEqual(notes[key],reason)

    def test_urban_review_in_both_modes(self):
        from caumax_consulta.siose_ar_dialog import review
        from caumax_consulta.siose_wfs import tagged
        from qgis.PyQt.QtWidgets import QDialog,QTableWidget,QDialogButtonBox,QMessageBox
        for key,initial,choice,other in [((104,(),(5000,)),None,'11100','11200'),
                ((tagged(113),()),'11200','11210','11100')]:
            inventory=({}, {}, {key:10000.},10000.)
            reason='Ensayo sintético: actividad y cubierta delimitadas, fecha y fuente.'
            def inspect(dlg):
                table=dlg.findChild(QTableWidget)
                box,field=table.cellWidget(0,3),table.cellWidget(0,5)
                self.assertEqual(box.currentData(),initial)
                box.setCurrentIndex(box.findData(choice))
                self.assertTrue(field.property('required'))
                with patch.object(QMessageBox,'warning') as warning:
                    dlg.findChild(QDialogButtonBox).button(QDialogButtonBox.Ok).click()
                    warning.assert_called_once()
                field.setText(reason)
                box.setCurrentIndex(box.findData(other))
                self.assertFalse(field.text())
                box.setCurrentIndex(box.findData(choice))
                self.assertEqual(field.text(),reason)
                dlg.findChild(QDialogButtonBox).button(QDialogButtonBox.Ok).click()
                return dlg.result()
            for dialog in self.dialogs:
                with self.subTest(source=dialog.query.source_kind,key=key),patch.object(QDialog,'exec_',inspect):
                    notes={}
                    self.assertEqual(review(dialog,inventory,notes,approved={key:choice},
                        prior_reasons={key:'Auxiliar WFS · CLC2018 112'}),{key:choice})
                    self.assertEqual(notes[key],reason)

    def test_industry_review_in_both_modes(self):
        from caumax_consulta.siose_ar_dialog import review
        from caumax_consulta.siose_wfs import tagged
        from qgis.PyQt.QtWidgets import QDialog,QTableWidget,QDialogButtonBox,QMessageBox
        for key,initial,choice,other in [((104,(),(2220,)),None,'12300','12110'),
                ((tagged(130),()),'12110','12100','12300')]:
            inventory=({}, {}, {key:10000.},10000.)
            reason='Ensayo sintético: actividad y cubierta delimitadas, fecha y fuente.'
            def inspect(dlg):
                table=dlg.findChild(QTableWidget)
                box,field=table.cellWidget(0,3),table.cellWidget(0,5)
                self.assertEqual(box.currentData(),initial)
                box.setCurrentIndex(box.findData(choice))
                self.assertTrue(field.property('required'))
                with patch.object(QMessageBox,'warning') as warning:
                    dlg.findChild(QDialogButtonBox).button(QDialogButtonBox.Ok).click()
                    warning.assert_called_once()
                field.setText(reason)
                box.setCurrentIndex(box.findData(other))
                self.assertFalse(field.text())
                box.setCurrentIndex(box.findData(choice))
                self.assertEqual(field.text(),reason)
                dlg.findChild(QDialogButtonBox).button(QDialogButtonBox.Ok).click()
                return dlg.result()
            for dialog in self.dialogs:
                with self.subTest(source=dialog.query.source_kind,key=key),patch.object(QDialog,'exec_',inspect):
                    notes={}
                    self.assertEqual(review(dialog,inventory,notes,approved={key:choice},
                        prior_reasons={key:'Auxiliar WFS · CLC2018 121'}),{key:choice})
                    self.assertEqual(notes[key],reason)

    def test_recreation_review_in_both_modes(self):
        from caumax_consulta.siose_ar_dialog import review
        from caumax_consulta.siose_wfs import tagged
        from qgis.PyQt.QtWidgets import QDialog,QTableWidget,QDialogButtonBox,QMessageBox
        for key,initial,choice,other in [((104,(),(3133,)),None,'14220','12200'),
                ((tagged(140),()),'12120','14210','14200')]:
            inventory=({}, {}, {key:10000.},10000.)
            reason='Ensayo sintético: actividad y cubierta delimitadas, fecha y fuente.'
            def inspect(dlg):
                table=dlg.findChild(QTableWidget)
                box,field=table.cellWidget(0,3),table.cellWidget(0,5)
                self.assertEqual(box.currentData(),initial)
                box.setCurrentIndex(box.findData(choice))
                self.assertTrue(field.property('required'))
                with patch.object(QMessageBox,'warning') as warning:
                    dlg.findChild(QDialogButtonBox).button(QDialogButtonBox.Ok).click()
                    warning.assert_called_once()
                field.setText(reason)
                box.setCurrentIndex(box.findData(other))
                self.assertFalse(field.text())
                box.setCurrentIndex(box.findData(choice))
                self.assertEqual(field.text(),reason)
                dlg.findChild(QDialogButtonBox).button(QDialogButtonBox.Ok).click()
                return dlg.result()
            for dialog in self.dialogs:
                with self.subTest(source=dialog.query.source_kind,key=key),patch.object(QDialog,'exec_',inspect):
                    notes={}
                    self.assertEqual(review(dialog,inventory,notes,approved={key:choice},
                        prior_reasons={key:'Auxiliar WFS · CLC2018 142'}),{key:choice})
                    self.assertEqual(notes[key],reason)

    def test_port_air_review_in_both_modes(self):
        from caumax_consulta.siose_ar_dialog import review
        from caumax_consulta.siose_wfs import tagged
        from qgis.PyQt.QtWidgets import QDialog,QTableWidget,QDialogButtonBox,QMessageBox
        for key,initial,choice,other in [((104,(),(4130,)),None,'12400','14200'),
                ((tagged(162),()),'12300','12110','12300')]:
            inventory=({}, {}, {key:10000.},10000.)
            reason='Ensayo sintético: actividad y cubierta delimitadas, fecha y fuente.'
            def inspect(dlg):
                table=dlg.findChild(QTableWidget)
                box,field=table.cellWidget(0,3),table.cellWidget(0,5)
                self.assertEqual(box.currentData(),initial)
                box.setCurrentIndex(box.findData(choice))
                self.assertTrue(field.property('required'))
                with patch.object(QMessageBox,'warning') as warning:
                    dlg.findChild(QDialogButtonBox).button(QDialogButtonBox.Ok).click()
                    warning.assert_called_once()
                field.setText(reason)
                box.setCurrentIndex(box.findData(other))
                self.assertFalse(field.text())
                box.setCurrentIndex(box.findData(choice))
                self.assertEqual(field.text(),reason)
                dlg.findChild(QDialogButtonBox).button(QDialogButtonBox.Ok).click()
                return dlg.result()
            for dialog in self.dialogs:
                with self.subTest(source=dialog.query.source_kind,key=key),patch.object(QDialog,'exec_',inspect):
                    notes={}
                    self.assertEqual(review(dialog,inventory,notes,approved={key:choice},
                        prior_reasons={key:'Auxiliar WFS · CLC2018 124'}),{key:choice})
                    self.assertEqual(notes[key],reason)

    def test_wetland_review_requires_per_rule_evidence_in_both_modes(self):
        from caumax_consulta.siose_ar_dialog import review
        from caumax_consulta.siose_wfs import tagged
        from qgis.PyQt.QtWidgets import QDialog,QTableWidget,QDialogButtonBox,QMessageBox
        for key,initial,choice in [((400,()),None,'41100'),((tagged(412),()),'41200','41100')]:
            inventory=({}, {}, {key:10000.},10000.)
            reason='Ensayo sintético: cubierta, sustrato, fecha y geometría comprobadas.'
            def inspect(dlg):
                table=dlg.findChild(QTableWidget)
                box,field=table.cellWidget(0,3),table.cellWidget(0,5)
                self.assertEqual(box.currentData(),initial)
                box.setCurrentIndex(box.findData(choice))
                self.assertTrue(field.property('required'))
                with patch.object(QMessageBox,'warning') as warning:
                    dlg.findChild(QDialogButtonBox).button(QDialogButtonBox.Ok).click()
                    warning.assert_called_once()
                field.setText(reason)
                box.setCurrentIndex(box.findData('41200'))
                self.assertFalse(field.text())
                box.setCurrentIndex(box.findData(choice))
                self.assertEqual(field.text(),reason)
                dlg.findChild(QDialogButtonBox).button(QDialogButtonBox.Ok).click()
                return dlg.result()
            for dialog in self.dialogs:
                with self.subTest(source=dialog.query.source_kind,key=key),patch.object(QDialog,'exec_',inspect):
                    notes={}
                    self.assertEqual(review(dialog,inventory,notes),{key:choice})
                    self.assertEqual(notes[key],reason)

    def test_siose_mining_review_in_both_modes(self):
        from caumax_consulta.siose_ar_dialog import review
        from caumax_consulta.siose_wfs import tagged, decision_status
        from qgis.PyQt.QtWidgets import QDialog, QTableWidget, QDialogButtonBox, QMessageBox
        from json import dumps
        mine=(tagged(123),(),(),None,dumps({'detail':'CLC2018 132',
                      'candidate_rules':['13200'],'temporal_difference':False}))
        inventory=({}, {}, {mine:10000.},10000.)
        reason='Ejemplo sintético: depósito delimitado, 2017'
        def inspect(dlg):
            table=dlg.findChild(QTableWidget)
            box,field=table.cellWidget(0,3),table.cellWidget(0,5)
            self.assertEqual(box.currentData(),'13100')
            field.setText('Fuente de extracción, no del depósito')
            box.setCurrentIndex(box.findData('13200'))
            self.assertEqual(field.text(),'')
            self.assertTrue(field.property('required'))
            with patch.object(QMessageBox,'warning'):
                dlg.findChild(QDialogButtonBox).button(QDialogButtonBox.Ok).click()
                self.assertNotEqual(dlg.result(),QDialog.Accepted)
            field.setText(reason)
            dlg.findChild(QDialogButtonBox).button(QDialogButtonBox.Ok).click()
            return dlg.result()
        for dialog in self.dialogs:
            with self.subTest(source=dialog.query.source_kind),patch.object(QDialog,'exec_',inspect):
                notes={}
                selected=review(dialog,inventory,notes,approved={mine:'13200'},
                    prior_reasons={mine:'Auxiliar WFS · CLC2018 132'})
                self.assertEqual(selected,{mine:'13200'})
                self.assertEqual(notes[mine],reason)
                self.assertEqual(decision_status(mine[0],selected[mine],notes[mine]),'supervisada')

    def test_siose_abandoned_woody_review_in_both_modes(self):
        from caumax_consulta.siose_ar_dialog import review
        from qgis.PyQt.QtWidgets import QDialog, QTableWidget, QDialogButtonBox, QMessageBox
        key=(232,(38,))
        inventory=({}, {}, {key:10000.},10000.)
        reason='Ejemplo sintético: matorral esclerófilo, ortofoto 2017, geometría comprobada'
        def inspect(dlg):
            table=dlg.findChild(QTableWidget)
            box,field=table.cellWidget(0,3),table.cellWidget(0,5)
            self.assertIsNone(box.currentData())
            box.setCurrentIndex(box.findData('32200'))
            self.assertTrue(field.property('required'))
            field.setText('Formación mesófila')
            box.setCurrentIndex(box.findData('32300'))
            self.assertEqual(field.text(),'')
            with patch.object(QMessageBox,'warning'):
                dlg.findChild(QDialogButtonBox).button(QDialogButtonBox.Ok).click()
                self.assertNotEqual(dlg.result(),QDialog.Accepted)
            field.setText(reason)
            dlg.findChild(QDialogButtonBox).button(QDialogButtonBox.Ok).click()
            return dlg.result()
        for dialog in self.dialogs:
            with self.subTest(source=dialog.query.source_kind),patch.object(QDialog,'exec_',inspect):
                notes={}
                selected=review(dialog,inventory,notes,approved={key:'21100-abandonadas'},
                    prior_reasons={key:''})
                self.assertEqual(selected,{key:'32300'})
                self.assertEqual(notes[key],reason)

    def test_siose_fruit_exception_review_in_both_modes(self):
        from caumax_consulta.siose_ar_dialog import review
        from caumax_consulta.siose_wfs import tagged
        from qgis.PyQt.QtWidgets import QDialog, QTableWidget, QDialogButtonBox, QMessageBox
        for key in ((224,(38,)),(tagged(232),())):
            inventory=({}, {}, {key:10000.},10000.)
            reason='Ejemplo sintético: algarrobo, estructura de frondosa espesa, fuente y fecha 2017'
            def inspect(dlg):
                table=dlg.findChild(QTableWidget)
                box,field=table.cellWidget(0,3),table.cellWidget(0,5)
                box.setCurrentIndex(box.findData('22210'))
                field.setText('Fuente de frutal de secano')
                box.setCurrentIndex(box.findData('31100'))
                self.assertEqual(field.text(),'')
                self.assertTrue(field.property('required'))
                with patch.object(QMessageBox,'warning'):
                    dlg.findChild(QDialogButtonBox).button(QDialogButtonBox.Ok).click()
                    self.assertNotEqual(dlg.result(),QDialog.Accepted)
                field.setText(reason)
                dlg.findChild(QDialogButtonBox).button(QDialogButtonBox.Ok).click()
                return dlg.result()
            for dialog in self.dialogs:
                with self.subTest(key=key,source=dialog.query.source_kind),patch.object(QDialog,'exec_',inspect):
                    notes={}
                    self.assertEqual(review(dialog,inventory,notes),{key:'31100'})
                    self.assertEqual(notes[key],reason)

    def test_siose_grass_review_in_both_modes(self):
        from caumax_consulta.siose_ar_dialog import review
        from caumax_consulta.siose_wfs import tagged
        from qgis.PyQt.QtWidgets import QDialog, QTableWidget, QDialogButtonBox, QMessageBox
        for key,first,last in (((200,(),(),14),'23100','21210-R'),
                               ((290,()),'23100','23100-arbolados'),
                               ((tagged(240),()),'23100','24330')):
            reason='Caso sintético: cubierta, estructura y manejo identificados en fuente de 2017'
            def inspect(dlg):
                table=dlg.findChild(QTableWidget)
                box,field=table.cellWidget(0,3),table.cellWidget(0,5)
                box.setCurrentIndex(box.findData(first))
                field.setText('Fuente distinta de la alternativa elegida')
                box.setCurrentIndex(box.findData(last))
                self.assertEqual(field.text(),'')
                self.assertTrue(field.property('required'))
                with patch.object(QMessageBox,'warning'):
                    dlg.findChild(QDialogButtonBox).button(QDialogButtonBox.Ok).click()
                    self.assertNotEqual(dlg.result(),QDialog.Accepted)
                field.setText(reason)
                dlg.findChild(QDialogButtonBox).button(QDialogButtonBox.Ok).click()
                return dlg.result()
            for dialog in self.dialogs:
                with self.subTest(key=key,source=dialog.query.source_kind),patch.object(QDialog,'exec_',inspect):
                    notes={}
                    self.assertEqual(review(dialog,({}, {}, {key:10000.},10000.),notes),{key:last})
                    self.assertEqual(notes[key],reason)

    def test_siose_association_review_in_both_modes(self):
        from caumax_consulta.siose_ar_dialog import review
        from caumax_consulta.siose_wfs import tagged
        from qgis.PyQt.QtWidgets import QDialog, QTableWidget, QDialogButtonBox, QMessageBox
        for key,first,last in (((251,()),'24212','24222'),((251,(38,)),'22100','32400'),
                               ((tagged(236),()),'24212','22221'),((200,(),(),22),'32100','32300'),
                               ((280,()),'21210-R','24120'),((210,(36,)),'21220','21210-R'),
                               ((tagged(150),()),'21210-R','24120'),((tagged(220),()),'21220','22221'),
                               ((200,(31,),(),31),'21100-cereales-R','21100-hortalizas-N'),
                               ((241,(32,),(),34),'22223','21210-N'),((tagged(235),()),'22200','21100-hortalizas-R'),
                               ((312,(40,),(),19),'31130','32410'),((316,(45,),(),20),'32400','32400-claras'),
                               ((tagged(311),()),'31100','31130'),((tagged(312),()),'31200','32420'),
                               ((210,(31,),(1600,),24),'24420','21100-cereales-R'),
                               ((302,(),(1600,),25),'24410','23100-arbolados'),
                               ((200,(),(),24),'24100','21100-cereales-R'),
                               ((101,(),(1600,),25),'11100','11210')):
            inventory=({}, {}, {key:10000.},10000.)
            reason='Ejemplo sintético: composición y cubierta, fuente y fecha 2017'
            def inspect(dlg):
                table=dlg.findChild(QTableWidget)
                box,field=table.cellWidget(0,3),table.cellWidget(0,5)
                box.setCurrentIndex(box.findData(first))
                field.setText('Fuente distinta de la alternativa elegida')
                box.setCurrentIndex(box.findData(last))
                self.assertEqual(field.text(),'')
                self.assertTrue(field.property('required'))
                with patch.object(QMessageBox,'warning'):
                    dlg.findChild(QDialogButtonBox).button(QDialogButtonBox.Ok).click()
                    self.assertNotEqual(dlg.result(),QDialog.Accepted)
                field.setText(reason)
                dlg.findChild(QDialogButtonBox).button(QDialogButtonBox.Ok).click()
                return dlg.result()
            for dialog in self.dialogs:
                with self.subTest(key=key,source=dialog.query.source_kind),patch.object(QDialog,'exec_',inspect):
                    notes={}
                    self.assertEqual(review(dialog,inventory,notes),{key:last})
                    self.assertEqual(notes[key],reason)

    def test_siose_grass_shrub_review_in_both_modes(self):
        from caumax_consulta.siose_ar_dialog import review
        from caumax_consulta.siose_wfs import tagged
        from qgis.PyQt.QtWidgets import QDialog, QTableWidget, QDialogButtonBox, QMessageBox
        from json import dumps
        key=(tagged(330),(),(),None,dumps({'detail':'CLC2018 322',
                            'candidate_rules':['32200'],'temporal_difference':False}))
        inventory=({}, {}, {key:10000.},10000.)
        reason='Ejemplo sintético: cubierta total escasa, ortofoto 2017, geometría comprobada'
        def inspect(dlg):
            table=dlg.findChild(QTableWidget)
            box,field=table.cellWidget(0,3),table.cellWidget(0,5)
            self.assertEqual(box.currentData(),'32300')
            field.setText('Fuente de matorral esclerófilo')
            box.setCurrentIndex(box.findData('33300'))
            self.assertEqual(field.text(),'')
            self.assertTrue(field.property('required'))
            with patch.object(QMessageBox,'warning'):
                dlg.findChild(QDialogButtonBox).button(QDialogButtonBox.Ok).click()
                self.assertNotEqual(dlg.result(),QDialog.Accepted)
            field.setText(reason)
            dlg.findChild(QDialogButtonBox).button(QDialogButtonBox.Ok).click()
            return dlg.result()
        for dialog in self.dialogs:
            with self.subTest(source=dialog.query.source_kind),patch.object(QDialog,'exec_',inspect):
                notes={}
                selected=review(dialog,inventory,notes,approved={key:'32200'},
                    prior_reasons={key:'Auxiliar WFS · CLC2018 322'})
                self.assertEqual(selected,{key:'33300'})
                self.assertEqual(notes[key],reason)

    def test_siose_service_review_in_both_modes(self):
        from caumax_consulta.siose_ar_dialog import review
        from caumax_consulta.siose_wfs import tagged, decision_status
        from qgis.PyQt.QtWidgets import QDialog
        from json import dumps

        cases = ((140, '141', '14100', '12120'),
                 (150, '242', '24223', '21210-R'),
                 (171, '121', '12110', '12120'),
                 (172, '121', '12120', '13200'),
                 (311, '324', '32410', '31100'), (312, '324', '32420', '31200'),
                 (313, '324', '32430', '31300'))
        old, defaults = {}, {}
        for code, family, previous, default in cases:
            info = dict(detail='CLC2018 ' + family, candidate_rules=[previous],
                        temporal_difference=False)
            key = (tagged(code), (), (), None, dumps(info))
            old[key], defaults[key] = previous, default
        inventory = ({}, {}, {key: 2500. for key in old}, 10000.)
        for dialog in self.dialogs:
            with self.subTest(source=dialog.query.source_kind), patch.object(
                    QDialog, 'exec_', return_value=QDialog.Accepted):
                notes = {}
                prior = {key: 'Auxiliar WFS · CLC2018' for key in old}
                automatic = review(dialog, inventory, notes, approved=old, prior_reasons=prior)
                self.assertEqual(automatic, defaults)
                for key, rule in automatic.items():
                    self.assertEqual(decision_status(key[0], rule, notes[key]), 'provisional')
                    self.assertIn('CLC2018', notes[key])
                prior = {key: 'Ficha de prueba de actividad y cubierta, 2017' for key in old}
                manual = review(dialog, inventory, notes, approved=old, prior_reasons=prior)
                self.assertEqual(manual, old)
                self.assertEqual(notes, prior)

    def test_tabs_show_the_same_widget_instances_with_existing_results_in_both_modes(self):
        for dialog in self.dialogs:
            with self.subTest(source=dialog.query.source_kind):
                snczi = dialog.query.source_kind != 'rational'
                if snczi:
                    self._seed_native_course_flows(dialog)
                self._show(dialog)
                # The fixture holds jobs in a fake queue. A local CAUMAX
                # installation can supply I1/Id even on the synthetic grid.
                task = dialog._torrentiality_controller._task
                if task is not None:
                    task.finished(task.run())
                # Exercise selected P₀ controls using synthetic statistics;
                # the fixture has no corresponding source TIFF to preview.
                self.enterContext(patch.object(dialog._po_auto_preview, 'fail'))
                dialog.basin_hydrology_widget.set_po_source('miteco500')
                state = self.fixture.seed_results(dialog, mean=27.5)
                query, analysis = dialog.query, dialog.analysis
                hydrology = dialog.basin_hydrology_widget
                quantiles = dialog.quantiles_widget
                course_flows = quantiles.course_profile
                if snczi:
                    quantiles.period_spin.setValue(25)
                dialog.course_terrain_widget.slope_check.setChecked(True)
                self._seed_soil_groups(dialog)
                flow_state = quantiles.snapshot()
                profile_state = course_flows.snapshot()
                morphology_values = tuple(dialog.table.item(row, 1).text()
                                          for row in range(dialog.table.rowCount()))
                context = dialog.context_mdt.text()
                tabs, scroll = dialog.analysis_tabs, dialog.body_scroll
                header = dialog.analysis_header
                smoothing = dialog.export_button.parentWidget()
                footer = dialog.report_button.parentWidget()
                discharge = quantiles if snczi else dialog.rational_frequency_widget
                terrain_sections = (dialog.morphology_button, dialog.morphology_group, dialog.terrain_raster_panel,
                                    dialog.hypsometry_widget, dialog.course_terrain_widget)
                sections = (*terrain_sections, discharge, dialog.basin_hydrology_widget)
                climate = dialog._agroclimate_controller.widget
                sections += (climate,)
                sections += (dialog.storm_blocks_widget,)
                sections += (dialog.progress,)

                self.assertIsInstance(tabs, QTabWidget)
                self.assertIsInstance(scroll, QScrollArea)
                count = 6
                self.assertEqual(tabs.count(), count)
                self.assertEqual(tabs.tabText(tabs.currentIndex()), 'Morfometría')
                self.assertTrue(dialog.morphology_group.isVisible())
                if snczi:
                    self.assertEqual(dialog.windowTitle(), 'HidroCAUMAX · SNCZI-Análisis Cuenca')
                else:
                    self.assertEqual(dialog.windowTitle(), 'HidroCAUMAX · IC-5.2-Análisis Cuenca')
                labels = ['Morfometría', 'Lluvias Máximas (Pd-T)', 'Agroclimático',
                          'Caudales Máximos (Qci-n)' if snczi else 'Caudales Máximos (Qp-T)',
                          'Umbral Po', 'Aguacero Bloques']
                self.assertEqual([tabs.tabText(i) for i in range(count)], labels)
                pages = tuple(tabs.widget(i) for i in range(count))
                self.assertLess(dialog.layout().indexOf(dialog.analysis_header_scroll), dialog.layout().indexOf(tabs))
                self.assertIs(header.layout().itemAt(0).widget(), dialog.resolution_group)
                self.assertIs(header.layout().itemAt(1).widget(), smoothing)
                self.assertFalse(tabs.isAncestorOf(header))
                self.assertLess(dialog.layout().indexOf(tabs), dialog.layout().indexOf(footer))
                self.assertFalse(tabs.isAncestorOf(footer))
                self.assertFalse(scroll.isAncestorOf(header))
                self.assertFalse(scroll.isAncestorOf(footer))
                self.assertEqual([scroll.widget().layout().itemAt(i).widget()
                                  for i in range(len(sections))], list(sections))

                changes = QSignalSpy(dialog.basin_hydrology_widget.changed)
                flow_changes = QSignalSpy(quantiles.changed)
                layer_ids = set(self.fixture.project.mapLayers())
                with patch.object(dialog, '_calculate_basin_hydrology') as recalculate:
                    for index in (*range(count), *reversed(range(count))):
                        self._select_tab(dialog, index)
                        section_id = dialog.analysis_tab_ids[index]
                        self.assertIs(tabs.currentWidget(), pages[index])
                        self.assertTrue(pages[index].isAncestorOf(dialog.analysis_content))
                        self.assertTrue(footer.isVisible())
                        for button in (dialog.save_project_button, dialog.open_project_button,
                                       dialog.report_button, dialog.close_button):
                            self.assertTrue(button.isVisible())
                        self.assertTrue(all(pages[index].isAncestorOf(section)
                                            for section in sections))
                        visible_sections = tuple(section for section in sections
                                                 if not section.isHidden())
                        if section_id == 1:
                            self.assertEqual(visible_sections, (hydrology,))
                            self._assert_precipitation_page(dialog, hydrology)
                        elif section_id == 2:
                            self.assertEqual(visible_sections, (discharge,))
                            self.assertEqual(quantiles.table.isVisible(), snczi)
                            self.assertEqual(quantiles.plots.isVisible(), snczi)
                            self.assertEqual(course_flows.graph.isVisible(), snczi)
                            self.assertEqual(course_flows.specific_graph.isVisible(), snczi)
                            if snczi:
                                self.assertEqual(course_flows._flows, [48] * 5)
                            else:
                                self.assertTrue(discharge.heading.isVisible())
                        elif section_id == 0:
                            self.assertEqual(visible_sections, terrain_sections)
                            self._assert_morphology_page(dialog)
                        elif section_id == 3:
                            self.assertEqual(visible_sections, (hydrology,))
                            expected_soils = {'C': '40', 'D': '60'} if snczi else {'C': '33,33', 'D': '66,67'}
                            self._assert_runoff_page(hydrology, expected_soils)
                        elif section_id == 5:
                            self.assertEqual(visible_sections, (climate,))
                            self.assertEqual(climate.table.rowCount(), 17)
                        else:
                            self.assertEqual(visible_sections, (dialog.storm_blocks_widget,))
                            if snczi:
                                # A concurrently open rational calculation must
                                # never supply another basin's rainfall.
                                own_inputs = deepcopy(dialog.storm_blocks_widget.inputs)
                                own_result = dialog.storm_blocks_widget.result
                                dialog.set_rational_storm_inputs(dict(
                                    area_km2=3., precipitation_mm=84.32,
                                    concentration_time_h=.5, torrentiality=10.,
                                    return_period=100.))
                                self.assertEqual(dialog.storm_blocks_widget.inputs, own_inputs)
                                self.assertIs(dialog.storm_blocks_widget.result, own_result)
                        for other in (page for page in pages if page is not pages[index]):
                            self.assertFalse(other.isAncestorOf(scroll))
                        self.assertIs(dialog.body_scroll, scroll)
                        self.assertIs(dialog.analysis, analysis)
                        self.assertIs(dialog.query, query)
                        self.assertEqual(dialog.context_mdt.text(), context)
                        self.assertEqual(dialog.basin_hydrology_widget.snapshot(), state)
                        self.assertEqual(quantiles.snapshot(), flow_state)
                        self.assertEqual(course_flows.snapshot(), profile_state)
                        self.assertEqual(tuple(dialog.table.item(row, 1).text()
                                               for row in range(dialog.table.rowCount())), morphology_values)
                    recalculate.assert_not_called()
                self.assertEqual(len(changes), 0)
                self.assertEqual(len(flow_changes), 0)
                self.assertEqual(set(self.fixture.project.mapLayers()), layer_ids)
                dialog.hide()

    def _wait_for_terrain(self, panel, layer_count):
        for _ in range(160):
            if panel._task is None:
                break
            QTest.qWait(15)
        self.assertIsNone(panel._task, 'La tarea de ráster no terminó.')
        self.assertEqual(len(panel._layers), layer_count, panel.status.text())
        self.assertFalse(panel.status.isVisible(), panel.status.text())

    def _set_terrain_course(self, dialog, resolution):
        pointers = np.zeros((7, 7), dtype=np.uint8)
        pointers[5, 1:3] = 1
        pointers[4:6, 3] = 64
        elevations = np.full((7, 7), 100., dtype=np.float32)
        elevations[4, 3], elevations[5, 3], elevations[5, 2], elevations[5, 1] = 102, 108, 119, 135
        x, y = dialog.query.x, dialog.query.y
        transform = (x - 3.5 * resolution, resolution, 0, y + 3.5 * resolution, 0, -resolution)
        prefix = f'{dialog.query.source_kind}-{resolution}'
        paths = []
        for label, data, kind, nodata in (('directions', pointers, gdal.GDT_Byte, 255),
                                          ('dem', elevations, gdal.GDT_Float32, -9999)):
            path = str(self.fixture.folder / f'{prefix}-{label}.tif')
            dataset = gdal.GetDriverByName('GTiff').Create(path, 7, 7, 1, kind)
            dataset.SetProjection(dialog.query.crs.toWkt())
            dataset.SetGeoTransform(transform)
            dataset.GetRasterBand(1).SetNoDataValue(nodata)
            dataset.GetRasterBand(1).WriteArray(data)
            dataset = None
            paths.append(path)
        dialog.analysis = analyze_basin(*paths, x, y)
        dialog.query = replace(dialog.query, directions_path=paths[0], dem_path=paths[1])
        dialog._display_analysis()

    def test_terrain_controls_fit_without_horizontal_scrolling_in_both_basin_modes(self):
        for dialog in self.dialogs:
            self._show(dialog)
            self._select_tab(dialog, 0)
            panel = dialog.terrain_raster_panel
            self.assertFalse(panel.findChildren(QScrollArea))
            self.assertEqual(panel.export_button.text(), 'Exportar rásteres')
            self.assertLess(panel.transparency_slider.width(), 64)
            for width in (550, 380, 680, 1024, 550):
                with self.subTest(source=dialog.query.source_kind, width=width):
                    dialog.resize(width, 720)
                    QTest.qWait(120)
                    scroll = dialog.body_scroll.horizontalScrollBar()
                    if width == 380:
                        # With large system fonts other SNCZI controls can impose a
                        # wider outer dialog. Measure the panel's own contribution.
                        panel.hide()
                        QTest.qWait(120)
                        baseline = scroll.maximum()
                        panel.show()
                        QTest.qWait(120)
                        self.assertLessEqual(scroll.maximum(), baseline)
                    else:
                        self.assertEqual(scroll.maximum(), 0)
                    if width == 1024:
                        self.assertEqual(len({check.y() for check in panel.checkboxes.values()}), 1)
                    boxes = []
                    for control in (*panel.checkboxes.values(), panel.slope_units,
                                    panel.transparency_slider, panel.export_button):
                        self.assertTrue(control.isVisibleTo(dialog))
                        box = control.geometry()
                        self.assertTrue(panel._row.rect().contains(box))
                        self.assertGreaterEqual(box.width(), control.minimumSizeHint().width())
                        self.assertFalse(any(box.intersects(other) for other in boxes))
                        boxes.append(box)
                    self.assertEqual(panel.checkboxes['slope'].y(), panel.slope_units.y())
                    self.assertLess(panel.transparency_slider.geometry().right(), panel.export_button.x())
                    self.assertTrue(panel.export_button.geometry().top() <= panel.transparency_slider.y()
                                    <= panel.export_button.geometry().bottom())

    def test_terrain_checkbox_row_generates_clipped_rasters_in_both_basin_modes(self):
        expected = (
            'Pendiente', 'TRI', 'TPI',
            'Geomorphons', 'Dirección flujo D8', 'Acumulación Flujo', 'Sombreado multi-d',
        )
        active = np.array([[False, False, True], [False, False, True], [True, True, True]])
        project = self.fixture.project
        task_application = SimpleNamespace(taskManager=lambda: self.terrain_task_manager)
        for dialog in self.dialogs:
            with self.subTest(source=dialog.query.source_kind), patch.multiple(
                    'caumax_consulta.terrain_raster_panel', QgsApplication=task_application,
                    results_directory=lambda *args, **kwargs: self.fixture.folder):
                self._set_terrain_course(dialog, 25)
                self._show(dialog)
                dialog.resize(680, 720)
                self._select_tab(dialog, 0)
                panel = dialog.terrain_raster_panel
                self.assertEqual(panel.title(), 'Rásteres Morfología y Drenaje')
                self.assertTrue(panel.isVisibleTo(dialog))
                self.assertTrue(panel.export_button.isVisible())
                self.assertFalse(panel.export_button.icon().isNull())
                self.assertFalse(panel.export_button.isEnabled())
                self.assertEqual(panel.slope_units.currentText(), '%')
                self.assertLess(panel.checkboxes['slope'].geometry().right(), panel.slope_units.x())
                self.assertEqual((panel.transparency_slider.minimum(), panel.transparency_slider.maximum()), (0, 100))
                self.assertEqual(panel.transparency_slider.value(), 0)
                self.assertLess(panel.transparency_slider.geometry().right(), panel.export_button.x())
                self.assertEqual(tuple(check.accessibleName() for check in panel.checkboxes.values()), expected)
                positions = [check.mapTo(panel._row, QPoint(check.width() // 2, 0))
                             for check in panel.checkboxes.values()]
                # Preserve reading order when longer system font metrics require
                # a second line. One line remains mandatory whenever it fits.
                ordering = [(pos.y(), pos.x()) for pos in positions]
                self.assertEqual(ordering, sorted(ordering))
                controls = [*panel.checkboxes.values(), panel.slope_units]
                gap = panel._toolbar.spacing()
                needed = sum(control.sizeHint().width() for control in controls) + gap * (len(controls) - 1)
                rows = {pos.y() for pos in positions}
                self.assertLessEqual(len(rows), 1 if needed <= panel._row.width() else 2)
                self.assertEqual(dialog.body_scroll.horizontalScrollBar().maximum(), 0)
                for _ in range(160):
                    if panel._interpretation_task is None:
                        break
                    QTest.qWait(15)
                self.assertIsNone(panel._interpretation_task)
                self.assertTrue(panel.interpretation.isVisible())
                self.assertEqual(panel._layers, {})
                lines = panel.interpretation.text().splitlines()
                self.assertEqual(len(lines), 4)
                self.assertRegex(lines[0], r'^Pendiente media de .+ % y .+ % de celdas con ≥ 20 %\. TRI medio de .+ m\.$')
                self.assertRegex(lines[1], r'^Formas? dominantes? .+\.$')
                self.assertEqual(lines[2], 'La dirección de flujo D8 más frecuente es este (50,0 % de celdas con salida).')
                self.assertRegex(lines[3], r'^El .+ % de celdas tiene TPI negativo\.$')
                for check in panel.checkboxes.values():
                    self.assertFalse(check.isChecked())
                    QTest.mouseClick(check, Qt.LeftButton, pos=QPoint(7, check.height() // 2))
                    self.assertTrue(check.isChecked(), check.accessibleName())
                self._wait_for_terrain(panel, len(expected))
                self.assertTrue(panel.export_button.isEnabled())

                rasters = {}
                first_paths = []
                first_ids = dict(panel._layers)
                for key, layer_id in first_ids.items():
                    layer = project.mapLayer(layer_id)
                    node = project.layerTreeRoot().findLayer(layer_id)
                    self.assertTrue(layer.isValid(), key)
                    self.assertEqual(layer.crs().authid(), 'EPSG:25830')
                    self.assertTrue(node.isVisible(), key)
                    self.assertEqual(node.parent().name(), 'HidroCAUMAX · Rásteres Morfología y Drenaje')
                    self.assertFalse(node.parent().isExpanded())
                    first_paths.append(Path(layer.source()))
                    dataset = gdal.Open(layer.source())
                    self.assertEqual((dataset.RasterXSize, dataset.RasterYSize), (3, 3))
                    self.assertEqual(dataset.GetGeoTransform()[1:6], (25, 0, dialog.query.y + 12.5, 0, -25))
                    band = dataset.GetRasterBand(1)
                    values = band.ReadAsArray()
                    nodata = band.GetNoDataValue()
                    self.assertTrue(np.all(values[~active] == nodata), key)
                    if key == 'slope':
                        self.assertEqual(band.GetUnitType(), '%')
                        self.assertEqual(values[0, 2], nodata)
                    else:
                        self.assertTrue(np.all(values[active] != nodata), key)
                    rasters[key] = values
                    band = dataset = None
                self.assertAlmostEqual(rasters['slope'][2, 0], 64.)
                np.testing.assert_array_equal(rasters['accumulation'][active], [5, 4, 1, 2, 3])
                np.testing.assert_array_equal(rasters['direction'][active], [0, 64, 1, 1, 64])
                self.assertTrue(np.all(np.isin(rasters['geomorphons'][active], np.arange(1, 11))))

                slope_check = panel.checkboxes['slope']
                panel.transparency_slider.setValue(100)
                self.assertTrue(all(project.mapLayer(layer_id).renderer().opacity() == 0.
                                    for layer_id in first_ids.values()))
                slope_check.click()
                self.assertFalse(project.layerTreeRoot().findLayer(first_ids['slope']).isVisible())
                panel.transparency_slider.setValue(40)
                self.assertEqual(project.mapLayer(first_ids['slope']).renderer().opacity(), 0.)
                self.assertEqual(project.mapLayer(first_ids['tri']).renderer().opacity(), .6)
                slope_check.click()
                self.assertTrue(project.layerTreeRoot().findLayer(first_ids['slope']).isVisible())
                self.assertEqual(project.mapLayer(first_ids['slope']).renderer().opacity(), .6)
                self.assertEqual(panel._layers, first_ids)
                for key, check in panel.checkboxes.items():
                    if key != 'slope':
                        check.setChecked(False)

                exports = self.fixture.folder / f'export-{dialog.query.source_kind}'
                exports.mkdir()
                original = Path(project.mapLayer(first_ids['slope']).source()).read_bytes()
                with patch('caumax_consulta.terrain_raster_panel.QFileDialog.getExistingDirectory',
                           return_value=str(exports)) as chooser:
                    for sequence, filename in enumerate(('Pendientes_porcentaje_25x25m.tif',
                                                         'Pendientes_porcentaje_25x25m_2.tif'), 1):
                        panel.export_button.click()
                        for _ in range(160):
                            if panel._export_task is None:
                                break
                            QTest.qWait(15)
                        self.assertIsNone(panel._export_task)
                        self.assertEqual(sorted(len(path.read_bytes()) for path in exports.iterdir()),
                                         [len(original)] * sequence, panel.status.text())
                        self.assertEqual((exports / filename).read_bytes(), original)
                self.assertEqual(chooser.call_count, 2)

                panel.slope_units.setCurrentIndex(1)
                self.assertFalse(panel.export_button.isEnabled())
                self._wait_for_terrain(panel, len(expected))
                self.assertIsNone(project.mapLayer(first_ids['slope']))
                degrees_layer = project.mapLayer(panel._layers['slope'])
                self.assertIn('(º)', degrees_layer.name())
                dataset = gdal.Open(degrees_layer.source())
                self.assertEqual(dataset.GetRasterBand(1).GetUnitType(), 'degree')
                self.assertAlmostEqual(dataset.ReadAsArray()[2, 0], np.degrees(np.arctan(.64)), places=5)
                dataset = None
                with patch('caumax_consulta.terrain_raster_panel.QFileDialog.getExistingDirectory',
                           return_value=str(exports)):
                    panel.export_button.click()
                    for _ in range(160):
                        if panel._export_task is None:
                            break
                        QTest.qWait(15)
                self.assertEqual((exports / 'Pendientes_grados_25x25m.tif').read_bytes(),
                                 Path(degrees_layer.source()).read_bytes())

                self._set_terrain_course(dialog, 5)
                self._wait_for_terrain(panel, 1)
                self.assertTrue(slope_check.isChecked())
                self.assertFalse(set(first_ids.values()).intersection(project.mapLayers()))
                updated_id = panel._layers['slope']
                layer = project.mapLayer(updated_id)
                self.assertIn('5×5 m', layer.name())
                dataset = gdal.Open(layer.source())
                self.assertAlmostEqual(dataset.ReadAsArray()[2, 0], np.degrees(np.arctan(3.2)), places=5)
                first_paths.append(Path(layer.source()))
                dataset = None

                dialog._clear_local_delineation()
                self.assertFalse(panel.isEnabled())
                self.assertFalse(panel.export_button.isEnabled())
                self.assertTrue(all(not check.isChecked() for check in panel.checkboxes.values()))
                self.assertIsNone(project.mapLayer(updated_id))
                self.assertTrue(all(path.is_file() for path in first_paths))
                dialog.hide()

    def test_latest_morphometry_replaces_the_group_from_the_other_analysis(self):
        project = self.fixture.project
        root = project.layerTreeRoot()
        task_application = SimpleNamespace(taskManager=lambda: self.terrain_task_manager)
        with patch.multiple('caumax_consulta.terrain_raster_panel', QgsApplication=task_application,
                            results_directory=lambda *args, **kwargs: self.fixture.folder):
            old_dialog, new_dialog = self.dialogs
            old, new = old_dialog.terrain_raster_panel, new_dialog.terrain_raster_panel
            self._set_terrain_course(old_dialog, 25)
            old.checkboxes['slope'].setChecked(True)
            self._wait_for_terrain(old, 1)
            old_id = old._layers['slope']
            old_file = Path(project.mapLayer(old_id).source())
            contents = old_file.read_bytes()
            old._group.setExpanded(True)

            self._set_terrain_course(new_dialog, 5)
            new.checkboxes['tri'].setChecked(True)
            self._wait_for_terrain(new, 1)
            groups = [group for group in root.findGroups()
                      if group.name() == 'HidroCAUMAX · Rásteres Morfología y Drenaje']
            self.assertEqual(groups, [new._group])
            self.assertFalse(new._group.isExpanded())
            self.assertIsNone(project.mapLayer(old_id))
            self.assertFalse(old.checkboxes['slope'].isChecked())
            self.assertFalse(old.export_button.isEnabled())
            self.assertEqual(old_file.read_bytes(), contents)

    def test_each_tab_retains_its_scroll_position_with_header_and_footer_pinned(self):
        for dialog in self.dialogs:
            with self.subTest(source=dialog.query.source_kind):
                self._show(dialog)
                initial_size = dialog.size()
                count = dialog.analysis_tabs.count()
                scroll = dialog.body_scroll
                header = dialog.analysis_header
                footer = dialog.report_button.parentWidget()
                for button in (dialog.save_project_button, dialog.open_project_button,
                               dialog.report_button, dialog.close_button):
                    native = QPushButton(button.text(), footer)
                    native.setFont(footer.font())
                    native.setIcon(button.icon())
                    native.setIconSize(button.iconSize())
                    native.ensurePolished()
                    previous_height = round(native.sizeHint().height() * .90)
                    self.assertLessEqual(abs(button.height() - round(previous_height * .80)), 4, button.text())
                    native.deleteLater()
                footer_bottom = footer.mapTo(dialog, QPoint(0, footer.height() - 1))
                positions = {}
                for index in range(count):
                    self._select_tab(dialog, index)
                    self.assertEqual(dialog.size(), initial_size, f'Pestaña {index + 1}')
                    bar = scroll.verticalScrollBar()
                    self.assertTrue(header.isVisible())
                    self.assertTrue(footer.isVisible())
                    header_position = header.mapTo(dialog, QPoint())
                    if bar.maximum() > 0:
                        bar.setSliderDown(True)
                        bar.setValue(max(1, round(bar.maximum() * (index + 1) / (count + 1))))
                        bar.setSliderDown(False)
                    self.fixture.app.processEvents()
                    positions[index] = bar.value()
                    self.assertEqual(header.mapTo(dialog, QPoint()), header_position)
                    self.assertEqual(footer.mapTo(dialog, QPoint(0, footer.height() - 1)), footer_bottom)
                for index in reversed(range(count)):
                    self._select_tab(dialog, index)
                    self.assertEqual(dialog.size(), initial_size, f'Pestaña {index + 1}')
                    self.assertEqual(scroll.verticalScrollBar().value(), positions[index], f'Pestaña {index + 1}')
                    self.assertTrue(header.isVisible())
                    self.assertTrue(footer.isVisible())
                    self.assertEqual(footer.mapTo(dialog, QPoint(0, footer.height() - 1)), footer_bottom)
                dialog.hide()

    def test_ic52_discharge_uses_native_frequency_and_preserves_a_custom_anchor(self):
        dialog = self.dialogs[1]
        self._show(dialog)
        self._select_tab(dialog, dialog.analysis_tab_ids.index(2))
        basin_frequency = dialog.rational_frequency_widget
        pending = replace(dialog.query, flow=None, period=10, rational_context=None)
        basin_frequency.set_query(pending)
        self.assertTrue(basin_frequency.pending.isVisible())
        self.assertIsNone(basin_frequency.frequency)

        flow_result = {'flow': 35.25, 'period': 12.5,
                       'frequency': {'flows': [9, 17, 29, 42, None, None], 'maximum_period': 25}}
        query = replace(pending, flow=35.25, period=12.5, rational_context={'flow_result': flow_result})
        dialog.query = query
        dialog._display_analysis()
        frequency = basin_frequency.frequency
        self.assertIsNotNone(frequency)
        self.assertFalse(basin_frequency.pending.isVisible())
        self.assertEqual(frequency.table.rowCount(), 7)
        self.assertEqual(frequency.table.item(3, 0).text(), '12,5')
        self.assertEqual(frequency.table.item(3, 1).text(), '35,25')
        self.assertIn('T ≤ 25 años', frequency.table.item(6, 1).toolTip())
        self.assertIn('12,5 años', frequency.inverse_result.text())
        self.assertFalse(dialog.quantiles_widget.isVisible())
        self.assertEqual([box.text() for box in (frequency.labels_check, frequency.grid_check, frequency.log_check)],
                         ['Etiqueta', 'Cuadrícula', 'Escala logarítmica T'])
        for width in (700, 380):
            dialog.resize(width, 960)
            QTest.qWait(120)
            self.assertEqual(dialog.body_scroll.horizontalScrollBar().maximum(), 0)
            self.assertLessEqual(basin_frequency.heading.y(), 4)
            self.assertLessEqual(frequency.y() - basin_frequency.heading.geometry().bottom(), 5)
            self.assertLess(frequency.table.mapTo(frequency, QPoint()).x(),
                            frequency.plot.mapTo(frequency, QPoint()).x())
            self.assertLessEqual(frequency.plot.mapTo(frequency, frequency.plot.rect().bottomRight()).x(),
                                 frequency.rect().right())
            self.assertLessEqual(frequency.width(), basin_frequency.width())
            self.assertEqual(frequency.table.columnCount(), 3)
            header = frequency.table.horizontalHeader()
            self.assertFalse(header.font().bold())
            self.assertFalse(header.highlightSections())
            self.assertEqual(header.defaultAlignment(), Qt.AlignCenter)
            self.assertEqual([frequency.table.horizontalHeaderItem(i).text() for i in range(3)],
                             ['T\naños', 'Qp-CEDEX\n(m³/s)', 'Qp-Externo\n(m³/s)'])
            self.assertEqual(frequency.plot.height(), 203)
            self.assertTrue(frequency.grid_check.isHidden())
            self.assertTrue(frequency.log_check.isHidden())
            self.assertGreater(frequency.labels_check.mapTo(frequency, QPoint()).y(),
                               frequency.table.mapTo(frequency, frequency.table.rect().bottomLeft()).y())
            result = frequency.forward_result
            checkbox = frequency.extrapolation_check
            self.assertLess(result.mapTo(frequency, result.rect().topRight()).x(),
                            checkbox.mapTo(frequency, QPoint()).x())
            self.assertLessEqual(abs(result.mapTo(frequency, result.rect().center()).y()
                                     - checkbox.mapTo(frequency, checkbox.rect().center()).y()), 2)
            self.assertLessEqual(checkbox.mapTo(frequency, checkbox.rect().topRight()).x(),
                                 frequency.rect().right())
        frequency.table.selectRow(2)
        self.assertEqual(frequency.plot.selected_period, 10)
        QTest.mouseClick(frequency.plot, Qt.LeftButton,
                         pos=frequency.plot.coordinate(25, 42).toPoint())
        self.assertEqual(frequency.table.currentRow(), 4)
        frequency.period_spin.setValue(20)
        frequency.estimate_forward()
        self.assertIn('Caudal punta (m³/s):',
                      frequency.forward_result.toolTip() or frequency.forward_result.text())
        self.assertIn(20, frequency.rows)
        self._select_tab(dialog, 0)
        self._select_tab(dialog, dialog.analysis_tab_ids.index(2))
        basin_frequency.set_query(query)
        self.assertIs(basin_frequency.frequency, frequency)
        self.assertEqual(frequency.period_spin.value(), 20)
        self.assertIsNone(dialog.quantiles_widget.snapshot())

    def test_ic52_selects_current_calculation_and_keeps_MCO_available(self):
        dialog = self.dialogs[1]
        self._show(dialog)
        self._select_tab(dialog, dialog.analysis_tab_ids.index(2))
        for period, active in ((3.5, False), (5, False), (3.5, True), (5, True)):
            with self.subTest(period=period, active_MCO=active):
                accepted_period, accepted_flow = (period, 21.07) if active else (100, 106.46)
                result = {'flow': accepted_flow, 'period': accepted_period, 'frequency': {
                    'flows': [13.89, 26.21, 37.83, 61.36, 106.46, 179], 'maximum_period': 500,
                    'ordinary_flood': {'period': period, 'flow': 21.07},
                    'accepted_ordinary': active}}
                query = replace(dialog.query, flow=accepted_flow, period=accepted_period,
                                rational_context={'flow_result': result})
                dialog.rational_frequency_widget.set_query(query)
                frequency = dialog.rational_frequency_widget.frequency
                self.fixture.app.processEvents()
                row = frequency.table.currentRow()
                self.assertEqual(frequency.table.rowCount(), 7)
                self.assertEqual('(MCO)' in frequency.table.item(row, 0).text(), active)
                self.assertEqual(frequency.table.item(row, 1).text(), '21,07' if active else '106,46')
                self.assertEqual(frequency.period_spin.value(), accepted_period)
                self.assertEqual(frequency.plot.selected_period, accepted_period)
                self.assertEqual(frequency.plot.selected_ordinary, active)
                self.assertEqual(frequency.rows[5].flow, 26.21)
                ordinary_row = next(index for index in range(frequency.table.rowCount())
                                    if frequency.table.item(index, 0).data(Qt.UserRole + 1))
                frequency.table.selectRow(0)
                QTest.mouseClick(frequency.plot, Qt.LeftButton,
                                 pos=frequency.plot.coordinate(period, 21.07).toPoint())
                self.assertEqual(frequency.table.currentRow(), ordinary_row)



