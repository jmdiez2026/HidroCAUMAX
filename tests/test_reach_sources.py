import time
import unittest
from types import SimpleNamespace as NS

from osgeo import osr
from qgis.core import QgsApplication
from qgis.PyQt.QtTest import QTest

from caumax_consulta.reach_sources import sources
from caumax_consulta.rational_frequency import frequency_from_query


class ReachSourcesTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QgsApplication.instance() or QgsApplication([], False)
        ref = osr.SpatialReference()
        ref.ImportFromEPSG(25830)
        cls.wkt = ref.ExportToWkt()

    def test_computed_hydrographs_are_isolated_and_invalidated_with_basin(self):
        from test_clark_dialog import ClarkDialogTests
        dialog, fixture = ClarkDialogTests._dialog_with_storm(self)
        plugin = NS(_clark_dialog=dialog)
        self.assertEqual(sources(plugin), [])
        dialog.clark.setChecked(True)
        dialog.modclark.setChecked(True)
        dialog.calculate()
        deadline = time.monotonic()+10
        while dialog._task is not None and time.monotonic() < deadline:
            QTest.qWait(20)
        self.assertIsNotNone(dialog._result, dialog.status.text())
        saved = sources(plugin)
        self.assertEqual(len(saved), 2)
        event = dialog._result['event']
        for src, data in zip(saved, dialog._result['methods'].values()):
            self.assertEqual(src.outlet, (fixture.a.outlet_x, fixture.a.outlet_y))
            self.assertEqual(src.peak, data['peak_m3s'])
            self.assertEqual(src.inflow, tuple(data['q']))
            self.assertEqual(src.start, event.start)
            self.assertEqual(src.dt, event.step_seconds)
        # Another basin edition invalidates captured results even before Refresh.
        dialog._dialogs[0]._resolution_pending = True
        self.assertEqual(sources(plugin), [])
        dialog._dialogs[0]._resolution_pending = False
        dialog._dialogs[0].rational_p0_input = lambda: (dialog._context.fingerprint, 'internal', 17.)
        self.assertEqual(sources(plugin), [])
        dialog.c.stepUp()
        self.assertEqual(sources(plugin), [])
        self.assertGreater(max(saved[0].inflow), 0.)

    def _active(self):
        native = object()
        result = dict(period=7.5, flow=23.321,
                      frequency=dict(maximum_period=25, flows=[1., None, 25., 35., None, None]))
        binding = NS(dialog=native, manual_mode=NS(active=False), basin_ready=True, calculating=set(),
                     automatic_running=False, recalculation_timer=NS(isActive=lambda:False),
                     picked_point_request=None, flow_result=result, flow_signature='today',
                     source_signature='rasters', basin_stamp='basin')
        bridge = NS(_bindings={id(native):binding}, _linked_basin=lambda b:None,
                    _flow_signature=lambda b:'today', _source_signature=lambda d:'rasters',
                    _basin_stamp=lambda d:'basin',
                    _study_point=lambda b:(460001.,4600002.,NS(toWkt=lambda:self.wkt)))
        return NS(_rational_layers=bridge), binding

    def test_active_rational_without_open_basin_has_only_accepted_periods(self):
        plugin, binding = self._active()
        rows = sources(plugin)
        self.assertEqual([row.peak for row in rows], [1., 23.321, 25., 35.])
        self.assertIn('7,5 años', rows[1].label)
        self.assertTrue(all(row.inflow is None and row.dt is None and row.start is None for row in rows))
        self.assertTrue(all(row.outlet == (460001.,4600002.) for row in rows))
        binding.flow_signature = 'stale'
        self.assertEqual(sources(plugin), [])
        binding.flow_signature = 'today'
        binding.basin_stamp = 'other'
        self.assertEqual(sources(plugin), [])

    def test_saved_rational_respects_pending_and_reprojected_location(self):
        # The saved native point is expressed in a different CRS.
        ref = osr.SpatialReference()
        ref.ImportFromEPSG(32630)
        result = dict(period=2, flow=5.42,
                      frequency=dict(maximum_period=25, flows=[5., 8., 10., 17., None, None]))
        context = dict(flow_status='calculated', flow_result=result, fingerprint='a',
                       crs_wkt=ref.ExportToWkt(), outlet=dict(x=500000., y=4599000.))
        query = NS(source_kind='rational', rational_context=context, flow=5.42, period=2)
        panel = NS(_calculation_identity=('a',result), frequency=NS(model=frequency_from_query(query)))
        display = NS(query=query, _disposed=False, analysis=object(), _surface_valid=True,
                     _surface_pending=False, _resolution_pending=False, rational_frequency_widget=panel)
        plugin = NS(_saved_dialogs=[display])
        rows = sources(plugin)
        self.assertEqual([row.peak for row in rows],[5.42,8.,10.,17.])
        self.assertAlmostEqual(rows[0].outlet[0],500000.,places=2)
        display._incoming_rational_query = NS()
        self.assertEqual(sources(plugin), [])
        display._incoming_rational_query = None
        panel._calculation_identity = ('b',result)
        self.assertEqual(sources(plugin), [])
