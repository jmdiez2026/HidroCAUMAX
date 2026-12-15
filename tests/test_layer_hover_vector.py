import unittest

from qgis.core import (
    QgsApplication, QgsCategorizedSymbolRenderer, QgsCoordinateReferenceSystem,
    QgsFeature, QgsFillSymbol, QgsGeometry, QgsMapSettings, QgsMarkerSymbol, QgsNullSymbolRenderer,
    QgsPointXY, QgsProject, QgsRectangle, QgsRendererCategory,
    QgsRuleBasedRenderer, QgsVectorLayer,
)

from caumax_consulta.layer_hover_vector import vector_lines


class VectorHoverTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QgsApplication.instance() or QgsApplication([], False)

    def layer(self, kind, fields, records, crs='EPSG:25830'):
        uri = kind + '?crs=' + crs + ''.join('&field=' + field for field in fields)
        layer = QgsVectorLayer(uri, 'Título de capa excluido', 'memory')
        self.assertTrue(layer.isValid())
        features = []
        for wkt, values in records:
            feature = QgsFeature(layer.fields())
            feature.setGeometry(QgsGeometry.fromWkt(wkt))
            feature.setAttributes(values)
            features.append(feature)
        self.assertTrue(layer.dataProvider().addFeatures(features)[0])
        layer.updateExtents()
        return layer

    def test_multiline_exact_distance_nearest_and_zero_radius(self):
        lines = self.layer('MultiLineString', ['cota_m:double'], [
            ('MULTILINESTRING ((0 0, 10 0), (0 10, 10 10))', [814.02]),
            ('MULTILINESTRING ((0 5, 10 5), (0 15, 10 15))', [820]),
        ])
        self.assertEqual(vector_lines(lines, QgsPointXY(5, 4), 5)[0], 'Cota 820 m')
        self.assertEqual(vector_lines(lines, QgsPointXY(5, 10), 0)[0], 'Cota 814,02 m')
        self.assertFalse(vector_lines(lines, QgsPointXY(5, 3), 1.99))
        self.assertFalse(vector_lines(lines, QgsPointXY(11, 11), 1.01))

    def test_clc_multipart_polygon_hole_and_restricted_attributes(self):
        layer = self.layer('MultiPolygon', ['CODIGO_CLC:string', 'USO_SUELO:string', 'CLC_NAC:string'], [
            ('MULTIPOLYGON (((0 0,10 0,10 10,0 10,0 0),(2 2,8 2,8 8,2 8,2 2)),'
             '((20 0,30 0,30 10,20 10,20 0)))', ['211', 'Tierras de labor', '21100']),
        ])
        rows = vector_lines(layer, QgsPointXY(25, 4), 0.2)
        self.assertEqual(rows, ['CLC 211 · Tierras de labor', 'Código nacional 21100',
                                'Superficie 164 m²'])
        self.assertFalse(vector_lines(layer, QgsPointXY(5, 5), .1))
        self.assertFalse(vector_lines(layer, QgsPointXY(15, 5), .1))

    def test_igme_fields_preserve_code_and_plain_text(self):
        layer = self.layer('Polygon', ['CODIGO:string', 'DENOMINACION:string', 'DESCRIPCION:string'], [
            ('POLYGON ((0 0,1 0,1 1,0 1,0 0))',
             ['011', 'Formación\ncaliza', '<b>Permeabilidad</b> ' + 'alta ' * 20]),
        ])
        rows = vector_lines(layer, QgsPointXY(.2, .4), 0.1)
        self.assertEqual(rows[0], '011 · Formación caliza')
        self.assertTrue(rows[1].startswith('Permeabilidad alta'))
        self.assertTrue(all(len(line) <= 55 and '<' not in line for line in rows))
        self.assertLessEqual(len(rows), 3)

    def test_station_geographic_and_layer_visibility(self):
        point = QgsPointXY(-4.75, 41.6)
        layer = self.layer('Point', ['INDICATIVO:string', 'NOMBRE:string', 'ALTITUD_M:double'], [
            ('POINT (-4.75 41.6)', ['abc', 'Estación de prueba', 0]),
        ], 'EPSG:4326')
        self.assertEqual(vector_lines(layer, point, 0.001), ['abc · Estación de prueba', 'Altitud 0 m'])
        project = QgsProject.instance()
        project.addMapLayer(layer)
        self.addCleanup(project.removeMapLayer, layer.id())
        node = project.layerTreeRoot().findLayer(layer.id())
        node.setItemVisibilityChecked(False)
        self.assertEqual(vector_lines(layer, point, 0.001), [])
        node.setItemVisibilityChecked(True)
        layer.setOpacity(0.)
        self.assertFalse(vector_lines(layer, point, 0.001))
        layer.setOpacity(1.)
        self.assertTrue(vector_lines(layer, point, 0.001))

    def test_hidden_categories_are_not_eligible_even_if_nearer(self):
        layer = self.layer('Point', ['nombre:string'], [
            ('POINT (0 0)', ['oculto']), ('POINT (2 0)', ['visible']),
        ])
        layer.setRenderer(QgsCategorizedSymbolRenderer('nombre', [
            QgsRendererCategory('oculto', QgsMarkerSymbol.createSimple({}), 'A', False),
            QgsRendererCategory('visible', QgsMarkerSymbol.createSimple({}), 'B', True),
        ]))
        self.assertEqual(vector_lines(layer, QgsPointXY(0, 0), 3), ['visible'])
        self.assertEqual(vector_lines(layer, QgsPointXY(0, 0), 1), [])
        layer.setRenderer(QgsNullSymbolRenderer())
        self.assertFalse(vector_lines(layer, QgsPointXY(2, 0), 1))

    def test_rule_based_renderer_and_active_map_scale(self):
        layer = self.layer('Point', ['nombre:string'], [
            ('POINT (0 0)', ['oculto']), ('POINT (2 0)', ['visible']),
        ])
        renderer = QgsRuleBasedRenderer(QgsMarkerSymbol.createSimple({}))
        rule = renderer.rootRule().children()[0]
        rule.setFilterExpression('"nombre" = \'visible\'')
        layer.setRenderer(renderer)
        settings = QgsMapSettings()
        settings.setDestinationCrs(QgsCoordinateReferenceSystem('EPSG:25830'))
        settings.setExtent(QgsRectangle(0, 0, 1000, 1000))
        settings.setLayers([layer])
        from qgis.PyQt.QtCore import QSize
        settings.setOutputSize(QSize(500, 500))
        self.assertEqual(vector_lines(layer, QgsPointXY(0, 0), 4, settings), ['visible'])
        layer.setScaleBasedVisibility(True)
        layer.setMinimumScale(settings.scale() / 2)
        self.assertFalse(vector_lines(layer, QgsPointXY(0, 0), 4, settings))

    def test_study_circle_and_boundary_only_block_map_near_edge_unless_active(self):
        polygon = 'POLYGON ((0 0,10 0,10 10,0 10,0 0))'
        layer = self.layer('Polygon', ['X_UTM:double', 'Y_UTM:double', 'RADIO_M:double'],
                           [(polygon, [350128.2, 4600292.78, 500.0])])
        layer.renderer().setSymbol(QgsFillSymbol.createSimple({
            'style': 'no', 'outline_style': 'solid', 'outline_color': '255,0,0,255',
        }))
        expected = ['Radio 500 m', 'X 350128,2 · Y 4600292,78']
        self.assertEqual(vector_lines(layer, QgsPointXY(5, 5), 1), [])
        self.assertEqual(vector_lines(layer, QgsPointXY(5, 5), 1, active=True), expected)
        self.assertEqual(vector_lines(layer, QgsPointXY(9.9, 5), 1), expected)
        self.assertEqual(vector_lines(layer, QgsPointXY(-.9, 5), 1), expected)
        layer.renderer().setSymbol(QgsFillSymbol.createSimple({
            'color': '255,0,0,0', 'outline_style': 'no',
        }))
        self.assertFalse(vector_lines(layer, QgsPointXY(5, 5), 1, active=True))

    def test_named_catchment_and_unrecognised_fields(self):
        polygon = 'POLYGON ((0 0,10 0,10 10,0 10,0 0))'
        layer = self.layer('Polygon', ['AREA_KM2:double', 'Q_M3S:double', 'T_ANOS:double'],
                           [(polygon, [14.5, 10.36, 100])])
        self.assertEqual(vector_lines(layer, QgsPointXY(5, 5), .1),
                         ['Área 14,5 km²', 'Q 10,36 m³/s · T 100 años'])
        layer = self.layer('Point', ['toponimo:string'], [('POINT (0 0)', ['La Aguilera'])])
        self.assertEqual(vector_lines(layer, QgsPointXY(0, 0), .1), ['La Aguilera'])

    def test_drainage_and_course(self):
        line = 'LINESTRING (0 0,10 10)'
        d8 = self.layer('LineString', ['LINKNO:integer', 'Order:integer', 'Length:double'],
                        [(line, [0, 2, 14.14])])
        self.assertEqual(vector_lines(d8, QgsPointXY(2, 2), 1),
                         ['Tramo 0 · Orden 2', 'Longitud 14,14 m'])
        main = self.layer('LineString', ['TIPO:string', 'L_KM:double', 'Q_M3S:double', 'T_ANOS:double'],
                          [(line, ['Curso principal', 3.56, 12, 3.5])])
        self.assertEqual(vector_lines(main, QgsPointXY(2, 2), 1),
                         ['Curso principal', 'Longitud 3,56 km', 'Q 12 m³/s · T 3,5 años'])

    def test_multipoint_fallback_and_invalid_input(self):
        layer = self.layer('MultiPoint', [], [('MULTIPOINT ((5 0),(5 10))', [])])
        self.assertFalse(vector_lines(layer, QgsPointXY(5, 5), .5))
        self.assertTrue(vector_lines(layer, QgsPointXY(5, 10), .5)[0].startswith('Entidad '))
        self.assertFalse(vector_lines(layer, QgsPointXY(5, 10), float('nan')))
        self.assertFalse(vector_lines(layer, QgsPointXY(5, 10), -1))
        self.assertFalse(vector_lines(None, QgsPointXY(5, 10), 1))
