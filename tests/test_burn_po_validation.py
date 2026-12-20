"""The project accepts only confirmed, basin-specific fire perimeters."""
import unittest
from copy import deepcopy

from qgis.core import QgsApplication, QgsRasterLayer
from caumax_consulta import burn_po, project_map, session_store
import test_burn_po as fixture


class SavedFireTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QgsApplication.instance() or QgsApplication([], False)
        cls.app.initQgis()

    def setUp(self):
        case = self.case = fixture.BurnPoTests()
        case.setUp()
        self.addCleanup(case.doCleanups)
        self.analysis = case.f.analysis
        self.fire = dict(case.scenario([[4, 3], [0, -1]]), approved=True)

    def validate(self, fire):
        return session_store._po_internal_info(
            dict(burn_scenario=fire), self.analysis.area_m2, None, analysis=self.analysis)['burn_scenario']

    def test_long_perimeter_without_access_to_local_review_folder(self):
        perimeter = burn_po.scenario_geometry(self.fire, self.analysis)
        perimeter.Segmentize(.05)
        fire = dict(self.fire, geometry_wkb=bytes(perimeter.ExportToWkb()).hex(),
                    review_folder='otro_equipo/revision_incendios/01')
        self.assertGreater(len(fire['geometry_wkb']), 16384)
        self.assertEqual(self.validate(fire), fire)
        empty = dict(self.case.scenario([[0, 0], [1, 2]]), approved=True)
        self.assertEqual(self.validate(empty), empty)

    def test_legacy_and_unknown_fields(self):
        self.assertEqual(session_store._po_internal_info({}, 1., None), {})
        with self.assertRaises(ValueError):
            session_store._po_internal_info({'extra': 42}, 1., None, analysis=self.analysis)
        with self.assertRaises(ValueError):
            session_store._po_internal_info(dict(burn_scenario=self.fire), 1., None)
        missing = deepcopy(self.fire)
        missing.pop('geometry_wkb')
        with self.assertRaises(ValueError):
            self.validate(missing)

    def test_invalid_or_unconfirmed_scenario_is_rejected(self):
        for change in (dict(approved=False), dict(approved=1), dict(extra=1), dict(schema=True),
                       dict(basin_fingerprint='0' * 64), dict(geometry_wkb='bad geometry'),
                       dict(burned_km2=0.), dict(burned_pct=12.), dict(observed_pct=15.),
                       dict(observed_pct=float('nan')), dict(review_folder=123),
                       dict(dates=['2026-09-01', '2026-07-01']), dict(threshold=[2, 3, 4])):
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.validate(dict(self.fire, **change))

    def test_map_capture_preserves_the_supervised_property(self):
        layer = QgsRasterLayer(str(self.case.f.dem), 'P₀')
        layer.setCustomProperty('HidroCAUMAX/po_supervised', True)
        layer.setCustomProperty('HidroCAUMAX/ramp_key', 'burned')
        props = project_map._properties(layer)
        self.assertTrue(props['HidroCAUMAX/po_supervised'])
        self.assertEqual(props['HidroCAUMAX/ramp_key'], 'burned')
