"""Reopen saved IC-5.2, SNCZI and manual tables without the original services."""
from dataclasses import replace
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch

import numpy as np
from osgeo import gdal
from qgis.PyQt.QtCore import Qt
from qgis.core import QgsPointXY

import test_agroclimate_dialog as agro_fixture
import test_clc2000_dialog as vector_fixture
from test_igme_permeability import official, rectangle
import test_rational_basin_dialog as basin_fixture
import test_rational_manual_session as manual_fixture
import test_soil_basin_dialog as soil_fixture

from caumax_consulta import igme_hydrogeology, igme_hydrogeology_source as igme_source
from caumax_consulta.basin_hydrology import basin_fingerprint
from caumax_consulta.clc2000 import CLCFeature, clipped_edition
from caumax_consulta.po_clip import crop_buffer_metres
from caumax_consulta.project_files import read_archive, write_archive
from caumax_consulta.project_map import capture_map, restore_map
from caumax_consulta.project_panels import (capture_panels, remember_panels, restore_cached_panels,
                                           restore_panels, validate_panels)
from caumax_consulta.rational_manual_session import manual_document
from caumax_consulta.soil_basin import SoilClassArea, SoilClipSummary


def document(dialog):
    data = json.loads(json.dumps(capture_panels(dialog), allow_nan=False))
    validate_panels(data)
    return data


