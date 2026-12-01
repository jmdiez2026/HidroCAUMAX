import unittest

import numpy as np
from osgeo import gdal, ogr

import test_refinement_snap as fixtures
from caumax_consulta.manual_outlet import ManualOutletConsistencyError, build_manual_outlet
from caumax_consulta.reference_outlet_snap import propose_reference_course_outlet


class ReferenceCourseOutletTests(unittest.TestCase):
    def setUp(self):
        fixture = fixtures.RefinementSnapTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        self.dem, self.directions, reference, self.counts = fixture.valley(25)
        self.point = lambda row, col: tuple(fixture.fixture.point(self.dem, row, col))
        # A coarse segment across the valley, two rows downstream of the click.
        course = ogr.Geometry(ogr.wkbLineString)
        for col in (10, 17):
            course.AddPoint_2D(*self.point(20, col))
        original_x, original_y = self.point(18, 12)
        geometry = ogr.CreateGeometryFromWkb(reference['geometry_wkb'])
        self.context = dict(enable_reference_course_snap=True, resolution_key='25',
                            verify_reference_overlap=True, require_complete_coverage=True,
                            dem_path=str(self.dem), directions_path=str(self.directions),
                            original_x=original_x, original_y=original_y,
                            search_radius_m=500., reference_area_m2=geometry.GetArea(),
                            reference_geometry_wkb_hex=reference['geometry_wkb'].hex(),
                            reference_course_wkb_hex=bytes(course.ExportToWkb()).hex(),
                            reference_crs_wkt=reference['crs_wkt'])
        self.original = original_x, original_y

    def test_projected_course_selects_the_right_chain_and_delineates_both_banks(self):
        self.assertEqual(self.counts[18, 12], 2)
        before = self.dem.read_bytes(), self.directions.read_bytes()
        proposal = propose_reference_course_outlet(self.context, *self.original)
        outlet = proposal['x'], proposal['y']
        self.assertEqual(outlet, self.point(20, 10))
        self.assertEqual(proposal['reference_distance_m'], 0)
        self.assertFalse(proposal['requires_larger_coverage'])

        result = build_manual_outlet(self.context, *outlet)
        analysis = result['analysis']
        self.assertEqual(analysis.cell_count, self.counts[20, 10])
        self.assertEqual((analysis.selected_x, analysis.selected_y), self.original)
        watershed = ogr.CreateGeometryFromWkb(bytes(analysis.geometry_wkb))
        for col in (2, 17):
            point = ogr.Geometry(ogr.wkbPoint)
            point.AddPoint_2D(*self.point(1, col))
            self.assertTrue(watershed.Contains(point))
        course = ogr.CreateGeometryFromWkb(bytes(analysis.main_course_wkb))
        self.assertEqual(course.GetPoint_2D(0), outlet)
        self.assertGreater(course.GetPoint_2D(course.GetPointCount() - 1)[1], outlet[1])
        self.assertEqual(before, (self.dem.read_bytes(), self.directions.read_bytes()))

    def test_proposal_reports_edge_contact_and_cannot_publish_the_partial_basin(self):
        dataset = gdal.Open(str(self.directions), gdal.GA_Update)
        dataset.GetRasterBand(1).WriteArray(np.array([[4]], dtype=np.uint8), 10, 0)
        dataset = None
        proposal = propose_reference_course_outlet(self.context, *self.original)
        self.assertTrue(proposal['requires_larger_coverage'])
        with self.assertRaises(ManualOutletConsistencyError) as caught:
            build_manual_outlet(self.context, proposal['x'], proposal['y'])
        self.assertEqual(caught.exception.reason_code, 'clipped_manual_basin')


if __name__ == '__main__':
    unittest.main()
