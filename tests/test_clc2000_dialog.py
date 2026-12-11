tFalse(widget.buffer_check.isChecked())
                widget.clip_button.click()
                basin = controller._layer('basin')
                self.assertTrue(basin.isValid())
                self.assertEqual({f[_CODE] for f in basin.getFeatures()}, {'211', '311'})
                widget.buffer_check.setChecked(True)
                band = controller._layer('buffer')
                self.assertTrue(band.readOnly())
                for feature in band.getFeatures():
                    self.assertLess(feature.geometry().intersection(
                        QgsGeometry.fromRect(QgsRectangle(500000, 4699800, 500150, 4700000))).area(), .01)
                widget.buffer_check.setChecked(False)
                self.assertFalse(controller.project.layerTreeRoot().findLayer(band.id()).isVisible())
                widget.palette_changed.emit('contraste')
                self.assertEqual(len(basin.renderer().categories()), 2)

                widget.edit_button.click()
                self.assertEqual(widget.edit_button.text(), 'Guardar edición')
                first = next(f for f in basin.getFeatures() if f[_CODE] == '211')
                self.assertTrue(basin.changeAttributeValue(first.id(), basin.fields().indexFromName(_CODE), '311'))
                self.assertTrue(basin.getFeature(first.id())[_USE])
                widget.edit_button.click()
                self.assertFalse(basin.isEditable())
                self.assertEqual(widget.table.rowCount(), 1)
                self.assertEqual(widget.table.item(0, 3).text(), '100')

                target = self.folder / f'{method}_CLC2000.shp'
                with patch('caumax_consulta.clc2000_controller.QFileDialog.getSaveFileName',
                           return_value=(str(target), 'Shapefile (*.shp)')):
                    widget.export_button.click()
                exported = QgsVectorLayer(str(target), 'Exportado', 'ogr')
                self.assertTrue(exported.isValid())
                self.assertEqual({f[_CODE] for f in exported.getFeatures()}, {'311'})
                del exported

                fine_shape = replace(basin_shape, cell_width=5, cell_height=5, area_m2=14250,
                                     geometry_wkb=self.wkb((500075, 4699810, 500150, 4700000)))
                fine = replace(analysis, basin=fine_shape)
                old_layer = basin.id()
                self.calculate(dialog, fine)
                self.assertIsNone(controller.project.mapLayer(old_layer))
                self.assertIsNotNone(controller._layer('basin'))
                self.assertEqual(widget.table.item(0, 0).text(), '311')
                self.assertEqual(widget.table.item(0, 3).text(), '100')
                controller.clear()

    def test_both_vector_tables_link_to_the_canvas_in_each_analysis(self):
        canvas, project = self.ui.fixture.canvas, self.ui.fixture.project
        root = project.layerTreeRoot()
        bridge = QgsLayerTreeMapCanvasBridge(root, canvas)
        bridge.setAutoSetupOnFirstLayer(False)
        canvas.setAttribute(Qt.WA_DontShowOnScreen)
        canvas.resize(360, 360)
        canvas.show()
        extent = QgsRectangle(499970, 4699770, 500180, 4700030)
        pan, zoom = QgsMapToolPan(canvas), QgsMapToolZoom(canvas, False)
        canvas.setMapTool(pan)
        lower_left, lower_right, lower_gap, upper_right = (QgsPointXY(*xy) for xy in (
            (500025, 4699850), (500125, 4699850), (500075, 4699850), (500125, 4699950)))

        def pixel(point):
            location = canvas.getCoordinateTransform().transform(point)
            return QPoint(round(location.x()), round(location.y()))

        def click(point, modifiers=Qt.NoModifier):
            QTest.mouseClick(canvas.viewport(), Qt.LeftButton, modifiers, pixel(point))

        def refresh_canvas_layers():
            self.ui.fixture.app.processEvents()
            bridge.setCanvasLayers()
            self.ui.fixture.app.processEvents()

        with patch('caumax_consulta.clc2000_controller.results_directory', return_value=self.folder), \
                patch('caumax_consulta.igme_hydrogeology_controller.results_directory', return_value=self.folder):
            for dialog in self.ui.dialogs:
                with self.subTest(method=dialog.query.source_kind):
                    self.ui._show(dialog)
                    self.ui._select_tab(dialog, 3)
                    canvas.setExtent(extent)
                    basin = replace(dialog.analysis.basin, area_m2=30000,
                                    geometry_wkb=self.wkb((500000, 4699800, 500150, 4700000)))
                    clc = self.calculate(dialog, replace(dialog.analysis, basin=basin))
                    igme = self.publish_hydrogeology(dialog)
                    self.assertTrue(igme.widget.summary_label.isVisible())
                    self.assertIn('\n\n', igme.result.summary)
                    self.assertEqual(igme.widget.summary_label.text(), igme.result.summary.replace('\n\n', '\n'))
    