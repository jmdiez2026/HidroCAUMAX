"""Regression tests for the IGME 1:200k permeability analysis."""
import json
import unittest
from unittest.mock import patch
from osgeo import ogr, osr
from caumax_consulta import igme_hydrogeology as analysis
from caumax_consulta import igme_hydrogeology_source as source

CRS = osr.SpatialReference()
CRS.ImportFromEPSG(25830)


def rectangle(x1, y1, x2, y2):
    return ogr.CreateGeometryFromWkt(
        f'POLYGON (({x1} {y1},{x2} {y1},{x2} {y2},{x1} {y2},{x1} {y1}))')


def official(identifier, code, permeability, label, clperm, geom):
    return dict(type='Feature', geometry=json.loads(geom.ExportToJson()), properties=dict(
        OBJECTID=identifier, CODIGO=code, PERME=permeability, DCO=label, CLPERM=clperm))


class PermeabilityTests(unittest.TestCase):
    def run_analysis(self, features, buffer=500):
        resp = dict(type='FeatureCollection', crs=source._CRS, features=features)
        with patch.object(source, '_query', side_effect=[
                dict(objectIds=[item['properties']['OBJECTID'] for item in features]), resp]) as query:
            result = analysis.analyze_hydrogeology(
                rectangle(400000, 4500000, 401000, 4501000).ExportToWkb(),
                CRS.ExportToWkt(), buffer_m=buffer)
        self.assertIn('PERME,CODIGO,DCO,CLPERM', query.call_args[0][0]['outFields'])
        return result

    def test_exact_area_codes_colors_and_external_buffer(self):
        result = self.run_analysis([
            official(1, 'Q-A', 'ALTA', 'DETRÍTICAS (CUATERNARIO)-ALTA', 996,
                     rectangle(399500, 4499500, 400600, 4501500)),
            official(2, 'I-MB', 'MUY BAJA', 'ÍGNEAS-MUY BAJA', 559,
                     rectangle(400600, 4499500, 401500, 4501500))])
        self.assertEqual(result.source_id, source.IGME_SOURCE_ID)
        self.assertEqual([(r.code, r.percent, r.area_km2) for r in result.rows],
                         [('Q-A', 60, .6), ('I-MB', 40, .4)])
        self.assertEqual({f.code:f.color for f in result.features},
                         {'Q-A':'#999999', 'I-MB':'#ffcccc'})
        self.assertTrue(result.buffered_features)
        self.assertIn('1:200.000', result.summary)
        self.assertIn('Durante una sequía', result.summary)
        self.assertIn('Con lluvia torrencial', result.summary)
        self.assertIn('no conductividad hidráulica', result.summary)

    def test_water_and_unclassified_are_not_low_permeability(self):
        result = self.run_analysis([
            official(1, ' ', ' ', 'Masa de agua superficial', 229,
                     rectangle(400000, 4500000, 400300, 4501000)),
            official(2, None, None, None, None,
                     rectangle(400300, 4500000, 400600, 4501000)),
            official(3, 'C-M', 'MEDIA', 'CARBONATADAS-MEDIA', 75,
                     rectangle(400600, 4500000, 401000, 4501000))])
        self.assertEqual({r.code:r.percent for r in result.rows},
                         {'C-M':40, source.WATER_CODE:30, '':30})
        self.assertEqual(result.uncovered_km2, .3)
        self.assertIn('no tienen clase de permeabilidad', result.summary)

    def test_overlap_not_double_counted(self):
        result = self.run_analysis([
            official(1, 'D-A', 'ALTA', 'DETRÍTICAS-ALTA', 284,
                     rectangle(400000, 4500000, 400700, 4501000)),
            official(2, 'D-B', 'BAJA', 'DETRÍTICAS-BAJA', 258,
                     rectangle(400500, 4500000, 401000, 4501000))])
        self.assertAlmostEqual(result.overlapping_km2, .2)
        self.assertAlmostEqual(sum(r.percent for r in result.rows), 100)
        self.assertEqual({r.code:r.percent for r in result.rows}, {'D-A':50, 'D-B':30, '':20})

    def test_incomplete_response_errors(self):
        doc = dict(type='FeatureCollection', crs=source._CRS, features=[])
        with patch.object(source, '_query', return_value=doc):
            with self.assertRaisesRegex(RuntimeError, 'incompleta'):
                source._read_features([1], None)

    def test_legacy_project_requeries_without_restoring_old_table(self):
        from dataclasses import asdict
        from types import SimpleNamespace
        from unittest.mock import Mock
        from caumax_consulta import project_panels
        result = analysis.HydrogeologyResult((), '', (), (), CRS.ExportToWkt(), 1, 0, 0)
        record = asdict(result)
        record.pop('source_id')
        controller = Mock()
        controller.result = controller._task = None
        controller.project.mapLayers.return_value = {}
        record = dict(result=record, layers={'basin':'old'}, buffer=True)
        project_panels._restore_vector(controller, SimpleNamespace(), record, False)
        controller.show_result.assert_not_called()
        controller._timer.start.assert_called_once_with(0)
        controller.widget.set_buffer.assert_called_once_with(True)
        self.assertTrue(controller._show_on_map)

    def test_legacy_record_defaults_to_old_source(self):
        result = analysis.HydrogeologyResult((), '', (), (), CRS.ExportToWkt(), 1, 0, 0)
        self.assertNotEqual(result.source_id, source.IGME_SOURCE_ID)


if __name__ == '__main__':
    unittest.main()
