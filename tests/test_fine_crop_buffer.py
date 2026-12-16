import unittest
from caumax_consulta.po_clip import reference_crop_buffer

class FineBufferTests(unittest.TestCase):
    def test_native_fine_rules_and_other_products(self):
        for size, expected in ((.5,10),(1,10),(2,20),(5,500),(25,500),(500,1000)):
            self.assertEqual(reference_crop_buffer(size,size,fine=True),expected)
        self.assertEqual(reference_crop_buffer(.5,2,fine=True),20)
        self.assertEqual(reference_crop_buffer(.5,.5),500)
        self.assertEqual(reference_crop_buffer(2,2),500)
