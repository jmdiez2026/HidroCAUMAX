import unittest
from datetime import datetime,timedelta
import numpy as np
from caumax_consulta.clark_engine import (Event,excess,increments,equivalent_cn,time_area_hec,solve,parse_paste)

START=datetime(2026,12,19,10)

class EngineTests(unittest.TestCase):
    def event(self,depths=(10,20,30),dt=300,minutes=240):
        return Event(START,START+timedelta(minutes=minutes),dt,tuple(300*(i+1) for i in range(len(depths))),depths)

    def test_scs_initial_abstraction_and_cn(self):
        np.testing.assert_allclose(excess([0,5,10,20,60],10),[0,0,0,100/60,2500/100])
        np.testing.assert_array_equal(excess([0,5,60],0),[0,5,60])
        self.assertAlmostEqual(float(equivalent_cn(50.8)),50)
        self.assertAlmostEqual(sum(increments([10,20,30],10)),25)

    def test_event_resampling_and_dates(self):
        e=Event(START,START+timedelta(minutes=30),120,(300,840),(10,9))
        r=e.compute_rain()
        self.assertAlmostEqual(r.sum(),19)
        np.testing.assert_allclose(r[:3],[4,4,3])
        ends,depths=parse_paste('Fecha\tmm\n19/12/2026 10:05\t3,5\n19/12/2026 10:12\t7,0',START,60)
        self.assertEqual(ends,(300,720));self.assertEqual(depths,(3.5,7.))
        with self.assertRaises(ValueError):parse_paste('19/12/2026 09:00\t1',START,60)

    def test_ellipse_time_area(self):
        h=time_area_hec(3600,900)
        self.assertAlmostEqual(h.sum(),1)
        self.assertAlmostEqual(h[:2].sum(),.5)
        np.testing.assert_allclose(h,h[::-1])

    def test_water_balance_and_zero_rain(self):
        r=solve(self.event(),1e6,1,.5,10,['clark'])
        v=r['methods']['clark']
        self.assertAlmostEqual(v['generated_m3'],25000)
        self.assertAlmostEqual(v['volume_m3']+v['storage_m3']+v['transit_m3'],25000)
        self.assertGreater(v['peak_m3s'],0)
        z=solve(self.event((0,0,0)),1e6,1,.5,10,['clark'])
        self.assertEqual(z['methods']['clark']['q'].sum(),0)

    def test_single_distributed_modclark_matches_local_losses_and_balances(self):
        a=np.array([250000.,250000.,500000.]);d=np.array([0,350,1000.])
        r=solve(self.event(),1e6,1,.5,10,['clark_d8','modclark_ki'],
                distances=d,cell_areas=a,po_cells=np.full(3,10.))
        v=r['methods']
        np.testing.assert_allclose(v['clark_d8']['excess_mm'],v['modclark_ki']['excess_mm'],atol=1e-12)
        self.assertAlmostEqual(v['modclark_ki']['volume_m3']+v['modclark_ki']['storage_m3']+v['modclark_ki']['transit_m3'],v['modclark_ki']['generated_m3'])
        self.assertFalse(np.allclose(v['clark_d8']['q'],v['modclark_ki']['q']))

    def test_spatial_nonlinearity_and_truncated_tail(self):
        r=solve(self.event(minutes=15),1e6,1,.5,10,['modclark_ki'],
                distances=[0,1000],cell_areas=[5e5,5e5],po_cells=[0,20])
        v=r['methods']['modclark_ki']
        self.assertAlmostEqual(v['generated_m3'],(60+1600/140)*500)
        self.assertGreater(v['transit_m3'],0)
        self.assertAlmostEqual(v['volume_m3']+v['storage_m3']+v['transit_m3'],v['generated_m3'])
        self.assertAlmostEqual(v['error_m3'],0,places=7)

    def test_invalid_steps_and_missing_cells(self):
        with self.assertRaises(ValueError):solve(self.event(),1e6,1,.01,10,['clark'])
        with self.assertRaises(ValueError):solve(self.event(),1e6,1,.5,10,['modclark'],distances=[0,1],cell_areas=[5e5,5e5],po_cells=[10,20])
        with self.assertRaises(ValueError):solve(self.event(),1e6,1,.5,10,['modclark_ki'],distances=[0,1],cell_areas=[5e5,5e5],po_cells=[10,np.nan])
