"""Round-trip of map display and weather context without remote services."""
import json
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from qgis.PyQt.QtCore import QPointF
from qgis.PyQt.QtGui import QImage
from qgis.PyQt.QtWidgets import QCheckBox, QComboBox, QDoubleSpinBox
from qgis.core import QgsApplication

from caumax_consulta.satellite_compare import SatelliteCompare
from caumax_consulta.satellite_interpretation import SatelliteInterpretation
from caumax_consulta.satellite_view_state import snapshot_view, restore_view, saved_context


class ViewStateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QgsApplication.instance() or QgsApplication([], False)

    def test_map_and_context_round_trip(self):
        panel = SatelliteInterpretation()
        compare = SatelliteCompare(sidebar=panel)
        self.addCleanup(compare.deleteLater)
        d = SimpleNamespace(compare=compare, interpretation=panel, expand_view=QCheckBox(),
                            emphasize=QCheckBox(), zone=QComboBox(), tolerance=QDoubleSpinBox(),
                            _zones={'Cuenca': {}, 'Solo buffer': {}}, _classify=Mock())
        d.zone.addItems(list(d._zones))
        image = QImage(120, 115, QImage.Format_RGB32)
        image.fill(0)
        compare.set_images(image, image, 'A', 'B', image)
        d.zone.setCurrentIndex(1)
        d.tolerance.setValue(.25)
        d.expand_view.setChecked(True)
        d.emphasize.setChecked(True)
        compare._buttons['diff'].click()
        view = compare._viewer
        view.fraction = .21
        view.magnify(4.)
        view._center = QPointF(.3, .7)
        panel._land = dict(soil='C', soil_pct=65.)
        panel._rain = {'2026-04-04': dict(mm7=5., mm30=11.)}
        state = json.loads(json.dumps(snapshot_view(d), allow_nan=False))

        d.zone.setCurrentIndex(0)
        d.tolerance.setValue(.05)
        d.expand_view.setChecked(False)
        d.emphasize.setChecked(False)
        compare.clear()
        compare.set_images(image, image, 'A', 'B', image)
        panel.weather.setChecked(False)
        result = dict(product=dict(id='s2_ndvi'), rows=[
            dict(day='2026-04-04', label='A'), dict(day='2026-04-06', label='B')])
        with patch.object(panel, '_launch') as launch, patch(
                'caumax_consulta.satellite_interpretation._location', return_value=(40., -3.)):
            panel.load(result, None, True, archived=state)
            restore_view(d, state)
            self.assertEqual(snapshot_view(d), state)
            self.assertTrue(compare._buttons['diff'].isChecked())
            self.assertEqual(compare.zoom_label.text(), '4×')
            self.assertEqual(panel._land['soil'], 'C')
            self.assertEqual(panel._rain['2026-04-04']['mm30'], 11.)
            self.assertEqual(d.zone.currentText(), 'Solo buffer')
            d._classify.assert_called_once()
            panel.weather.setChecked(False)
            self.assertIsNone(panel._rain)
            panel.weather.setChecked(True)
            self.assertEqual(panel._rain['2026-04-04']['mm7'], 5.)
            launch.assert_not_called()

    def test_context_is_checked_before_rendering(self):
        for state in ({'land': {'soil': 42}}, {'rain': {'2025-01-01': {'mm7': 0.}}},
                      {'rain': {'2025-01-01': {'mm7': 0., 'mm30': float('nan')}}}):
            with self.assertRaises(ValueError):
                saved_context(state)