class ProjectPanelTests(TestCase):
    def fixture(self, cls):
        cls.setUpClass()
        item = cls()
        self.addCleanup(item.doCleanups)
        item.setUp()
        self.addCleanup(item.tearDown)
        return item

    def populate(self, fx, dialog):
        fx.ui._show(dialog)
        basin = replace(dialog.analysis.basin, area_m2=30000,
                        geometry_wkb=fx.wkb((500000, 4699800, 500150, 4700000)))
        dialog.analysis = replace(dialog.analysis, basin=basin)
        clc = fx.calculate(dialog, dialog.analysis)
        # Legacy 1:1M tables are intentionally invalidated on restore.
        igme = dialog._igme_hydrogeology_controller
        features = [
            official(1, 'Q-A', 'ALTA', 'DETRÍTICAS (CUATERNARIO)-ALTA', 996,
                     rectangle(500000, 4699800, 500050, 4699900)),
            official(2, 'Q-A', 'ALTA', 'DETRÍTICAS (CUATERNARIO)-ALTA', 996,
                     rectangle(500100, 4699800, 500150, 4699900)),
            official(3, 'C-M', 'MEDIA', 'CARBONATADAS-MEDIA', 75,
                     rectangle(500000, 4699900, 500150, 4700000)),
        ]
        response = dict(type='FeatureCollection', crs=igme_source._CRS, features=features)
        with patch.object(igme_source, '_query', side_effect=[dict(objectIds=[1, 2, 3]), response]):
            igme.show_result(igme_hydrogeology.analyze_hydrogeology(
                dialog.analysis.geometry_wkb, dialog.analysis.crs_wkt))
        self.assertEqual(igme.result.source_id, igme_source.IGME_SOURCE_ID)
        self.assertCountEqual([f.code for f in igme.result.features], ['Q-A', 'C-M'])
        self.assertAlmostEqual(igme.result.uncovered_km2, .005)
        soil = dialog._soil_basin_controller
        summary = SoilClipSummary((SoilClassArea(3, 30000., 100.),), 100., 30000., 30000.)
        soil.show_summary(dialog.analysis, (basin_fingerprint(dialog.analysis), None), summary)
        return clc, igme, soil

    def test_invisible_tables_keep_polygons_and_cancel_pending_services(self):
        fx = self.fixture(vector_fixture.CLCDialogTests)
        for dialog in fx.ui.dialogs:
            with self.subTest(kind=dialog.query.source_kind):
                clc, igme, soil = self.populate(fx, dialog)
                original = (clc.result, igme.result, soil.summary)
                self.assertFalse(clc._layers)
                data = document(dialog)
                widget = dialog.basin_hydrology_widget
                widget.set_analysis(None)
                widget.set_analysis(dialog.analysis)
                self.assertIsNone(clc.result)
                self.assertTrue(restore_panels(dialog, data))
                self.assertEqual((clc.result, igme.result, soil.summary), original)
                self.assertEqual(clc.widget.table.rowCount(), 2)
                self.assertFalse(clc._timer.isActive() or igme._timer.isActive() or soil._summary_timer.isActive())

    def test_uncommitted_clc_edits_and_resolution_separation(self):
        fx = self.fixture(vector_fixture.CLCDialogTests)
        dialog = fx.ui.dialogs[1]
        clc, *_ = self.populate(fx, dialog)
        with patch('caumax_consulta.clc2000_controller.results_directory', return_value=fx.folder):
            clc.widget.clip_button.click()
            clc.widget.edit_button.click()
            layer = clc._basin_layer()
            code = vector_fixture._CODE
            parcel = next(f for f in layer.getFeatures() if f[code] == '211')
            self.assertTrue(layer.changeAttributeValue(parcel.id(), layer.fields().indexFromName(code), '311'))
            remember_panels(dialog)
            self.assertTrue(layer.isEditable() and layer.isModified())
            layer.rollBack()
        analysis = dialog.analysis
        dialog.analysis = replace(analysis, basin=replace(analysis.basin, cell_width=analysis.cell_width * 2))
        self.assertFalse(restore_cached_panels(dialog))
        dialog.analysis = analysis
        self.assertTrue(restore_cached_panels(dialog))
        self.assertEqual([row.code for row in clc.result.rows], ['311'])
        self.assertFalse(restore_cached_panels(dialog))

    def test_climate_maps_categorical_legend_and_edits(self):
        fx = self.fixture(agro_fixture.AgroclimateDialogTests)
        fx.prepare()
        c = fx.controller
        c._edited_keys.add('temperature_mean')
        w = c.widget
        w.table.item(w._indices['temperature_mean'], 0).setCheckState(Qt.Checked)
        w.focus_key('papadakis')
        data = document(fx.dialog)
        results = dict(c._results)
        c.set_analysis(None)
        c.set_analysis(fx.dialog.analysis)
        self.assertTrue(restore_panels(fx.dialog, data))
        self.assertFalse(c._timer.isActive())
        self.assertEqual(c._results, results)
        self.assertEqual(c._edited_keys, {'temperature_mean'})
        self.assertIn('temperature_mean', w.checked_keys())
        self.assertEqual(w.current_key(), 'papadakis')

    def test_agroclimate_reopens_without_original_geotiffs_or_service(self):
        root = Path(self.enterContext(TemporaryDirectory(ignore_cleanup_errors=True)))
        fx = self.fixture(agro_fixture.AgroclimateDialogTests)
        fx.prepare()
        c = fx.controller
        previous = dict(c._results)
        payload = dict(settings={}, session={}, map={}, panels=capture_panels(fx.dialog), tab=5)
        saved = write_archive(root / 'clima.hc', payload)
        c.set_analysis(None)
        for crop in previous.values():
            crop.path.unlink()
            if crop.buffer_path:
                crop.buffer_path.unlink()
        opened = root / 'reubicado'
        data = read_archive(saved, opened)
        validate_panels(data['panels'])
        c.set_analysis(fx.dialog.analysis)
        with patch.object(c, '_start') as remote:
            restore_panels(fx.dialog, data['panels'])
            c.enter()
            c.show_clips(('temperature_mean',))
            remote.assert_not_called()
        self.assertFalse(c._timer.isActive())
        self.assertTrue(c.project.mapLayer(c._layer_ids['temperature_mean']).isValid())
        for key, crop in c._results.items():
            self.assertTrue(crop.path.is_relative_to(opened))
            self.assertEqual(crop.statistics, previous[key].statistics)

    def test_editable_vector_stays_linked_after_project_relocation(self):
        root = Path(self.enterContext(TemporaryDirectory(ignore_cleanup_errors=True)))
        fx = self.fixture(vector_fixture.CLCDialogTests)
        dialog = fx.ui.dialogs[1]
        clc, igme, _ = self.populate(fx, dialog)
        project = clc.project
        with patch('caumax_consulta.clc2000_controller.results_directory', return_value=fx.folder):
            clc.widget.clip_button.click()
            clc.widget.edit_button.click()
            layer = clc._basin_layer()
            code = vector_fixture._CODE
            parcel = next(f for f in layer.getFeatures() if f[code] == '211')
            self.assertTrue(layer.changeAttributeValue(parcel.id(), layer.fields().indexFromName(code), '311'))
            layer_id = layer.id()
            igme.show_clip()
            payload = dict(settings={}, session={}, map=capture_map(project, root, dialog),
                           panels=capture_panels(dialog), tab=3)
            saved = write_archive(root / 'parcelas.hc', payload)
            self.assertTrue(layer.isModified())
            layer.rollBack()
        dialog.basin_hydrology_widget.set_analysis(None)
        dialog.basin_hydrology_widget.set_analysis(dialog.analysis)
        opened = root / 'reubicado'
        data = read_archive(saved, opened)
        validate_panels(data['panels'])
        restore_map(project, data['map'], dialog.iface, folder=opened)
        self.assertTrue(restore_panels(dialog, data['panels']))
        layer = clc._basin_layer()
        self.assertNotEqual(layer.id(), layer_id)
        self.assertTrue(igme._basin_layer().readOnly())
        self.assertEqual({f[code] for f in layer.getFeatures()}, {'311'})
        self.assertEqual(layer.editorWidgetSetup(layer.fields().indexFromName(code)).type(), 'ValueMap')
        self.assertTrue(layer.startEditing())
        parcel = next(layer.getFeatures())
        self.assertTrue(layer.changeAttributeValue(parcel.id(), layer.fields().indexFromName(code), '211'))
        self.assertTrue(layer.commitChanges())
        self.assertEqual([row.code for row in clc.result.rows], ['211', '311'])

    def test_invalid_records_are_rejected_before_restore(self):
        with self.assertRaises(ValueError):
            validate_panels({'variants': {'grid': {'igme': {'result': {}}}}})
        with self.assertRaises(ValueError):
            validate_panels({'manual': {'tab': 99}})

    def test_hysogs_clip_uses_saved_source_after_relocation(self):
        root = Path(self.enterContext(TemporaryDirectory(ignore_cleanup_errors=True)))
        fx = self.fixture(soil_fixture.SoilBasinDialogTests)
        dialog = fx.case.dialog
        soil = dialog._soil_basin_controller
        with patch('caumax_consulta.soil_basin_controller.soil_reference_path', return_value=fx.source):
            soil._start_summary()
            task = fx.case.manager.tasks[-1]
            self.assertTrue(task.run(), task.error)
            task.finished(True)
        results = soil.summary
        payload = dict(settings={}, session={}, map={}, panels=capture_panels(dialog), tab=3)
        saved = write_archive(root / 'suelos.hc', payload)
        soil.set_analysis(None)
        fx.source.unlink()
        folder = root / 'reubicado'
        data = read_archive(saved, folder)
        validate_panels(data['panels'])
        with patch('caumax_consulta.soil_basin_controller.soil_reference_path', return_value=None):
            restore_panels(dialog, data['panels'])
            self.assertTrue(soil.project_source.is_relative_to(folder))
            self.assertEqual(soil.summary, results)
            soil.start()
            clip = fx.case.manager.tasks[-1]
            self.assertTrue(clip.run(), clip.error)
            clip.finished(True)
            self.assertEqual(soil.summary, results)
            self.assertTrue(soil.project.mapLayer(soil._clip_id).isValid())

    def test_extended_clc_buffer_survives_without_second_service_request(self):
        fx = self.fixture(basin_fixture.RationalBasinDialogTests)
        fx.iface.messageBar = Mock()
        dialog = fx.dialog
        widget = dialog.basin_hydrology_widget
        internal = dialog._internal_po_controller
        soil = fx.fixture.folder / 'hysogs.tif'
        basin_fixture._write(soil, np.full((9, 9), 3, np.float32),
                             fx.fixture.transform, fx.fixture.reference)
        dialog._soil_basin_controller.project_source = soil
        for module in ('internal_po_controller', 'basin_dialog'):
            self.enterContext(patch(f'caumax_consulta.{module}.results_directory',
                                    return_value=fx.fixture.folder))
        warnings = self.enterContext(patch('caumax_consulta.basin_dialog.QMessageBox.warning'))

        def complete(task):
            self.assertIsNotNone(task, widget.po_internal_status_label.text())
            self.assertTrue(task.run(), task.error)
            task.finished(True)
            warnings.assert_not_called()

        def calculate():
            self.assertTrue(internal.timer.isActive())
            internal.timer.stop()
            internal._calculate()
            complete(internal._task)

        widget.set_po_soil_choice(dict(checked=['hysogs'], active='hysogs'))
        widget.set_po_source('internal')
        clc = dialog._clc2000_controller
        clc._timer.stop()
        a = dialog.analysis
        feature = CLCFeature('112', 'Uso simulado', bytes(a.geometry_wkb))
        clc.result = clipped_edition((feature,), a.geometry_wkb, a.crs_wkt)
        clc.crop_changed.emit()
        calculate()
        self.assertEqual(dialog.rational_p0_input()[1:], ('internal', 8.))
        self.assertIn('8,00 mm', widget.po_internal_interpretation.text())
        self.assertEqual(widget.snapshot()['po_internal_info']['rows'][0]['code'], '11200')
        self.assertEqual(widget.po_internal_table.rowCount(), 3)
        widget.po_internal_clip_button.click()
        complete(dialog._po_internal_clip_task)
        self.assertTrue(widget.po_internal_edit_button.isEnabled())
        self.assertTrue(widget.po_internal_buffer_check.isChecked())
        field = widget.po_internal_buffer_metres
        self.assertTrue(field.isEnabled())
        self.assertEqual(crop_buffer_metres(gdal.Open(str(dialog._po_internal_clip_path))), 500)
        field.setValue(1100)
        field.editingFinished.emit()
        source = clc.result
        context = replace(source, buffered_features=source.features)
        with patch('caumax_consulta.clc2000.clip_basin', return_value=context) as remote:
            calculate()
            remote.assert_called_once()
            self.assertEqual(remote.call_args.kwargs['buffer_m'], 1100)
        data = document(dialog)
        internal.expanded_clc = None
        self.assertTrue(restore_panels(dialog, data))
        self.assertEqual(internal.expanded_clc, (1100, context.buffered_features))
        with patch('caumax_consulta.clc2000.clip_basin') as remote:
            field.setValue(800)
            field.editingFinished.emit()
            calculate()
            remote.assert_not_called()
        self.assertEqual(widget.snapshot()['po_internal_info']['buffer_metres'], 800)
        self.assertEqual(crop_buffer_metres(gdal.Open(str(dialog._po_internal_clip_path))), 800)
        self.assertEqual(dialog.rational_p0_input()[2], 8.)

    def test_manual_series_retains_edited_and_reference_values(self):
        fx = self.fixture(manual_fixture.ManualSessionTests)
        p = fx.panel
        with patch('caumax_consulta.rational_manual_dialog.query_zone', return_value=({}, {}, {})):
            p.select_point(QgsPointXY(335432.852191915, 4661651.7553238))
        p.series.base = replace(p.series.base, rainfall={2: 36.83, 5: 43.20},
                                correctors={5: {'beta': .95, 'ft': .92}})
        p.series.edits['pd', 5] = 45.3
        p.series._requested = True
        p._ensure_analysis()
        p._storm._enter_page(p._storm.RAIN)
        hydro = p._storm.hydrology
        po = {'p0': {'mean_mm': 23.8, 'valid_fraction': 1.}}
        hydro._show_po(po, '')
        form = manual_document(p)
        data = document(p)
        with patch('caumax_consulta.rational_manual_series.source_paths') as service:
            p.restore_application(form)
            self.assertTrue(restore_panels(p, data))
            p.series.ensure_series()
            service.assert_not_called()
        self.assertEqual(p.series.base.rainfall[2], 36.83)
        self.assertEqual(p.series.base.correctors[5]['ft'], .92)
        self.assertEqual(p.series.edits['pd', 5], 45.3)
        self.assertEqual(p._storm.hydrology._po_records, po)
