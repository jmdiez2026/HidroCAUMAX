import unittest
from qgis.core import QgsApplication,QgsProject,QgsVectorLayer
from caumax_consulta.po_layer_group import NAME,add,group

class PoGroupTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QgsApplication.instance() or QgsApplication([],False)

    def test_new_layers_in_own_group_and_user_deletion_stays_deleted(self):
        project=QgsProject()
        root=project.layerTreeRoot()
        official=root.addGroup('CAUMAX_CAPAS')
        one=QgsVectorLayer('Point?crs=epsg:25830','Po','memory')
        two=QgsVectorLayer('Point?crs=epsg:25830','CLC','memory')
        first=add(project,one)
        second=add(project,two,after=one.id())
        self.assertEqual(root.children(),[group(project),official])
        self.assertEqual(group(project).name(),NAME)
        self.assertEqual(group(project).children(),[first,second])
        self.assertFalse(first.isExpanded())
        ident=one.id()
        project.removeMapLayer(ident)
        self.assertIsNone(root.findLayer(ident))
        self.assertEqual(group(project).children(),[second])
