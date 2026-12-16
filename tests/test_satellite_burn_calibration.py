import copy
import tempfile
import unittest
from pathlib import Path
import numpy as np
from osgeo import osr,gdal
from caumax_consulta import satellite_burn_calibration as c
from caumax_consulta.satellite_burn_calibration_dialog import export_prediction,grid_context

def case(i, reverse=False):
    # Distinct fires; synthetic values and independent labels for algorithm tests.
    a=np.concatenate([np.full(100,.05+i*.001),np.full(100,.85+i*.001)]).reshape(10,20)
    v=np.concatenate([np.array([1]*10+[0]*90),np.array([1]*90+[0]*10)]).reshape(10,20)
    if reverse: v=1-v
    return c.make_case(a,v,event_id=f'fire-{i}',source='synthetic unit test only',
                       dates=['2022-06-01','2022-07-01'],bounds=[-10+i,40,-9.6+i,40.5],resolution=20)

class CalibrationTests(unittest.TestCase):
    def test_equal_fire_fit_frozen_holdout_and_unknown_bins(self):
        fit=c.fit([case(i) for i in range(3)],[case(3),case(4)])
        self.assertTrue(fit['accepted'])
        self.assertAlmostEqual(fit['probabilities'][0],.1)
        self.assertAlmostEqual(fit['probabilities'][8],.9)
        self.assertLess(fit['macro_brier'],fit['macro_baseline_brier'])
        self.assertIsNone(fit['probabilities'][1])
        self.assertAlmostEqual(fit['reliability'][0]['observed_frequency'],.1)
        self.assertEqual(fit['post_scene_season'],'summer')
        with self.assertRaises(ValueError):
            c.apply(np.array([[.05]]),fit,resolution=20,dates=['2023-01-01','2023-02-01'],bounds=[0,40,.5,40.5])
        out=c.apply(np.array([[.05,.15,.85,np.nan]]),fit,resolution=20,
                    dates=['2023-06-01','2023-07-01'],bounds=[0,40,.5,40.5])
        np.testing.assert_allclose(out,[[.1,np.nan,.9,np.nan]],equal_nan=True)
        changed=copy.deepcopy(fit); changed['probabilities'][0]=.95
        with self.assertRaises(ValueError):
            c.apply(np.array([[.05]]),changed,resolution=20,dates=['2023-06-01','2023-07-01'],bounds=[0,40,.5,40.5])

    def test_no_leakage_and_reject_failed_holdout(self):
        train=[case(i) for i in range(3)]
        with self.assertRaises(ValueError): c.fit(train,[case(0),case(4)])
        duplicate=case(4); duplicate['bounds']=train[0]['bounds']
        with self.assertRaises(ValueError): c.fit(train,[case(3),duplicate])
        model=c.fit(train,[case(3,True),case(4,True)])
        self.assertFalse(model['accepted'])
        with self.assertRaises(ValueError): c.apply(np.array([[.05]]),model,resolution=20,
                                    dates=['2023-06-01','2023-07-01'],bounds=[0,40,.5,40.5])

    def test_prediction_creates_separate_named_files_with_nodata(self):
        crs=osr.SpatialReference(); crs.ImportFromEPSG(25830)
        grid=dict(width=3,height=1,gt=(400000,20,0,4500000,0,-20),wkt=crs.ExportToWkt())
        self.assertEqual(grid_context(grid)[0],20)
        model=c.fit([case(i) for i in range(3)],[case(3),case(4)])
        with tempfile.TemporaryDirectory() as f:
            root=Path(f); marker=root/'clasificacion_automatica.tif'; marker.write_bytes(b'unchanged')
            path=export_prediction(root,grid,np.array([[.05,.85,.55]]),model,['2023-06-01','2023-07-01'])
            self.assertEqual(marker.read_bytes(),b'unchanged')
            ds=gdal.Open(str(path/'probabilidad_calibrada_experimental.tif'))
            np.testing.assert_allclose(ds.ReadAsArray(),[[.1,.9,-9999]],rtol=1e-6)
            self.assertEqual(ds.GetRasterBand(1).GetNoDataValue(),-9999)
            ds=None
            self.assertTrue((path/'modelo_y_prediccion.json').is_file())
            self.assertTrue(c.read_json(path/'modelo_y_prediccion.json')['model']['accepted'])

    def test_case_rejects_nonbinary_and_no_negatives(self):
        args=dict(event_id='A',source='B',dates=['2022-06-01','2022-07-01'],bounds=[1,2,3,4],resolution=20)
        for ref in ([[1,1]],[[0,.2]]):
            with self.assertRaises(ValueError): c.make_case([[.1,.9]],ref,**args)
        with self.assertRaises(ValueError): c.make_case([[.1,.9]],[[0,1]],**dict(args,resolution=300))

if __name__=='__main__': unittest.main()
