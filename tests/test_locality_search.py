"""IGN locality search and actual QGIS canvas navigation."""
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtTest import QTest
from qgis.PyQt.QtWidgets import QMainWindow
from qgis.core import QgsApplication, QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsPointXY, QgsProject
from qgis.gui import QgsMapCanvas, QgsMapToolPan
from caumax_consulta import locality_search as ls


def candidate(identifier, type_, name, muni, province='Valladolid', region='Castilla y León'):
    return {'id':identifier, 'type':type_, 'poblacion':name if type_=='poblacion' else None,
            'muni':muni, 'province':province, 'comunidadAutonoma':region, 'address':name+', '+province}


class LocalityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QgsApplication.instance() or QgsApplication([],False)
        cls.app.initQgis()

    def setUp(self):
        self.window=QMainWindow()
        self.canvas=QgsMapCanvas(self.window)
        self.window.setCentralWidget(self.canvas)
        self.canvas.freeze(True)
        self.canvas.setDestinationCrs(QgsCoordinateReferenceSystem('EPSG:25830'))
        self.window.resize(1000,700)
        self.messages=Mock()
        self.tasks=[]
        self.iface=SimpleNamespace(mapCanvas=lambda:self.canvas,messageBar=lambda:self.messages)
        self.toolbar=self.window.addToolBar('HidroCAUMAX')
        self.widget=ls.LocalitySearch(self.iface,self.toolbar)
        self.action=self.toolbar.addWidget(self.widget)
        self.manager=SimpleNamespace(addTask=lambda task:self.tasks.append(task) or len(self.tasks))
        self.manager_patch=patch.object(QgsApplication,'taskManager',return_value=self.manager)
        self.manager_patch.start(); self.addCleanup(self.manager_patch.stop)
        self.window.show(); self.app.processEvents()

    def tearDown(self):
        self.widget.dispose()
        self.window.close()
        self.window.deleteLater()
        self.app.processEvents()

    def test_population_preferred_and_homonyms_kept(self):
        rows=[candidate('1','poblacion','San Pedro','San Pedro','Albacete','Castilla-La Mancha'),
              candidate('2','Municipio','San Pedro','San Pedro','Albacete','Castilla-La Mancha'),
              candidate('3','poblacion','San Pedro','Lugo','Lugo','Galicia'),
              candidate('4','callejero','San Pedro','San Pedro')]
        with patch.object(ls,'_request',return_value=rows) as api:
            matches=ls.search_localities('San Pedro')
        self.assertEqual({x.identifier for x in matches},{'1','3'})
        self.assertTrue(all(x.exact('SAN PEDRO') for x in matches))
        self.assertNotEqual(matches[0].label,matches[1].label)
        self.assertEqual(api.call_args.args[0],'candidates')
        self.assertIn('callejero',api.call_args.args[1]['no_process'])

    def test_id_specific_resolution_and_coordinate_validation(self):
        c=ls.Locality('123','poblacion','Valladolid','Valladolid','Valladolid','Castilla y León','Valladolid, Valladolid')
        with patch.object(ls,'_request',return_value={'id':'123','type':'poblacion','lat':41.65,'lng':-4.72}) as api:
            loc=ls.resolve_locality(c)
        self.assertEqual(loc,{'lat':41.65,'lon':-4.72})
        self.assertEqual(api.call_args.args[1],{'id':'123','type':'poblacion'})
        for data in ({'id':'wrong','type':'poblacion','lat':41,'lng':-4},
                     {'id':'123','type':'poblacion','lat':0,'lng':0},
                     {'id':'123','type':'poblacion','lat':91,'lng':-4}):
            with patch.object(ls,'_request',return_value=data):
                with self.assertRaises(ValueError): ls.resolve_locality(c)

    def test_zoom_preserves_crs_layers_and_map_tool_both_crs(self):
        original_tool=QgsMapToolPan(self.canvas)
        self.canvas.setMapTool(original_tool)
        ids=set(QgsProject.instance().mapLayers())
        for epsg in ('EPSG:25830','EPSG:4326'):
            with self.subTest(crs=epsg):
                crs=QgsCoordinateReferenceSystem(epsg)
                self.canvas.setDestinationCrs(crs)
                extent=ls.zoom_locality(self.canvas,{'lon':-4.72,'lat':41.65})
                point=QgsCoordinateTransform(QgsCoordinateReferenceSystem('EPSG:4326'),crs,
                    QgsProject.instance().transformContext()).transform(QgsPointXY(-4.72,41.65))
                self.assertTrue(extent.contains(point))
                self.assertTrue(self.canvas.extent().contains(point))
                self.assertGreater(extent.width(),0)
                self.assertEqual(self.canvas.mapSettings().destinationCrs(),crs)
                self.assertIs(self.canvas.mapTool(), original_tool)
                self.assertEqual(set(QgsProject.instance().mapLayers()),ids)

    def test_enter_and_two_step_lookup_zoom_in_map(self):
        rows=[candidate('1','poblacion','Valladolid','Valladolid')]
        location={'id':'1','type':'poblacion','geom':'POLYGON((-4.75 41.63,-4.69 41.63,-4.69 41.67,-4.75 41.67,-4.75 41.63))'}
        self.widget.field.setText('Valladolid')
        QTest.keyClick(self.widget.field,Qt.Key_Return)
        self.assertEqual(len(self.tasks),1)
        self.assertTrue(self.widget.field.isEnabled())
        with patch.object(ls,'_request',side_effect=[rows,location]):
            self.assertTrue(self.tasks[0].run())
            self.tasks[0].finished(True)
            self.assertEqual(len(self.tasks),2)
            self.assertTrue(self.tasks[1].run())
            self.tasks[1].finished(True)
        self.assertTrue(self.widget.field.isEnabled())
        center=QgsCoordinateTransform(QgsCoordinateReferenceSystem('EPSG:4326'),
                                      self.canvas.mapSettings().destinationCrs(),
                                      QgsProject.instance().transformContext()).transform(QgsPointXY(-4.72,41.65))
        self.assertTrue(self.canvas.extent().contains(center))
        self.messages.pushMessage.assert_called()

    def test_ambiguity_selection_exact_id(self):
        rows=[candidate('1','poblacion','San Pedro','San Pedro','Albacete','Castilla-La Mancha'),
              candidate('2','poblacion','San Pedro','Lugo','Lugo','Galicia')]
        self.widget.field.setText('San Pedro'); self.widget.search()
        with patch.object(ls,'_request',return_value=rows):
            self.assertTrue(self.tasks[0].run())
        with patch.object(ls.QInputDialog,'getItem',side_effect=lambda *a:(a[3][1],True)) as choose:
            self.tasks[0].finished(True)
            choose.assert_called_once()
        self.assertEqual(self.tasks[1].value.identifier,'2')
        self.assertTrue(self.tasks[1].resolve)

    def test_compact_field_and_automatic_suggestions_no_zoom_until_choice(self):
        self.assertEqual(self.widget.field.width(),128)
        self.assertFalse(hasattr(self.widget,'button'))
        self.widget.field.setFocus()
        original=self.canvas.extent()
        QTest.keyClicks(self.widget.field,'San Pedro')
        self.assertEqual(len(self.tasks),0)
        QTest.qWait(420)
        self.assertEqual(len(self.tasks),1)
        self.assertFalse(self.tasks[0].submit)
        rows=[candidate('1','poblacion','San Pedro','San Pedro','Albacete','Castilla-La Mancha'),
              candidate('2','poblacion','San Pedro','Lugo','Lugo','Galicia')]
        with patch.object(ls,'_request',return_value=rows):
            self.assertTrue(self.tasks[0].run())
            self.tasks[0].finished(True)
        self.assertEqual(self.canvas.extent(),original)
        self.assertEqual(len(self.widget._model.stringList()),2)
        self.widget._completer.activated[str].emit(self.widget._model.stringList()[1])
        self.assertEqual(len(self.tasks),2)
        self.assertEqual(self.tasks[-1].value.identifier,'2')
        self.assertTrue(self.tasks[-1].resolve)
        self.widget.search()
        self.assertEqual(len(self.tasks),2)

    def test_popup_keyboard_enter_resolves_highlighted_locality(self):
        self.window.show()
        self.window.activateWindow()
        self.widget.field.setFocus()
        self.app.processEvents()
        self.widget.field.setText('San Pedro')
        rows=[candidate('1','poblacion','San Pedro','San Pedro','Albacete','Castilla-La Mancha'),
              candidate('2','poblacion','San Pedro','Lugo','Lugo','Galicia')]
        with patch.object(ls,'_request',return_value=rows):
            matches=ls.search_localities('San Pedro')
        self.widget._display_suggestions('San Pedro',matches)
        popup=self.widget._completer.popup()
        self.assertTrue(popup.isVisible())
        popup.setCurrentIndex(popup.model().index(1,0))
        QTest.keyClick(self.widget.field,Qt.Key_Return)
        self.assertEqual(len(self.tasks),1)
        self.assertEqual(self.tasks[0].value.identifier,'2')
        self.assertTrue(self.tasks[0].resolve)

    def test_enter_submits_running_suggestion_without_duplicate_query(self):
        self.widget.field.setText('Madrid')
        self.widget._suggest()
        self.assertFalse(self.tasks[0].submit)
        self.widget.search()
        self.assertTrue(self.tasks[0].submit)
        self.assertEqual(len(self.tasks),1)

    def test_stale_response_and_no_result_do_not_move_map(self):
        self.widget.field.setText('Valladolid'); self.widget.search()
        old=self.tasks[0]
        self.widget.field.setText('Madrid'); self.widget.field.textEdited.emit('Madrid')
        self.assertTrue(old.isCanceled())
        old.finished(True)
        self.assertEqual(len(self.tasks),1)
        self.widget.search()
        with patch.object(ls,'_request',return_value=[]):
            self.assertTrue(self.tasks[-1].run())
            self.tasks[-1].finished(True)
        self.messages.pushMessage.assert_called()
        self.widget.search()
        running=self.tasks[-1]; self.widget.dispose()
        self.assertTrue(running.isCanceled())
        self.assertIsNone(running.callback)

if __name__=='__main__': unittest.main()
