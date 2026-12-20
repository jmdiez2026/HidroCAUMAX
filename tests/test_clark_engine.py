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

    def test_basturs_clark_from_measured_rain(self):
        """Basturs example, slides 6, 8 and 11. No intermediate rounding."""
        rain=(2.18,2.57,3.18,4.28,7.23,16.63,5.29,3.63,2.84,2.36)
        dt=360
        # The automatic window includes Tc + 5 K after the one-hour storm.
        e=Event(START,START+timedelta(seconds=31*dt),dt,tuple(range(dt,3601,dt)),rain)
        result=solve(e,3_100_000.,1.,.213,15.9,['clark'])
        v=result['methods']['clark']
        self.assertAlmostEqual(result['rain'].sum(),50.19)
        self.assertAlmostEqual(equivalent_cn(15.9),76.2,places=1)
        np.testing.assert_allclose(v['excess_mm'][:10].round(2),
                                   [0.,0.,0.,0.,.15,3.93,2.09,1.62,1.36,1.18])
        self.assertAlmostEqual(v['excess_mm'].sum(),10.3331057211,places=8)
        np.testing.assert_allclose((3.1*v['time_area']).round(2),
                                   [.14,.25,.33,.39,.44,.44,.39,.33,.25,.14])
        self.assertAlmostEqual(v['arrival'].max(),11.47,places=2)
        self.assertAlmostEqual(v['peak_m3s'],10.05885847,places=7)
        self.assertLess(abs(v['peak_m3s']-10.05),.01)
        # The slides assign each mean ordinate to the end of its interval.
        self.assertAlmostEqual((np.argmax(v['arrival'])+1)*dt/3600,1.2)
        self.assertAlmostEqual((np.argmax(v['q'])+1)*dt/3600,1.4)
        self.assertAlmostEqual(v['peak_seconds']/3600,1.3)  # start of the peak interval
        self.assertAlmostEqual(v['generated_m3'],v['volume_m3']+v['storage_m3']+v['transit_m3'])
        self.assertLess(abs(v['error_m3']),1e-8)

    def test_basturs_routing_from_tabulated_inflows(self):
        """Slide 11 uses two-decimal inlet ordinates, unlike the full calculation."""
        from caumax_consulta.clark_engine import reservoir
        inflow=np.array([0.,0.,0.,0.,.06,1.64,3.71,5.84,8.,10.13,11.36,
                         11.47,10.87,9.58,7.39,4.46,2.66,1.36,.46]+[0.]*9)
        outflow=[0.,0.,0.,0.,.01,.33,1.22,2.57,4.22,6.06,7.84,9.20,9.95,
                 10.05,9.46,8.11,6.38,4.72,3.27,2.11,1.31,.81,.50,.31,.19,.12,.07,.05]
        dt=360
        k=.213*3600
        v=reservoir(inflow*dt,len(inflow),dt,k,inflow.sum()*dt,lambda:False)
        c0=.5*dt/(k+.5*dt)
        c2=1-2*c0
        expected=[0.]
        for old,new in zip(inflow,inflow[1:]):
            expected.append(c0*(old+new)+c2*expected[-1])
        np.testing.assert_allclose(v['q'],expected,atol=1e-12,rtol=0.)
        np.testing.assert_allclose(v['q'],outflow,atol=.01,rtol=0.)
        self.assertAlmostEqual(v['peak_m3s'],10.05,places=2)
        self.assertEqual(int(np.argmax(v['q']))+1,14)
