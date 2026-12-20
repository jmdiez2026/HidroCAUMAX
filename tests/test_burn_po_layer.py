"""Supervised raster publication, visibility and return to the ordinary P₀ palette."""
from types import SimpleNamespace
import unittest
from qgis.core import QgsApplication, QgsProject
from caumax_consulta.basin_dialog import BasinDialog
from caumax_consulta.po_clip import publish_clipped_raster
from caumax_consulta.po_layer_group import group
import test_internal_po as fixture


class BurnLayerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QgsApplication.instance() or QgsApplication([], False)
        cls.app.initQgis()

    def test_published_clip_reveals_group_and_preserves_normal_preferences(self):
        f = fixture.InternalPoTests()
        f.setUp()
        self.addCleanup(f.doCleanups)
        project = QgsProject.instance()
        target = group(project)
        self.addCleanup(project.layerTreeRoot().removeChildNode, target)
        target.setItemVisibilityChecked(False)
        source = f.raster('supervisado.tif', [[4, 6], [8, 15]])
        layer = publish_clipped_raster(source, 'po_internal', register_generated=False,
                                       replace_previous=False)
        self.addCleanup(project.removeMapLayer, layer.id())
        node = target.findLayer(layer.id())
        self.assertIsNotNone(node)
        self.assertTrue(node.isVisible())
        # A restored result may already exist in a hidden group.
        target.setItemVisibilityChecked(False)
        self.assertFalse(node.isVisible())
        settings = {'key': 'terrain', 'fixed_range': (0., 80.)}
        scenario = {'approved': True}
        host = SimpleNamespace(
            basin_hydrology_widget=SimpleNamespace(
                snapshot=lambda: {'po_internal_info': {'burn_scenario': scenario}}),
            _clip_styles={'po_internal': dict(settings)})
        host._supervised_po_clip = lambda kind: BasinDialog._supervised_po_clip(host, kind)
        BasinDialog._apply_clip_style(host, layer, 'po_internal')
        self.assertEqual(target.name(), 'HidroCAUMAX · Umbral Po')
        self.assertTrue(node.isVisible())
        self.assertEqual(layer.name(), 'Umbral Po interno // Reclasificado · Recorte cuenca')
        self.assertEqual(layer.customProperty('HidroCAUMAX/ramp_key'), 'burned')
        self.assertEqual(host._clip_styles['po_internal'], settings)
        scenario.clear()
        normal = publish_clipped_raster(f.raster('inicial.tif', [[25, 30], [31, 35]]), 'po_internal',
                                        register_generated=False, replace_previous=False)
        self.addCleanup(project.removeMapLayer, normal.id())
        BasinDialog._apply_clip_style(host, normal, 'po_internal')
        self.assertNotIn('Reclasificado', normal.name())
        self.assertEqual(normal.customProperty('HidroCAUMAX/ramp_key'), 'terrain')
