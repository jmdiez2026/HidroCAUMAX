"""Round-trip complete Clark and ModClark results without the source project."""
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from zipfile import ZipFile, ZIP_DEFLATED

import numpy as np
from osgeo import ogr, osr

from caumax_consulta.basin_hydrology import basin_fingerprint
from caumax_consulta.clark_context import BasinInputs
from caumax_consulta.clark_engine import Event, solve
from caumax_consulta.clark_episode_archive import read_episode, write_episode
from caumax_consulta.clark_spatial import TravelGrid


class EpisodeArchiveTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / 'Sierra Espadán.zip'
        ref = osr.SpatialReference()
        ref.ImportFromEPSG(25830)
        wkt = ref.ExportToWkt()
        geom = ogr.CreateGeometryFromWkt('POLYGON ((360000 4600000,360200 4600000,'
                                        '360200 4599800,360000 4599800,360000 4600000))')
        a = SimpleNamespace(geometry_wkb=bytes(geom.ExportToWkb()), crs_wkt=wkt,
                            cell_width=100, cell_height=100, cell_count=4, area_m2=40000,
                            outlet_x=360150, outlet_y=4599850, values={'tc_h':4.328})
        self.context = BasinInputs(a, 'd8.tif', 'p0.tif', 24.6, 'P₀ CLC', 1., '', 4.328,
                                   (300.,600.), (1.,10.), 'Bloques', basin_fingerprint(a), 'mdt.tif')
        po = np.array([[8.,15.4],[35.,40.]])
        gt = (360000.,100.,0.,4600000.,0.,-100.)
        self.grid = TravelGrid(np.array([[100.*2**.5,100.],[100.,0.]]), np.ones((2,2),bool),
                               gt, wkt, 10000., po * .4417, 100., 'media')
        self.grid.po_ii = po
        self.state = dict(grid_factor=.4417, storm_label='Episodio de otoño',
                          control={'fechas':['19/10/2026','20/10/2026'], 'modo':'manual'})
        start = datetime(2026,10,19,0,20)
        self.event = Event(start, start+timedelta(days=1,minutes=22), 60.,
                           tuple((i+1)*300. for i in range(185)), tuple([.2]*144+[0.]*41))

    def result(self, methods):
        options = {}
        if 'modclark_ki' in methods:
            options.update(distances=self.grid.cells, cell_areas=self.grid.areas,
                           po_cells=self.grid.po[self.grid.mask])
        result = solve(self.event,self.context.area,4.328,.921864,24.6*.4417,methods,**options)
        result.update(antecedent_moisture='III', po_factor=.4417, po_ii_mm=24.6)
        return result

    def save(self, grid=None, result=None):
        with ZipFile(self.path, 'w', compression=ZIP_DEFLATED) as out:
            out.writestr('resumen.csv', 'Resumen')
            write_episode(out, self.context, grid, result, self.state)

    def test_restore_wet_scenario_exactly_without_files_or_solver(self):
        result = self.result(('clark', 'modclark_ki'))
        self.save(self.grid, result)
        with patch('caumax_consulta.clark_engine.solve', side_effect=AssertionError):
            context, grid, restored, state = read_episode(self.path)
        self.assertEqual(self.state,state)
        self.assertEqual((context.po_path,context.directions,context.dem_path), ('','',''))
        self.assertEqual(context.fingerprint, basin_fingerprint(context.analysis))
        self.assertEqual(context.storm_depths, self.context.storm_depths)
        self.assertEqual(context.analysis.values,self.context.analysis.values)
        self.assertEqual(grid.gt,self.grid.gt)
        for key in ('mask','distances','po','po_ii'):
            np.testing.assert_array_equal(getattr(grid,key), getattr(self.grid,key))
        self.assertEqual(set(restored), set(result))
        for key in set(restored) - {'methods'}:
            np.testing.assert_equal(restored[key],result[key])
        for method in result['methods']:
            np.testing.assert_equal(restored['methods'][method],result['methods'][method])
        grid.po[grid.mask] = grid.po_ii[grid.mask] * 2.4191
        np.testing.assert_array_equal(grid.po_ii, self.grid.po_ii)

    def test_aggregate_and_draft_without_a_grid(self):
        for result in (self.result(('clark',)), None):
            self.save(result=result)
            context, grid, restored, state = read_episode(self.path)
            self.assertIsNone(grid)
            self.assertEqual(state,self.state)
            if result is None:
                self.assertIsNone(restored)
            else:
                self.assertIsNone(restored['travel_seconds'])
                self.assertEqual(restored['event'],self.event)
        self.save(self.grid)
        _, grid, restored, _ = read_episode(self.path)
        np.testing.assert_array_equal(grid.po,self.grid.po)
        self.assertIsNone(restored)

    def test_reject_inconsistent_moisture_and_grid(self):
        self.state['grid_factor'] = 1.
        self.save(self.grid,self.result(('modclark_ki',)))
        with self.assertRaises(ValueError):
            read_episode(self.path)
        self.state['grid_factor'] = .4417
        self.grid.po[0,0] = np.nan
        self.save(self.grid)
        with self.assertRaises(ValueError):
            read_episode(self.path)

    def test_unknown_archive_and_unsafe_names(self):
        with ZipFile(self.path,'w') as archive:
            archive.writestr('resumen.csv','Resultados')
        with self.assertRaises(ValueError):
            read_episode(self.path)
        self.save()
        with ZipFile(self.path,'a') as archive:
            archive.writestr('../outside','x')
        with self.assertRaises(ValueError):
            read_episode(self.path)
        self.assertFalse((self.path.parent/'outside').exists())

    def test_cancel_read_or_write(self):
        self.save()
        with self.assertRaises(InterruptedError):
            read_episode(self.path, cancelled=lambda: True)
        with ZipFile(self.path,'w') as archive, self.assertRaises(InterruptedError):
            write_episode(archive,self.context,self.grid,None,self.state,cancelled=lambda: True)
