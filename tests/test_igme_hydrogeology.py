import json
import unittest
from unittest.mock import patch

from osgeo import ogr, osr

from caumax_consulta import igme_hydrogeology as hydro


def rectangle(x0, y0, x1, y1):
    return ogr.CreateGeometryFromWkt(
        f'POLYGON (({x0} {y0}, {x1} {y0}, {x1} {y1}, {x0} {y1}, {x0} {y0}))')


def formation(code, name, geometry, description='Descripción oficial'):
    return {'type': 'Feature', 'geometry': json.loads(geometry.ExportToJson()),
            'properties': {'code': code, 'family': code.partition(',')[0], 'name': name,
                           'description': description}}


class HydrogeologyTests(unittest.TestCase):
    def setUp(self):
        self.basin = rectangle(500000, 4699000, 501000, 4700000)
        self.reference = osr.SpatialReference()
        self.reference.ImportFromEPSG(25830)
        self.reference.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)

    def result(self, features, **kwargs):
        document = {'type': 'FeatureCollection', 'features': list(features)}
        with patch.object(hydro, 'fetch_hydrogeology', return_value=document) as fetch:
            result = hydro.analyze_hydrogeology(self.basin.ExportToWkb(), self.reference.ExportToWkt(), **kwargs)
        return result, fetch.call_args.args[0]

    def test_exact_area_grouping_buffer_and_qualitative_summary(self):
        low_name = 'Margas y arcillas'
        karst_name = 'Calizas y dolomías'
        shapes = [formation('D-1,12', low_name, rectangle(499800, 4699000, 500700, 4700000), 'Permeabilidad baja'),
                  formation('D-1,12', low_name, rectangle(500500, 4699000, 500700, 4700000), 'Permeabilidad baja'),
                  formation('B-1,21', karst_name, rectangle(500700, 4699000, 500900, 4700000), 'Acuíferos muy permeables')]
        result, envelope = self.result(shapes)
        self.assertEqual(envelope, (499500, 4698500, 501500, 4700500))
        self.assertEqual(result.area_km2, 1.)
        self.assertEqual([(row.code, row.area_km2, row.percent) for row in result.rows],
                         [('D-1,12', .7, 70.), ('B-1,21', .2, 20.), ('', .1, 10.)])
        self.assertEqual(result.rows[0].description, 'Permeabilidad baja')
        self.assertEqual(result.uncovered_km2, .1)
        self.assertAlmostEqual(sum(row.percent for row in result.rows), 100.)
        self.assertEqual(len(result.features), 2)
        self.assertEqual(len(result.buffered_features), 1)
        boundary_buffer = ogr.CreateGeometryFromWkb(result.buffered_features[0].geometry_wkb)
        self.assertAlmostEqual(boundary_buffer.GetArea(), 200000.)
        self.assertAlmostEqual(boundary_buffer.Intersection(self.basin).GetArea(), 0.)
        for expected in ('Margas', '70,0 %', 'caudal de base', 'sequía', 'lluvia torrencial',
                         'surgencias', '1:1.000.000', 'divisoria subterránea'):
            self.assertIn(expected, result.summary)

    def test_competing_classes_are_counted_once_and_excluded_from_attribution(self):
        shapes = [formation('D-2,10', 'Margas con yesos', rectangle(500000, 4699000, 500600, 4700000)),
                  formation('A-1,2', 'Depósitos aluviales', rectangle(500400, 4699000, 501000, 4700000))]
        result, _ = self.result(shapes, buffer_m=0)
        self.assertEqual([row.percent for row in result.rows], [40., 40., 20.])
        self.assertEqual(result.rows[-1].name, 'Solape cartográfico')
        self.assertEqual(result.overlapping_km2, .2)
        self.assertEqual(result.uncovered_km2, 0.)
        self.assertFalse(result.buffered_features)
        self.assertEqual(sum(ogr.CreateGeometryFromWkb(item.geometry_wkb).GetArea() for item in result.features), 800000.)
        self.assertIn('80,0 %', result.summary)

    def test_no_coverage_and_cancellation(self):
        result, _ = self.result(())
        self.assertFalse(result.features)
        self.assertEqual(result.uncovered_km2, 1.)
        self.assertEqual(result.rows[0].name, 'Sin cobertura IGME')
        self.assertEqual(result.rows[0].percent, 100.)
        with patch.object(hydro, 'fetch_hydrogeology') as fetch:
            with self.assertRaises(InterruptedError):
                hydro.analyze_hydrogeology(self.basin.ExportToWkb(), self.reference.ExportToWkt(),
                                            cancelled=lambda: True)
            fetch.assert_not_called()

    def test_volcanic_perched_units_are_interpreted_from_actual_class(self):
        result, _ = self.result([formation('C-3,44', 'Series predominantemente basálticas', self.basin)])
        self.assertIn('materiales volcánicos', result.summary)
        self.assertIn('acuíferos colgados', result.summary)
        self.assertNotIn('kársticos', result.summary)


if __name__ == '__main__':
    unittest.main()
