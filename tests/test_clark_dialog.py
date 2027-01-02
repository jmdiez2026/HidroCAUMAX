import unittest,time
from types import SimpleNamespace
from qgis.core import QgsApplication
from qgis.PyQt.QtWidgets import QMainWindow,QDialog,QTableView,QApplication,QAbstractButton,QLabel
from qgis.PyQt.QtCore import QTimer
from qgis.PyQt.QtTest import QTest
from caumax_consulta.clark_dialog import ClarkDialog
from caumax_consulta.basin_hydrology import basin_fingerprint
from caumax_consulta.native_plugin import NativeCaumaxPlugin
import test_clark_spatial as spatial

class ClarkDialogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QgsApplication.instance() or QgsApplication([],False)

    def _dialog_with_storm(self):
        fixture=spatial.SpatialTests();fixture.setUp();self.addCleanup(fixture.doCleanups)
        a=fixture.a;a.values={'tc_h':1.}
        path=fixture.raster('d8.tif',[[2,4],[1,0]])
        p=fixture.raster('po.tif',[[10,20],[30,40]])
        fp=basin_fingerprint(a)
        state={'basin_fingerprint':fp,'po_source':'internal',
               'po_internal_result':{'status':'ok','mean_mm':25,'source_path':str(p),'valid_fraction':1.},
               'po_internal_info':{'soil_method':'igme'}}
        main=QMainWindow();source=QDialog(main)
        source.analysis=a;source._disposed=False;source._surface_valid=True
        source.basin_hydrology_widget=SimpleNamespace(snapshot=lambda:state)
        source.query=SimpleNamespace(directions_path=str(path))
        source.rational_p0_input=lambda:(fp,'internal',25.)
        blocks=[SimpleNamespace(end_minutes=5.,depth_mm=30.),SimpleNamespace(end_minutes=10.,depth_mm=50.)]
        source.storm_blocks_widget=SimpleNamespace(result=SimpleNamespace(blocks=blocks,inputs=SimpleNamespace(return_period=25.)))
        dialog=ClarkDialog(SimpleNamespace(mainWindow=lambda:main),lambda:[source])
        self.addCleanup(dialog.dispose);self.addCleanup(dialog.close)
        dialog.show();self.app.processEvents()
        return dialog,fixture

    def test_supervised_fire_always_starts_normal(self):
        dialog,_=self._dialog_with_storm()
        state=dialog._dialogs[0].basin_hydrology_widget.snapshot()
        state['po_internal_info']['burn_scenario']={'approved':True}
        dialog.moisture.setCurrentIndex(0)
        dialog._select_basin()
        self.assertIn('posincendio supervisado',dialog._context.po_label)
        self.assertEqual(dialog.moisture.currentData(),1.)
        self.assertEqual(dialog._effective_po(),25.)
        dialog.moisture.setCurrentIndex(2)
        self.assertAlmostEqual(dialog._effective_po(),25.*.4417)
        dialog._select_basin()
        self.assertEqual(dialog.moisture.currentData(),1.)
        self.assertEqual(dialog._effective_po(),25.)

    def test_open_rain_round_trip_replaces_dates_and_keeps_model_settings(self):
        from datetime import datetime
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from unittest.mock import patch
        from qgis.PyQt.QtWidgets import QFileDialog
        from caumax_consulta.clark_xls import export_rain_xls
        try:
            import xlrd, xlwt
        except ImportError:
            self.skipTest('La comprobación del XLS utiliza xlrd y xlwt')
        dialog,_=self._dialog_with_storm()
        self.assertFalse(dialog.open_rain.icon().pixmap(16,16).isNull())
        self.assertEqual(dialog.open_rain.text(),'Abrir pluviograma')
        dialog.moisture.setCurrentIndex(2)
        original=dialog.storm_data()
        def choose(path):
            with patch.object(QFileDialog,'getOpenFileName',return_value=(str(path),'')):
                dialog.open_rain.click()
            deadline=time.monotonic()+10
            while dialog._task is not None and time.monotonic()<deadline:
                QTest.qWait(20)
            self.assertIsNone(dialog._task)
        with TemporaryDirectory() as folder:
            choose('')
            self.assertEqual(dialog.storm_data(),original)
            dest=Path(folder)/'Lluvia 1.xls'
            dest.write_bytes(b'corrupt')
            choose(dest)
            self.assertEqual(dialog.storm_data(),original)
            self.assertIn('No se pudo abrir',dialog.status.text())
            start=datetime(2026,12,20,23,55)
            periods=(300.,600.,720.)
            values=(1.234567890123,0.,8.75)
            export_rain_xls(dest,(start,periods,values))
            choose(dest)
            self.assertEqual(dialog.storm_mode.currentData(),'manual',dialog.status.text())
            self.assertEqual(dialog._instant(),start)
            self.assertEqual(dialog._instant(True),datetime(2026,12,21,0,7))
            self.assertEqual(dialog.storm_data()[:2],(periods,values))
            self.assertEqual(dialog.count.currentText(),'3')
            self.assertEqual(dialog.minutes.currentText(),'5')
            self.assertEqual(dialog.moisture.currentIndex(),2)
            self.assertEqual(dialog.iso.value(),3)
            self.assertEqual(dialog.rain_table.item(3,0).text(),'21/12/2026 00:07')
            self.assertTrue(dialog.rain_table.isEnabled())
            self.assertIsNone(dialog._result)
            dialog.storm_mode.setCurrentIndex(dialog.storm_mode.findData('synthetic'))
            self.assertEqual(dialog.storm_data(),original)

    def test_open_scs_pluviogram_keeps_event_start_and_exact_intervals(self):
        from datetime import datetime
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from unittest.mock import patch
        from qgis.PyQt.QtCore import QDate
        from qgis.PyQt.QtWidgets import QFileDialog
        from caumax_consulta.storm_rain_export import save_for_modclark

        dialog,_=self._dialog_with_storm()
        dialog.start.setDate(QDate(2026,12,31))
        dialog.start_time.setCurrentIndex(23*60+54)
        dialog.moisture.setCurrentIndex(2)
        minutes=(0.5, 6.9374594175, 12.5)
        depths=(0., 10.1234567890123, 5.)
        with TemporaryDirectory() as folder:
            filename=Path(folder)/'Lluvia SCS'
            with patch.object(QFileDialog,'getSaveFileName',return_value=(str(filename),'')):
                destination=save_for_modclark(dialog,minutes,depths)
            self.assertEqual(destination, filename.with_suffix('.csv'))
            with patch.object(QFileDialog,'getOpenFileName',return_value=(str(destination),'')) as choose:
                dialog.open_rain.click()
            self.assertIn('*.xls *.csv',choose.call_args.args[3])
            deadline=time.monotonic()+10
            while dialog._task is not None and time.monotonic()<deadline:
                QTest.qWait(20)
            self.assertIsNone(dialog._task)
        self.assertEqual(dialog._instant(),datetime(2026,12,31,23,54))
        self.assertEqual(dialog.storm_mode.currentData(),'manual')
        self.assertEqual(dialog.storm_data()[:2],(tuple(minute*60 for minute in minutes),depths))
        self.assertEqual(dialog.moisture.currentIndex(),2)
        self.assertEqual(dialog._instant(True),datetime(2027,1,1,0,7))
        self.assertIn('Pluviograma abierto',dialog.status.text())

    def test_save_rain_before_calculating_both_modes(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from unittest.mock import patch
        from qgis.PyQt.QtWidgets import QFileDialog, QMessageBox
        try:
            import xlrd, xlwt
        except ImportError:
            self.skipTest('La comprobación binaria utiliza xlrd y xlwt')
        dialog,_=self._dialog_with_storm()
        self.assertFalse(dialog.save_rain.icon().pixmap(16,16).isNull())
        with TemporaryDirectory() as folder:
            for mode in ('synthetic','manual'):
                if mode=='manual':
                    dialog.storm_mode.setCurrentIndex(dialog.storm_mode.findData(mode))
                    dialog.rain_table.clear_rain()
                    with patch.object(QMessageBox,'warning') as warning:
                        dialog.save_rain.click()
                        warning.assert_called_once()
                    dialog.rain_table.set_schedule(True,(300.,600.),dialog._instant(),['0','1,25'])
                dest=Path(folder)/mode
                with patch.object(QFileDialog,'getSaveFileName',return_value=(str(dest),'')):
                    dialog.save_rain.click()
                deadline=time.monotonic()+10
                while dialog._task is not None and time.monotonic()<deadline:
                    QTest.qWait(20)
                self.assertIsNone(dialog._result)
                self.assertTrue(dest.with_suffix('.xls').exists(),dialog.status.text())
                book=xlrd.open_workbook(str(dest.with_suffix('.xls')))
                self.assertEqual(book.sheet_names(),['Pluviograma'])
                sheet=book.sheet_by_index(0)
                self.assertEqual((sheet.nrows,sheet.ncols),(4,2))
                self.assertEqual(sheet.row_values(0),['Fecha y hora','Precipitación (mm)'])
                self.assertEqual(sheet.col_values(1)[1:],['',0.,1.25] if mode=='manual' else ['',30.,50.])
                for i in range(3):
                    date=xlrd.xldate_as_datetime(sheet.cell_value(i+1,0),book.datemode)
                    self.assertEqual(date.strftime('%d/%m/%Y %H:%M'),dialog.rain_table.item(i,0).text())

    def test_antecedent_moisture_scales_each_cell_once(self):
        import numpy as np
        from pathlib import Path
        dialog,_=self._dialog_with_storm()
        self.assertEqual(dialog.moisture.currentData(),1.)
        self.assertTrue(dialog.applied_po.isReadOnly())
        original=Path(dialog._context.po_path).read_bytes()
        dialog.po_threshold.setValue(34.12)
        for index,factor,shown in [(2,.4417,'15,07'),(0,2.4191,'82,54'),(1,1.,'34,12')]:
            dialog.moisture.setCurrentIndex(index)
            self.assertIsNone(dialog._result)
            self.assertEqual(dialog.applied_po.text(),shown+' mm')
            self.assertEqual(dialog.po_threshold.value(),34.12)
            dialog.suggest_end()
            dialog.calculate()
            deadline=time.monotonic()+10
            while dialog._task is not None and time.monotonic()<deadline:
                QTest.qWait(20)
            self.assertIsNotNone(dialog._result,dialog.status.text())
            methods=dialog._result['methods']
            self.assertAlmostEqual(methods['clark']['po_mean_mm'],34.12*factor)
            self.assertAlmostEqual(methods['modclark_ki']['po_mean_mm'],25.*factor,places=5)
            np.testing.assert_allclose(dialog._grid.po,np.array([[10.,20.],[30.,40.]])*factor,rtol=1e-6)
            self.assertEqual(Path(dialog._context.po_path).read_bytes(),original)
            self.assertEqual(dialog._result['po_factor'],factor)

    def test_data_results_divider_highlights_and_drags_in_both_directions(self):
        from qgis.PyQt.QtCore import QEvent,QPoint,QPointF,Qt
        from qgis.PyQt.QtGui import QMouseEvent
        dialog,_=self._dialog_with_storm()
        splitter=dialog.input_splitter
        handle=splitter.handle(1)
        self.assertGreaterEqual(handle.height(),16)
        self.assertEqual(handle.cursor().shape(),Qt.SplitVCursor)
        self.assertIn('arriba',handle.toolTip())
        QApplication.sendEvent(handle,QEvent(QEvent.Leave))
        idle=handle.grab().toImage()
        QApplication.sendEvent(handle,QEvent(QEvent.Enter))
        hover=handle.grab().toImage()
        self.assertNotEqual(hover,idle)
        initial=splitter.sizes()
        for delta,x in ((-40,handle.width()//2),(40,30)):
            start=QPoint(x,handle.height()//2)
            before=splitter.sizes()
            QTest.mousePress(handle,Qt.LeftButton,pos=start)
            self.assertNotEqual(handle.grab().toImage(),hover)
            end=start+QPoint(0,delta)
            move=QMouseEvent(QEvent.MouseMove,QPointF(end),QPointF(handle.mapToGlobal(end)),
                             Qt.NoButton,Qt.LeftButton,Qt.NoModifier)
            QApplication.sendEvent(handle,move)
            QTest.mouseRelease(handle,Qt.LeftButton,pos=start)
            after=splitter.sizes()
            self.assertEqual(after[0]-before[0],delta)
            self.assertEqual(after[1]-before[1],-delta)
        self.assertEqual(splitter.sizes(),initial)
        QApplication.sendEvent(handle,QEvent(QEvent.Leave))
        self.assertEqual(handle.grab().toImage(),idle)

    def test_event_summary_uses_computed_totals(self):
        from caumax_consulta.clark_dialog import _event_summary
        result={'rain':[110.,104.74],'methods':{'modclark_ki':{'excess_mm':[1.,26.29],'peak_m3s':134.189}}}
        self.assertEqual(_event_summary(result),'Precipitación = 214,74 mm · Escorrentía = 27,29 mm · Qp = 134,19 m³/s')
        result['methods']['clark']={'excess_mm':[2.,21.321],'peak_m3s':75.}
        text=_event_summary(result)
        self.assertEqual(text.count('Precipitación'),1)
        self.assertIn('Clark (discreto) · Escorrentía = 23,32 mm · Qp = 75,00 m³/s',text)
        self.assertIn('ModClark (distribuido) · Escorrentía = 27,29 mm · Qp = 134,19 m³/s',text)

    def test_project_controls_in_top_bar(self):
        dialog,_=self._dialog_with_storm()
        bar=dialog.layout().itemAt(0).layout()
        actions=[bar.itemAt(i).widget() for i in range(bar.count()) if isinstance(bar.itemAt(i).widget(),QAbstractButton)]
        self.assertEqual(actions,[dialog.refresh_button,dialog.open_project_button,dialog.save_project_button,dialog.close_button])
        self.assertEqual([b.text() for b in actions],['Actualizar','Abrir','Guardar','Cerrar'])
        self.assertTrue(all(not b.icon().isNull() for b in actions))
        self.assertFalse(any('No incluye caudal base' in label.text() for label in dialog.findChildren(QLabel)))
        self.assertNotIn('Exportar ZIP',[b.text() for b in dialog.findChildren(QAbstractButton)])
        dialog.close_button.click()
        self.assertFalse(dialog.isVisible())

    def test_auto_recalculation_requires_first_run_and_coalesces_edits(self):
        from unittest.mock import patch
        dialog,_=self._dialog_with_storm()
        self.assertEqual(dialog.run.height(),round(round(dialog.run.sizeHint().height()*.95)*.90))
        self.assertEqual(dialog.export.height(),round(dialog.export.sizeHint().height()*.90))
        self.assertEqual(dialog.run.height(),dialog.event_summary.minimumHeight())
        self.assertEqual(dialog.auto_recalculate.text(),'Recálculo automático')
        self.assertGreater(dialog.auto_recalculate.x(),dialog.run.geometry().right())
        self.assertTrue(dialog.auto_recalculate.isChecked())
        dialog.c.stepUp()
        self.assertFalse(dialog._recalc_timer.isActive())
        self.assertIsNone(dialog._result)
        def wait_for_result():
            deadline=time.monotonic()+10
            while (dialog._recalc_timer.isActive() or dialog._task is not None) and time.monotonic()<deadline:
                QTest.qWait(20)
            self.assertIsNotNone(dialog._result,dialog.status.text())
            self.assertFalse(dialog._recalc_timer.isActive())
        dialog.run.click()
        wait_for_result()
        with patch.object(dialog,'calculate',wraps=dialog.calculate) as automatic:
            dialog.axis_minutes.setValue(8)
            dialog.rain_cumulative.click()
            self.assertFalse(dialog._recalc_timer.isActive())
            dialog.tc.setValue(2.)
            dialog.c.setValue(.5)
            dialog.po_threshold.setValue(33.)
            self.assertIsNone(dialog._result)
            self.assertTrue(dialog._recalc_timer.isActive())
            wait_for_result()
            self.assertEqual(automatic.call_count,1)
            self.assertEqual(dialog._result['po_mean_mm'],33.)
            self.assertEqual(dialog._result['r_h'],1.)
            dialog.storm_mode.setCurrentIndex(1)
            dialog.end_time.setCurrentIndex(10)
            dialog.rain_table.paste_text('12,3\n48')
            wait_for_result()
            self.assertEqual(automatic.call_count,2)
            self.assertAlmostEqual(dialog._result['rain'].sum(),60.3)
            dialog.c.stepUp()
            dialog.auto_recalculate.click()
            self.assertFalse(dialog._recalc_timer.isActive())
            self.assertIsNone(dialog._result)
            dialog.auto_recalculate.click()
            self.assertTrue(dialog._recalc_timer.isActive())
            dialog.close()
            self.assertFalse(dialog._recalc_timer.isActive())

    def test_select_context_and_run_both_methods(self):
        dialog,fixture=self._dialog_with_storm()
        self.assertFalse(hasattr(dialog,'source_summary'));self.assertTrue(dialog.modclark.isChecked())
        self.assertFalse(hasattr(dialog,'clark_d8'))
        methods=dialog.model_box.layout().itemAtPosition(0,0).layout()
        self.assertEqual([methods.itemAt(i).widget().text() for i in (0,1)],['Clark (discreto)','ModClark (distribuido)'])
        self.assertTrue(dialog.po_threshold.isVisible())
        self.assertGreaterEqual(dialog.po_threshold.minimumWidth(),100)
        self.assertEqual(dialog.model_box.title(),'Configuración del modelo')
        self.assertEqual(dialog.storm_box.title(),'Pluviograma de cálculo')
        self.assertEqual(dialog.inputs.layout().count(),2)
        self.assertEqual(dialog.storm_layout.count(),2)
        summary=dialog.storm_summary.text()
        for value in ('T=25 años','2 bloques','80,00 mm','0,17 h','I máx.'):
            self.assertEqual(summary.count(value),1,summary)
        self.assertNotIn('intervalos',summary)
        self.assertTrue(dialog.period_note.isHidden())
        self.assertAlmostEqual(dialog.c.value(),.213)
        self.assertEqual(dialog.po_threshold.decimals(),2)
        self.assertAlmostEqual(dialog.po_threshold.value(),25.)
        self.assertEqual(dialog.po_threshold.suffix(),' mm')
        self.assertEqual(dialog.po_threshold.text(),'25,00 mm')
        self.assertEqual(dialog.c.text(),"0,213")
        self.assertTrue(dialog.r.isReadOnly())
        self.assertEqual(dialog.recession.value(),5)
        self.assertEqual(dialog.recession.singleStep(),1)
        self.assertFalse(hasattr(dialog,'fill_missing'))
        self.assertEqual(dialog.area_amplitude.value(),5)
        self.assertTrue(dialog.time_area_plot.histogram)
        self.assertEqual(dialog.dt.text(),'1 min')
        self.assertEqual(dialog._step_seconds(),60.)
        self.assertEqual(dialog.iso.value(),2)
        labels={w.buddy():w.text() for w in dialog.model_box.findChildren(QLabel) if w.buddy()}
        self.assertEqual(labels[dialog.dt],'Intervalo de cómputo (Δt)')
        self.assertEqual(labels[dialog.iso],'Nº de isocronas')
        self.assertEqual((dialog._simulation_end()-dialog._instant()).total_seconds(),8040)
        rain=dialog.storm_data()
        dialog.recession.stepUp()
        self.assertEqual((dialog._simulation_end()-dialog._instant()).total_seconds(),8820)
        self.assertEqual(dialog.storm_data(),rain)
        dialog.recession_mode.setCurrentIndex(1)
        self.assertTrue(dialog.sim_end.isEnabled())
        self.assertFalse(dialog.recession.isEnabled())
        dialog.recession_mode.setCurrentIndex(0)
        dialog.recession.stepDown()
        storage=next(label for label in dialog.model_box.findChildren(QLabel) if label.buddy() is dialog.r)
        self.assertEqual(storage.text(),'Parámetro de Almacenamiento K = C · Tc')
        self.assertIn('parámetro de almacenamiento',dialog.r.toolTip())
        self.assertIn('K = C · Tc',dialog.r.toolTip())
        self.assertEqual(dialog.tc.mapTo(dialog,dialog.tc.rect().center()).y(),
                         dialog.r.mapTo(dialog,dialog.r.rect().center()).y())
        for control in (dialog.tc,dialog.c,dialog.r):
            self.assertEqual(control.decimals(),3)
            self.assertIn(',',control.text())
        from qgis.PyQt.QtCore import Qt
        self.assertEqual(dialog.rain_table.horizontalHeaderItem(0).text(),'Fecha y hora')
        self.assertEqual(dialog.rain_table.item(1,1).textAlignment(),Qt.AlignCenter)
        self.assertEqual(dialog.rain_table.horizontalHeaderItem(1).text(),'Precipitación (mm)')
        self.assertEqual(dialog.rain_table.rowCount(),3)
        self.assertEqual(dialog.rain_table.verticalHeaderItem(0).text(),'0')
        self.assertEqual(dialog.rain_table.item(0,0).text(),dialog.start.dateTime().toString('dd/MM/yyyy HH:mm'))
        self.assertEqual(dialog.rain_table.item(0,1).text(),'')
        for column in (0,1):
            self.assertFalse(dialog.rain_table.item(0,column).flags() & Qt.ItemIsEditable)
            self.assertEqual(dialog.rain_table.item(0,column).background().color().name(),'#e3e3e3')
        delegate=dialog.rain_table.itemDelegateForColumn(1)
        locale=dialog.c.locale()
        self.assertEqual(delegate.displayText(dialog.rain_table.item(1,1).text(),locale),'30,00')
        self.assertEqual(delegate.displayText('10,236707',locale),'10,24')
        self.assertEqual(delegate.displayText('incorrecto',locale),'incorrecto')
        initial=dialog.start.dateTime()
        original_rain=dialog.storm_data()
        shifted=initial.addSecs(7200)
        dialog.start_time.setCurrentIndex(120)
        self.assertEqual(dialog.rain_table.item(0,0).text(),shifted.toString('dd/MM/yyyy HH:mm'))
        self.assertEqual(dialog.rain_table.item(1,0).text(),shifted.addSecs(300).toString('dd/MM/yyyy HH:mm'))
        self.assertEqual(dialog.storm_data(),original_rain)
        dialog.start_time.setCurrentIndex(0)
        self.assertAlmostEqual(dialog.r.value(),.213)
        dialog.c.stepUp()
        self.assertAlmostEqual(dialog.c.value(),.263)
        self.assertAlmostEqual(dialog.r.value(),.263)
        dialog.tc.setValue(2.)
        self.assertAlmostEqual(dialog.r.value(),.526)
        dialog.c.setValue(.371);dialog.tc.setValue(.1234)
        self.assertAlmostEqual(dialog.tc.value(),.123)
        self.assertAlmostEqual(dialog._storage_hours(),.045633,places=10)
        self.assertAlmostEqual(dialog.r.value(),.046,places=6)
        self.assertEqual(dialog.r.text(),'0,046 h')
        self.assertEqual(dialog.dt.decimals(),2)
        dialog.tc.setValue(1.);dialog.c.setValue(.5)
        self.assertTrue(dialog.modclark.isChecked())
        self.assertFalse(hasattr(dialog,'modclark_ki'))
        from dataclasses import replace
        original=dialog._context
        dialog._context=replace(original,po_mean=25.004321)
        dialog._restore_po()
        self.assertEqual(dialog.po_threshold.value(),25.)
        self.assertEqual(dialog._effective_po(),25.004321)
        dialog.po_threshold.setValue(32.5)
        self.assertEqual(dialog._effective_po(),32.5)
        self.assertFalse(hasattr(dialog,'restore_po'))
        dialog._restore_po()
        self.assertEqual(dialog._effective_po(),25.004321)
        self.assertFalse(dialog._po_edited)
        dialog._context=original
        dialog._restore_po()
        dialog.po_threshold.setValue(32.5);dialog.suggest_end();dialog.calculate()
        deadline=time.monotonic()+10
        while dialog._task is not None and time.monotonic()<deadline:
            QTest.qWait(20)
        self.assertIsNone(dialog._task)
        self.assertIsNotNone(dialog._result,dialog.status.text())
        self.assertEqual(set(dialog._result['methods']),{'clark','modclark_ki'})
        self.assertAlmostEqual(dialog._result['po_mean_mm'],32.5)
        self.assertAlmostEqual(dialog._result['methods']['clark']['po_mean_mm'],32.5)
        self.assertAlmostEqual(dialog._result['methods']['modclark_ki']['po_mean_mm'],25.)
        self.assertTrue(dialog.export.isEnabled())
        self.assertEqual(dialog.run.text(),'Calcular')
        self.assertEqual(dialog.save_project_button.text(),'Guardar')
        self.assertFalse(hasattr(dialog,'cancel'))
        self.assertTrue(dialog.save_project_button.isEnabled())
        self.assertNotIn('Exportar ZIP',[b.text() for b in dialog.findChildren(QAbstractButton)])
        dialog.tabs.setCurrentWidget(dialog.area_page);self.app.processEvents()
        self.assertTrue(dialog.map_button.isEnabled())
        self.assertTrue(dialog.map_button.isVisible())
        self.assertTrue(dialog.travel_button.isEnabled())
        self.assertTrue(dialog.travel_button.isVisible())
        self.assertIs(dialog.map_button.parent(),dialog.area_page)
        saved_result,saved_grid=dialog._result,dialog._grid
        dialog._result={'methods':{'clark':{}}};dialog._grid=None;dialog._update_spatial_buttons()
        self.assertTrue(dialog.map_button.isVisible())
        self.assertFalse(dialog.travel_button.isVisible())
        dialog._result={'methods':{'modclark_ki':{}}};dialog._grid=object();dialog._update_spatial_buttons()
        self.assertFalse(dialog.map_button.isVisible())
        self.assertTrue(dialog.travel_button.isVisible())
        dialog._result,dialog._grid=saved_result,saved_grid;dialog._update_spatial_buttons()
        self.assertEqual(len(dialog._result['methods']),2)
        self.assertEqual(dialog.tabs.tabText(2),'Resumen')
        summary=dialog.event_summary
        self.assertTrue(summary.isVisible())
        self.assertGreater(summary.x(),dialog.run.geometry().right())
        self.assertLess(summary.geometry().right(),dialog.auto_recalculate.x())
        self.assertTrue(summary.geometry().contains(summary.x(),dialog.run.geometry().center().y()))
        self.assertTrue(dialog.status.isHidden())
        lines=summary.text().replace('\u00a0',' ').splitlines()
        self.assertEqual(lines[0],'Precipitación = 80,00 mm')
        self.assertEqual(len(lines),3)
        self.assertTrue(all('Escorrentía = ' in line and 'Qp = ' in line for line in lines[1:]))
        self.assertNotIn('coincidente con D8',summary.text()+dialog.tabs.tabToolTip(2))
        self.assertEqual([dialog.model.headerData(i,Qt.Horizontal) for i in range(6)],['Intervalo','Precipitación (mm)','Clark-Escorrentía (mm)','Clark-Caudal (m³/s)','ModClark-Escorrentía (mm)','ModClark-Caudal (m³/s)'])
        self.assertEqual(dialog.table.selectionBehavior(),QTableView.SelectItems)
        self.assertEqual(dialog.table.selectionMode(),QTableView.ExtendedSelection)
        model=dialog.model
        self.assertEqual(model.rowCount(),len(dialog._result['rain'])+1)
        self.assertEqual(model.headerData(0,Qt.Vertical),'Origen')
        self.assertEqual(model.headerData(1,Qt.Vertical),1)
        def series(row,col):return model.data(model.index(row,col))
        self.assertEqual(series(0,0),dialog._result['event'].start.strftime('%d/%m/%Y %H:%M'))
        self.assertEqual(series(0,0),series(1,0))
        self.assertTrue(series(0,0).endswith('00:00'))
        self.assertTrue(series(2,0).endswith('00:01'))
        self.assertEqual([series(0,j) for j in (3,5)],['0','0'])
        self.assertEqual(series(1,1),'6')
        self.assertEqual(dialog._result['event'].step_seconds,60.)
        self.assertAlmostEqual(dialog._result['rain'].sum(),80.)
        self.assertEqual(dialog.iso.value(),2)
        self.assertEqual(dialog.plot.selected,0)
        for col,method in ((3,'clark'),(5,'modclark_ki')):
            values=dialog._result['methods'][method]
            self.assertEqual([model.cell(i+1,col) for i in range(len(values['q']))],list(values['q']))
            if values['peak_seconds'] is not None:
                self.assertEqual(values['peak_seconds'],int(values['q'].argmax())*dialog._result['event'].step_seconds)
        dialog.animation.frameChanged.emit(0)
        self.assertEqual(dialog.table.currentIndex().row(),1)
        self.assertEqual(dialog.plot.selected,1)
        from qgis.PyQt.QtCore import QPoint
        dialog.tabs.setCurrentWidget(dialog.table);self.app.processEvents()
        header=dialog.table.horizontalHeader()
        x1=header.sectionViewportPosition(1)+header.sectionSize(1)//2
        x2=header.sectionViewportPosition(2)+header.sectionSize(2)//2
        QTest.mouseClick(header.viewport(),Qt.LeftButton,pos=QPoint(x1,header.height()//2))
        self.assertEqual({index.column() for index in dialog.table.selectionModel().selectedIndexes()},{1})
        QTest.mouseClick(header.viewport(),Qt.LeftButton,Qt.AltModifier,pos=QPoint(x2,header.height()//2))
        self.assertEqual({index.column() for index in dialog.table.selectionModel().selectedIndexes()},{1,2})
        dialog.table.setFocus();QTest.keyClick(dialog.table,Qt.Key_C,Qt.ControlModifier)
        self.assertIn('Precipitación (mm)',QApplication.clipboard().text())
        self.assertTrue(QApplication.clipboard().text().startswith('Precipitación (mm)\tClark-Escorrentía (mm)\n—\t—\n6\t'))
        dialog.tabs.setCurrentIndex(0);self.app.processEvents()
        upper,middle,lower=dialog.plot._plot_rects()
        QTest.mouseClick(dialog.plot,Qt.LeftButton,pos=QPoint(int(upper.left()+upper.width()*.5),int(upper.center().y())))
        self.assertIn('Precipitación:',dialog.plot.toolTip())
        self.assertIn('Clark (discreto) · Escorrentía:',dialog.plot.toolTip())
        self.assertIn('ModClark (distribuido) · Escorrentía:',dialog.plot.toolTip())
        self.assertIn('Intervalo:',dialog.plot.toolTip())
        QTest.mouseClick(dialog.plot,Qt.LeftButton,pos=QPoint(int(lower.left()+lower.width()*.5),int(lower.center().y())))
        self.assertIn('Clark (discreto):',dialog.plot.toolTip())
        self.assertIn('ModClark (distribuido):',dialog.plot.toolTip())
        self.assertIn('m³/s',dialog.plot.toolTip())
        result=dialog._result
        input_before=dialog.storm_data()
        self.assertFalse(dialog.rain_cumulative.isChecked())
        self.assertEqual(dialog.rain_preview.minimumHeight(),211)
        self.assertEqual(dialog.rain_preview.maximumHeight(),257)
        self.assertEqual(dialog.input_splitter.count(),2)
        self.assertFalse(dialog.input_splitter.childrenCollapsible())
        self.assertGreaterEqual(dialog.rain_preview.height(),211)
        dialog.rain_cumulative.click();self.app.processEvents()
        self.assertTrue(dialog.rain_preview.show_cumulative)
        self.assertEqual(dialog.rain_preview.cumulative,(30.,80.))
        self.assertEqual(dialog.storm_data(),input_before)
        self.assertIs(dialog._result,result)
        dialog.rain_table.setCurrentCell(2,1)
        self.assertEqual(dialog.rain_preview.selected,1)
        rect=dialog.rain_preview._plot_rect()
        from qgis.PyQt.QtCore import QPoint,Qt
        QTest.mouseClick(dialog.rain_preview,Qt.LeftButton,pos=QPoint(int(rect.left()+rect.width()*.25),int(rect.center().y())))
        self.assertEqual(dialog.rain_table.currentRow(),1)
        self.assertIn('30,000 mm',dialog.rain_preview.toolTip())
        self.assertIn('acumulado',dialog.rain_preview.toolTip())
        self.assertFalse(dialog.rain_preview.grab().isNull())
        dialog.rain_cumulative.click()
        self.assertFalse(dialog.rain_preview.show_cumulative)
        self.assertIs(dialog._result,result)
        dialog.tabs.setCurrentWidget(dialog.area_page);self.app.processEvents()
        dialog.area_amplitude.setValue(20)
        self.assertEqual(dialog.area_amplitude.text(),'20 min')
        dialog.area_mode.setCurrentIndex(1)
        self.assertEqual(dialog.area_model.rowCount(),6)
        self.assertFalse(dialog.time_area_plot.grab().isNull())
        self.assertEqual(dialog.area_amplitude.decimals(),0)
        self.assertEqual(dialog.export.text(),'Exportar XLS')
        self.assertIn('#218c45',dialog.export.styleSheet())
        legend_method,legend_rect=dialog.time_area_plot._legend_rects()[0]
        self.assertTrue(dialog.time_area_plot.visible[legend_method])
        from qgis.PyQt.QtCore import QPoint,Qt
        QTest.mouseClick(dialog.time_area_plot,Qt.LeftButton,pos=QPoint(int(legend_rect.center().x()),int(legend_rect.center().y())))
        self.assertFalse(dialog.time_area_plot.visible[legend_method])
        QTest.mouseClick(dialog.time_area_plot,Qt.LeftButton,pos=QPoint(int(legend_rect.center().x()),int(legend_rect.center().y())))
        self.assertTrue(dialog.time_area_plot.visible[legend_method])
        dialog.plot.rowHovered.emit(3)
        self.assertEqual(dialog.table.currentIndex().row(),3)
        dialog.time_area_plot.rowHovered.emit(2)
        self.assertEqual(dialog.area_table.currentIndex().row(),2)
        pix=dialog.plot.grab()
        self.assertFalse(pix.isNull())
        self.assertGreater(dialog.model.rowCount(),0)
        from caumax_consulta.clark_output import export_run
        import json
        exported=export_run(fixture.folder,dialog._result,dialog._context,dialog._grid,dialog._storm_label,10)
        for file in ('hidrogramas.csv','resumen.csv','simulacion.json','tiempo_area.csv','isocronas.gpkg','po_malla_d8_mm.tif','nc_equivalente.tif','clark_hec_isocronas_orientativas.gpkg','tiempo_area_intervalos.csv'):
            self.assertTrue((exported/file).is_file(),file)
        meta=json.loads((exported/'simulacion.json').read_text())
        from osgeo import gdal
        import numpy as np
        ki=gdal.Open(str(exported/'ki_modclark_h.tif')).ReadAsArray()
        np.testing.assert_allclose(ki[dialog._grid.mask],result['travel_seconds']*.5/3600)
        from qgis.core import QgsProject
        project=QgsProject.instance()
        before=set(project.mapLayers())
        dialog._folder=exported
        self.assertTrue(dialog.travel_button.isEnabled())
        dialog.load_travel()
        dialog.load_travel()
        added=set(project.mapLayers())-before
        self.addCleanup(project.removeMapLayers,list(added))
        self.assertEqual(len(added),3)
        travel=next(project.mapLayer(i) for i in added if project.mapLayer(i).source().endswith('tiempo_viaje_h.tif'))
        self.assertTrue(project.layerTreeRoot().findLayer(travel.id()).isVisible())
        np.testing.assert_allclose(gdal.Open(travel.source()).ReadAsArray()[dialog._grid.mask],result['travel_seconds']/3600)
        self.assertEqual(travel.renderer().type(),'singlebandpseudocolor')
        from unittest.mock import patch
        before_iso=set(project.mapLayers())
        with patch('qgis.PyQt.QtWidgets.QFileDialog.getExistingDirectory',side_effect=AssertionError('No debe pedir carpeta')), patch.object(dialog,'export_results',side_effect=AssertionError('No debe abrir exportación general')):
            dialog.map_button.click()
        added_iso=set(project.mapLayers())-before_iso
        self.addCleanup(project.removeMapLayers,list(added_iso))
        self.assertTrue(any(project.mapLayer(i).name().startswith('HidroCAUMAX · Isocronas') for i in added_iso))
        anim=dialog.animation
        anim.method.setCurrentIndex(anim.method.findData('modclark_ki'))
        self.assertGreaterEqual(anim.variable.findData('routed_q'),0)
        self.assertIn('Kᵢ',anim.frame_summary.text())
        self.assertIn('inicio',meta['time_convention'])
        self.assertIn('fecha_pico_intervalo_inicio',(exported/'resumen.csv').read_text(encoding='utf-8-sig'))
        self.assertEqual(meta['rainfall_input_mm'],[30.,50.])
        self.assertEqual(meta['po_grid_coverage_pct'],100.)
        self.assertAlmostEqual(meta['C_R_Tc'],.50)
        self.assertEqual(meta['K_h'],meta['R_h'])
        self.assertEqual(meta['C_K_Tc'],meta['C_R_Tc'])
        self.assertTrue(summary.isVisible())
        self.assertTrue(dialog.status.isVisible())
        dialog.c.stepUp()
        self.assertIsNone(dialog._result)
        self.assertTrue(summary.isHidden())
        self.assertFalse(summary.text())
        dialog.refresh_context()
        self.assertAlmostEqual(dialog.c.value(),.55)
        self.assertAlmostEqual(dialog.r.value(),.55)
        dialog.storm_mode.setCurrentIndex(1)
        dialog.end_time.setCurrentIndex(5)
        dialog.rain_table.paste_text('10,236707')
        self.assertEqual(dialog.storm_data()[1],(10.236707,))
        self.assertEqual(delegate.displayText(dialog.rain_table.item(1,1).text(),locale),'10,24')
        dialog.rain_table.clear_rain()
        dialog.end_time.setCurrentIndex(15)
        dialog.rain_table.paste_text('2,5\n10\n30');dialog.suggest_end()
        self.assertIsNone(dialog._result)
        self.assertEqual(dialog.storm_data()[1],(2.5,10.,30.))
        dialog.rain_cumulative.setChecked(True)
        self.assertEqual(dialog.rain_preview.cumulative,(2.5,12.5,42.5))
        self.assertTrue(dialog.rain_preview.show_cumulative)
        self.assertEqual(dialog.storm_data()[1],(2.5,10.,30.))
        dialog.rain_table.clear_rain()
        start=dialog.start.dateTime().toPyDateTime()
        from datetime import timedelta
        end=start+timedelta(minutes=5)
        dialog.end_time.setCurrentIndex(5)
        dialog.rain_table.paste_text('Fecha/hora final\tPrecipitación (mm)\n'+end.strftime('%d/%m/%Y %H:%M:%S')+'\t3,2')
        self.assertEqual(dialog.storm_data()[1],(3.2,))
        self.assertEqual(dialog.storm_data()[0],(300.,))
        dialog.rain_table.clear_rain()
        dialog.end_time.setCurrentIndex(20)
        dialog.rain_table.paste_text('0\n2,5\n0\n8')
        self.assertEqual(dialog.rain_preview.cumulative,(0.,2.5,2.5,10.5))
        self.assertFalse(dialog.rain_preview.grab().isNull())
        dialog.rain_table.clear_rain()
        self.assertEqual(dialog.rain_preview.cumulative,())
        self.assertTrue(dialog.rain_cumulative.isChecked())

    def test_rain_preview_ticks_and_exact_interval_boundaries(self):
        from caumax_consulta.clark_rain_table import RainPreview,_depth_ticks
        from qgis.PyQt.QtCore import QPointF
        preview=RainPreview()
        preview.resize(375,211)
        ends=tuple(285.701*60*i/12 for i in range(1,13))
        depths=(3.15,3.77,4.67,6.11,8.87,17.06,49.44,11.56,7.23,5.29,4.17,3.44)
        preview.set_rain(ends,depths)
        rect,hours,rain,total=preview._axes()
        self.assertEqual(hours,(0,1,2,3,4))
        self.assertEqual(_depth_ticks(49.44,10),tuple(range(0,51,5)))
        self.assertGreater(len(rain),5)
        self.assertGreaterEqual(rain[-1],max(depths))
        self.assertFalse(total)
        preview.set_cumulative(True)
        rect,hours,rain,total=preview._axes()
        self.assertTrue(all(isinstance(tick,int) for tick in hours+rain+total))
        self.assertGreaterEqual(total[-1],sum(depths))
        self.assertEqual((preview.ends,preview.depths),(ends,depths))
        self.assertFalse(preview.grab().isNull())
        preview.set_rain((60.,600.),(.1,.4))
        rect,hours,rain,total=preview._axes()
        self.assertEqual(hours,(0,))
        self.assertEqual(rain,(0,1))
        preview._point_at(QPointF(rect.left()+rect.width()*.09,rect.center().y()))
        self.assertEqual(preview.selected,0)
        preview._point_at(QPointF(rect.left()+rect.width()*.11,rect.center().y()))
        self.assertEqual(preview.selected,1)
        preview._point_at(QPointF(rect.left(),rect.bottom()+10))
        self.assertEqual(preview.selected,1)
        self.assertEqual(preview.toolTip(),'')
        preview.set_rain((3600.,100.*3600.),(0.,0.))
        rect,hours,rain,total=preview._axes()
        self.assertGreater(hours[1],1)
        self.assertLessEqual(hours[-1],100)
        self.assertFalse(preview.grab().isNull())

    def test_manual_rain_preview_tracks_edits_hover_and_missing_values(self):
        from qgis.PyQt.QtCore import QEvent,QPoint,Qt
        main=QMainWindow()
        dialog=ClarkDialog(SimpleNamespace(mainWindow=lambda:main),lambda:[])
        self.addCleanup(dialog.dispose);self.addCleanup(dialog.close)
        modes=dialog.storm_mode
        self.assertEqual([(modes.itemText(i),modes.itemData(i)) for i in range(modes.count())],[
            ('Sintético · bloques alternos','synthetic'),
            ('Entrada manual · copiar/pegar','manual'),
        ])
        dialog.storm_mode.setCurrentIndex(1)
        dialog.end_time.setCurrentIndex(60)
        dialog.count.setEditText('3')
        dialog.count.lineEdit().editingFinished.emit()
        table,preview=dialog.rain_table,dialog.rain_preview
        dialog.rain_cumulative.setChecked(True)
        table.item(1,1).setText('1,234567')
        self.assertEqual(preview.depths,(1.234567,None,None))
        self.assertEqual(preview.cumulative,())
        with self.assertRaises(ValueError):dialog.storm_data()
        table.setCurrentCell(2,1)
        table.paste_text('0\n5')
        self.assertEqual(preview.depths,(1.234567,0.,5.))
        self.assertAlmostEqual(preview.cumulative[-1],6.234567)
        self.assertEqual(preview.selected,1)
        table.cellEntered.emit(3,0)
        self.assertEqual(preview.selected,2)
        self.assertEqual(table.currentRow(),2)
        table.leaveEvent(QEvent(QEvent.Leave))
        self.assertEqual(preview.selected,1)
        rect=preview._plot_rect()
        QTest.mouseClick(preview,Qt.LeftButton,pos=QPoint(int(rect.right()-3),int(rect.center().y())))
        self.assertEqual(table.currentRow(),3)
        self.assertTrue(table.item(3,1).isSelected())
        table.item(3,1).setText('incorrecto')
        self.assertEqual(preview.depths,(1.234567,0.,None))
        self.assertEqual(preview.cumulative,())
        with self.assertRaises(ValueError):dialog.storm_data()
        table.item(3,1).setText('7')
        self.assertAlmostEqual(preview.cumulative[-1],8.234567)
        self.assertIn('8,23 mm',dialog.storm_summary.text())

    def test_clock_midnight_and_secondary_ticks(self):
        from datetime import datetime
        from caumax_consulta.clark_plot import _time_ticks,_vertical_scale
        start=datetime(2026,12,20,23,17)
        hours,minor,midnights=_time_ticks(start,7200,8,900)
        self.assertEqual(hours,[0,43*60,103*60])
        self.assertEqual(midnights,(43*60,))
        self.assertEqual(minor,list(range(480,7201,480)))
        hours,minor,midnights=_time_ticks(datetime(2026,12,20),86400,90,1200)
        self.assertEqual(hours,list(range(0,86401,3600)))
        self.assertEqual(midnights,())
        self.assertIn(5400,minor)
        self.assertFalse(set(hours)&set(minor))
        for peak in (0.,.0047,10.,49.44,130.49):
            values,unit,exponent=_vertical_scale(peak,100,10)
            self.assertTrue(all(isinstance(t,int) for t in values))
            self.assertGreaterEqual(values[-1]*unit,peak)
            self.assertEqual(values[0],0)

    def test_ordinate_start_and_tooltip_on_click(self):
        from datetime import datetime
        from unittest.mock import patch
        from qgis.PyQt.QtCore import Qt,QPoint
        from caumax_consulta.clark_plot import HydrographPlot
        plot=HydrographPlot()
        plot.resize(880,318)
        plot.set_result({'event':SimpleNamespace(start=datetime(2026,12,20,23,50),step_seconds=1428.5),
                         'rain':[4.568,8.,0.],
                         'methods':{'modclark_ki':{'excess_mm':[1.239,2.,0.],'q':[1.234,8.678,3.]}}})
        upper,middle,lower=plot._plot_rects()
        with patch('caumax_consulta.clark_plot.QToolTip.showText') as show:
            QTest.mouseClick(plot,Qt.LeftButton,pos=QPoint(round(upper.left()+10),round(upper.center().y())))
            self.assertEqual(show.call_args[0][1],plot.toolTip())
            self.assertIn('20/12/2026 23:50 – 21/12/2026 00:13',plot.toolTip())
            self.assertIn('4,57 mm',plot.toolTip())
            self.assertIn('1,24 mm',plot.toolTip())
            self.assertNotIn('central',plot.toolTip())
            self.assertNotRegex(plot.toolTip(),r'\d\d:\d\d:\d\d')
            QTest.mouseClick(plot,Qt.LeftButton,pos=lower.bottomLeft().toPoint())
            self.assertEqual(plot.selected,0)
            self.assertIn('0,00 m³/s',plot.toolTip())
            QTest.mouseClick(plot,Qt.LeftButton,pos=QPoint(round(lower.left()+lower.width()/3),round(lower.center().y())))
            self.assertEqual(plot.selected,2)
            self.assertIn('8,68 m³/s',plot.toolTip())
            self.assertEqual(show.call_count,3)
            self.assertFalse(plot.grab().isNull())

    def test_hydrograph_rain_and_runoff_rise_from_bottom(self):
        from datetime import datetime
        from caumax_consulta.clark_plot import HydrographPlot,RAIN,RUNOFF
        plot=HydrographPlot()
        plot.resize(850,375)
        plot.set_result({'event':SimpleNamespace(start=datetime(2026,12,20),step_seconds=1800),
                         'rain':[5.,10.,0.],
                         'methods':{'modclark_ki':{'excess_mm':[2.,6.,0.],'q':[0.,1.,0.]}}})
        upper,middle,lower=plot._plot_rects()
        image=plot.grab().toImage()
        scale=image.devicePixelRatio()
        def sample(rect,x,y):
            return image.pixelColor(round((rect.left()+rect.width()*x)*scale),
                                    round((rect.bottom()-rect.height()*y)*scale)).name()
        self.assertEqual(sample(middle,.15,.10),RUNOFF)
        self.assertEqual(sample(upper,.15,.35),RAIN)
        self.assertNotIn(sample(upper,.15,.85),(RAIN,RUNOFF))
        self.assertEqual(sample(middle,.50,.45),RUNOFF)
        self.assertEqual(sample(upper,.50,.73),RAIN)
        for rect in (upper,middle):
            self.assertNotIn(sample(rect,.85,.10),(RAIN,RUNOFF))

    def test_small_runoff_is_visible_and_zero_is_not_invented(self):
        from datetime import datetime
        from qgis.PyQt.QtCore import Qt,QPoint
        from caumax_consulta.clark_plot import HydrographPlot,RUNOFF
        plot=HydrographPlot()
        plot.resize(880,318)
        result={'event':SimpleNamespace(start=datetime(2026,10,19),step_seconds=60),
                'rain':[.16,.16,0.],
                'methods':{'modclark_ki':{'excess_mm':[0.,.00024,0.],'q':[0.,.003,.1]}}}
        plot.set_result(result)
        upper,middle,lower=plot._plot_rects()
        self.assertLess(upper.bottom(),middle.top())
        self.assertLess(middle.bottom(),lower.top())
        point=middle.center().toPoint()
        def middle_color():
            image=plot.grab().toImage()
            return image.pixelColor(point*image.devicePixelRatio()).name()
        self.assertEqual(middle_color(),RUNOFF)
        QTest.mouseClick(plot,Qt.LeftButton,pos=point)
        self.assertEqual(plot.selected,2)
        self.assertIn('0,00024 mm',plot.toolTip())
        result['methods']['modclark_ki']['excess_mm'][1]=0.
        plot.set_result(result)
        self.assertNotEqual(middle_color(),RUNOFF)

    def test_rain_minutes_round_at_midnight_without_changing_copied_intervals(self):
        from datetime import datetime
        from qgis.PyQt.QtCore import Qt
        from caumax_consulta.clark_rain_table import RainTable
        table=RainTable()
        self.addCleanup(table.close)
        start=datetime(2026,12,19,23,59)
        ends=(29.75,30.,61.)
        table.set_schedule(True,ends,start,['1','2','3'])
        self.assertEqual([table.item(i,0).text() for i in range(4)],
                         ['19/12/2026 23:59']*2+['20/12/2026 00:00']*2)
        for row in table.interval_rows():
            self.assertEqual(table.item(row,1).textAlignment(),Qt.AlignCenter)
        table.selectAll()
        QTest.keyClick(table,Qt.Key_C,Qt.ControlModifier)
        table.clear_rain()
        table.paste_text(QApplication.clipboard().text())
        self.assertEqual(table.rain_data(),(ends,(1.,2.,3.)))

    def test_initial_rain_row_is_readonly_and_manually_entered_intervals_stay_aligned(self):
        from qgis.PyQt.QtCore import QDateTime,QDate,QTime,Qt
        from qgis.PyQt.QtWidgets import QApplication
        main=QMainWindow()
        dialog=ClarkDialog(SimpleNamespace(mainWindow=lambda:main),lambda:[])
        self.addCleanup(dialog.dispose);self.addCleanup(dialog.close)
        dialog.storm_mode.setCurrentIndex(1)
        dialog.start.setDate(QDate(2026,12,19))
        dialog.end.setDate(dialog.start.date())
        dialog.end_time.setCurrentIndex(60)
        dialog.tc.setValue(2.)
        table=dialog.rain_table
        self.assertEqual(table.item(0,0).text(),'19/12/2026 00:00')
        self.assertEqual(table.item(0,1).text(),'')
        self.assertEqual(table.rowCount(),13)
        self.assertEqual(dialog.dt.value(),1.)
        self.assertEqual(dialog.iso.value(),12)
        dialog.count.setEditText('4')
        dialog.count.lineEdit().editingFinished.emit()
        self.assertEqual(dialog.minutes.currentText(),'15')
        self.assertEqual(dialog.dt.value(),1.)
        self.assertEqual(dialog.iso.value(),4)
        self.assertEqual(table.rowCount(),5)
        self.assertFalse(table.item(1,0).flags() & Qt.ItemIsEditable)
        table.setCurrentCell(1,0)
        QApplication.clipboard().setText('1,234567\n0\n3,5\n2')
        QTest.keyClick(table,Qt.Key_V,Qt.ControlModifier)
        self.assertEqual(dialog.storm_data()[1],(1.234567,0.,3.5,2.))
        dialog.dt.stepUp()
        self.assertEqual(dialog.dt.value(),2.)
        self.assertEqual(dialog.iso.value(),4)
        self.assertEqual(dialog.storm_data()[0],(900.,1800.,2700.,3600.))
        dialog.rain_preview.rowHovered.emit(1)
        self.assertEqual(table.currentRow(),2)
        table.setCurrentCell(1,1)
        self.assertEqual(dialog.rain_preview.selected,0)
        dialog.start_time.setCurrentIndex(23*60+30)
        with self.assertRaises(ValueError):dialog.storm_data()
        dialog.end.setDate(dialog.start.date().addDays(1))
        dialog.end_time.setCurrentIndex(30)
        self.assertEqual(table.item(0,0).text(),'19/12/2026 23:30')
        self.assertEqual(table.item(4,0).text(),'20/12/2026 00:30')
        self.assertEqual(dialog.storm_data()[1],(1.234567,0.,3.5,2.))
        table.selectAll()
        QTest.keyClick(table,Qt.Key_C,Qt.ControlModifier)
        self.assertNotIn('19/12/2026 23:30',QApplication.clipboard().text())
        QTest.keyClick(table,Qt.Key_Delete)
        self.assertEqual(table.item(1,0).text(),'19/12/2026 23:45')
        table.clear_rain()
        dialog.minutes.setEditText('17')
        dialog.minutes.lineEdit().editingFinished.emit()
        table.paste_text('1\n2\n3\n4')
        self.assertEqual(dialog.storm_data()[0],(1020.,2040.,3060.,3600.))
        with self.assertRaises(ValueError):table.paste_text('1\n2\n3\n4\n5')
        self.assertEqual(dialog.storm_data()[1],(1.,2.,3.,4.))
        table.paste_text('19/12/2026 23:35\t1\n19/12/2026 23:42\t3')
        self.assertEqual(dialog.storm_data()[:2],((300.,720.),(1.,3.)))
        dialog.storm_mode.setCurrentIndex(0)
        dialog.storm_mode.setCurrentIndex(1)
        self.assertEqual(dialog.storm_data()[:2],((300.,720.),(1.,3.)))

    def test_export_xls_asks_for_filename_and_respects_cancellation(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from unittest.mock import patch
        from qgis.PyQt.QtWidgets import QFileDialog,QMessageBox
        dialog,_=self._dialog_with_storm()
        self.assertFalse(dialog.export.isEnabled())
        dialog.calculate()
        deadline=time.monotonic()+10
        while dialog._task is not None and time.monotonic()<deadline:QTest.qWait(20)
        self.assertIsNotNone(dialog._result,dialog.status.text())
        with TemporaryDirectory() as tmp, patch('caumax_consulta.storage_layout.results_directory',return_value=Path(tmp)), \
                patch.object(QFileDialog,'getSaveFileName') as choose, \
                patch('caumax_consulta.clark_xls.export_xls') as writer:
            choose.return_value=('','')
            dialog.export.click()
            writer.assert_not_called()
            self.assertTrue(choose.call_args.args[2].endswith('.xls'))
            destination=Path(tmp)/'Cálculo de prueba.xls'
            destination.write_bytes(b'original')
            choose.return_value=(str(destination.with_suffix('')),'')
            with patch.object(QMessageBox,'question',return_value=QMessageBox.No):
                dialog.export.click()
            writer.assert_not_called()
            self.assertEqual(destination.read_bytes(),b'original')
            writer.return_value=destination
            with patch.object(QMessageBox,'question',return_value=QMessageBox.Yes):
                dialog.export.click()
            deadline=time.monotonic()+10
            while dialog._task is not None and time.monotonic()<deadline:QTest.qWait(20)
            writer.assert_called_once()
            self.assertEqual(writer.call_args.args[0],destination)
            self.assertIs(writer.call_args.args[1],dialog._result)
            self.assertIn(str(destination),dialog.status.text())
            self.assertTrue(dialog.export.isEnabled())
            self.assertTrue(dialog.save_project_button.isEnabled())

    def test_save_calculation_creates_named_zip_in_default_results_folder(self):
        from unittest.mock import patch
        import zipfile
        from pathlib import Path
        fixture=spatial.SpatialTests();fixture.setUp();self.addCleanup(fixture.doCleanups)
        a=fixture.a;a.values={'tc_h':1.}
        direction=fixture.raster('d8.tif',[[2,4],[1,0]])
        p=fixture.raster('po.tif',[[10,20],[30,40]])
        fp=basin_fingerprint(a)
        state={'basin_fingerprint':fp,'po_source':'internal',
            'po_internal_result':{'status':'ok','mean_mm':25.,'source_path':str(p),'valid_fraction':1.},
            'po_internal_info':{'soil_method':'igme'}}
        main=QMainWindow();source=QDialog(main)
        source.analysis=a;source._disposed=False;source._surface_valid=True
        source.basin_hydrology_widget=SimpleNamespace(snapshot=lambda:state)
        source.query=SimpleNamespace(directions_path=str(direction),dem_path='')
        source.rational_p0_input=lambda:(fp,'internal',25.)
        blocks=[SimpleNamespace(end_minutes=5.,depth_mm=30.),SimpleNamespace(end_minutes=10.,depth_mm=50.)]
        source.storm_blocks_widget=SimpleNamespace(result=SimpleNamespace(blocks=blocks,inputs=SimpleNamespace(return_period=25.)))
        dialog=ClarkDialog(SimpleNamespace(mainWindow=lambda:main),lambda:[source])
        self.addCleanup(dialog.dispose);self.addCleanup(dialog.close)
        dialog.show();self.app.processEvents()
        dialog.calculate()
        deadline=time.monotonic()+10
        while dialog._task is not None and time.monotonic()<deadline:QTest.qWait(20)
        self.assertIsNotNone(dialog._result,dialog.status.text())
        destination=Path(fixture.folder)/'aguacero_prueba.zip'
        with patch('caumax_consulta.storage_layout.results_directory',return_value=Path(fixture.folder)), \
             patch('qgis.PyQt.QtWidgets.QFileDialog.getSaveFileName',return_value=(str(destination),'')):
            dialog.save_calculation()
        deadline=time.monotonic()+15
        while dialog._task is not None and time.monotonic()<deadline:QTest.qWait(20)
        self.assertTrue(destination.is_file(),dialog.status.text())
        with zipfile.ZipFile(destination) as archive:
            names=set(archive.namelist())
            self.assertIsNone(archive.testzip())
            self.assertTrue({'tiempo_viaje_h.tif','ki_modclark_h.tif','isocronas.gpkg'}<=names)
        self.assertIn('simulacion.json',names);self.assertIn('hidrogramas.csv',names)
        self.assertIn('resumen.csv',names);self.assertIn('tiempo_area_intervalos.csv',names)

    def test_upper_save_promotes_json_to_a_complete_editable_project(self):
        from unittest.mock import patch
        from qgis.PyQt.QtWidgets import QFileDialog
        from caumax_consulta.session_store import load_session
        from test_session_store import SessionStoreTests
        fx=SessionStoreTests();fx.setUp();self.addCleanup(fx.tearDown)
        from osgeo import gdal
        import numpy as np
        state=fx.dual_po_fixture()
        for kind,clip in state['hydrology_clips'].items():
            depth={'po':15.25,'pd':90.,'po500':18.22}[kind]
            for key in ('path','source_path'):
                fx.raster(clip[key],np.full((5,5),depth),gdal.GDT_Float64,-9999.)
        fx.save(state=state)
        main=QMainWindow()
        dialog=ClarkDialog(SimpleNamespace(mainWindow=lambda:main),lambda:[])
        self.addCleanup(dialog.dispose);self.addCleanup(dialog.close)
        dialog.show();self.app.processEvents()
        dialog.load_saved_project(fx.path)
        self.assertEqual(dialog.po_threshold.value(),18.22)
        self.assertIsNone(dialog.save_project_button.menu())
        before=fx.path.read_bytes()
        dialog.po_threshold.setValue(42.)
        dialog.auto_recalculate.setChecked(False)
        dest=fx.folder/'otra.hidrocuenca'
        def wait():
            deadline=time.monotonic()+15
            while dialog._task is not None and time.monotonic()<deadline:QTest.qWait(20)
            self.assertIsNone(dialog._task)
        with patch.object(QFileDialog,'getSaveFileName',return_value=(str(dest),'')), \
                patch('caumax_consulta.portable_project.results_directory',return_value=fx.folder):
            dialog.save_project_button.click()
            wait()
            self.assertTrue(dest.exists(),dialog.status.text())
            self.assertEqual(fx.path.read_bytes(),before)
            copied=load_session(dest)
            self.assertEqual(copied.smoothing_state['basin_hydrology']['po_miteco_result']['mean_mm'],18.22)
            dialog.po_threshold.setValue(11.)
            dialog.auto_recalculate.setChecked(True)
            dialog.load_saved_project(dest)
            wait()
        self.assertEqual(dialog.po_threshold.value(),42.)
        self.assertFalse(dialog.auto_recalculate.isChecked())

    def test_compact_interval_and_time_controls_and_preview_header(self):
        dialog,_=self._dialog_with_storm()
        dialog.storm_mode.setCurrentIndex(1)
        dialog.rain_table.paste_text('12\n6\n3')
        dialog.resize(950,860)
        self.app.processEvents()
        labels={w.buddy():w for w in dialog.model_box.findChildren(QLabel) if w.buddy()}
        for field in (dialog.count,dialog.minutes):
            self.assertLess(labels[field].geometry().right(),field.x())
            self.assertAlmostEqual(labels[field].geometry().center().y(),field.geometry().center().y(),delta=2)
        self.assertEqual(labels[dialog.iso].text(),'Nº de isocronas')
        self.assertEqual(labels[dialog.sim_end].text(),'Fin simlación')
        self.assertEqual(labels[dialog.count].text(),'Nº de intervalos')
        self.assertEqual(dialog.count.x(),dialog.iso.x())
        self.assertGreater(labels[dialog.count].x(),dialog.end.geometry().right())
        self.assertGreater(labels[dialog.iso].x(),dialog.end_time.geometry().right())
        self.assertAlmostEqual(dialog.count.geometry().center().y(),dialog.end.geometry().center().y(),delta=2)
        self.assertAlmostEqual(dialog.iso.geometry().center().y(),dialog.end_time.geometry().center().y(),delta=2)
        fields=(dialog.dt,dialog.recession_mode,dialog.recession,dialog.sim_end)
        for field in fields:
            self.assertAlmostEqual(field.geometry().center().y(),dialog.dt.geometry().center().y(),delta=2)
        preview=dialog.rain_preview
        self.assertIs(dialog.rain_cumulative.parent(),preview)
        self.assertLessEqual(dialog.rain_cumulative.geometry().bottom(),preview._plot_rect().top())
        self.assertLess(preview.width()-dialog.rain_cumulative.geometry().right(),12)
        self.assertNotIn('\n',dialog.storm_summary.text())

    def test_project_and_optional_zip_reopen_and_recalculate_without_source(self):
        from unittest.mock import patch
        from qgis.PyQt.QtWidgets import QFileDialog
        from tempfile import TemporaryDirectory
        from pathlib import Path
        import numpy as np
        d,_=self._dialog_with_storm()
        d.moisture.setCurrentIndex(2)
        d.storm_mode.setCurrentIndex(1)
        d.count.setEditText('3')
        d.count.lineEdit().editingFinished.emit()
        d.rain_table.paste_text('12,456\n6\n3')
        d.iso.setValue(17)
        def wait(dialog):
            deadline=time.monotonic()+15
            while dialog._task is not None and time.monotonic()<deadline:QTest.qWait(20)
            self.assertIsNone(dialog._task)
        def open_zip(target):
            main=QMainWindow()
            view=ClarkDialog(SimpleNamespace(mainWindow=lambda:main),lambda:[])
            self.addCleanup(view.dispose);self.addCleanup(view.close)
            view.show()
            with patch.object(QFileDialog,'getOpenFileName',return_value=(str(target),'')), \
                 patch('caumax_consulta.clark_dialog.solve',side_effect=AssertionError('unexpected recomputation')):
                view.open_project_button.click()
                wait(view)
            self.assertIsNotNone(view._context,view.status.text())
            self.assertEqual(view._instant(),d._instant())
            self.assertEqual(view.storm_data(),d.storm_data())
            self.assertEqual(view.iso.value(),17)
            self.assertEqual(view.moisture.currentIndex(),2)
            return view
        with TemporaryDirectory() as folder, patch('caumax_consulta.storage_layout.results_directory',return_value=Path(folder)):
            draft=Path(folder)/'borrador.hidrocuenca'
            with patch.object(QFileDialog,'getSaveFileName',return_value=(str(draft),'')):
                d.save_project_button.click()
                wait(d)
            self.assertTrue(draft.exists(),d.status.text())
            view=open_zip(draft)
            self.assertIsNone(view._result)
            view.calculate()
            wait(view)
            self.assertIsNotNone(view._result,view.status.text())
            method='modclark_ki'
            q=view._result['methods'][method]['q'].copy()
            base=view._grid.po_ii.copy()
            for filename,save in (('proyecto.hidrocuenca',view.save_project_button.click),
                                  ('exportado.zip',view.save_calculation)):
                target=Path(folder)/filename
                with patch.object(QFileDialog,'getSaveFileName',return_value=(str(target),'')):
                    save()
                    wait(view)
                self.assertTrue(target.exists(),view.status.text())
                restored=open_zip(target)
                self.assertIsNotNone(restored._result,restored.status.text())
                np.testing.assert_array_equal(restored._result['methods'][method]['q'],q)
                np.testing.assert_array_equal(restored._grid.po,view._grid.po)
                self.assertIn('Superficie aportante',restored.runoff_area.text())
                self.assertTrue(restored.save_project_button.isEnabled())
                self.assertTrue(restored.export.isEnabled())
                restored.moisture.setCurrentIndex(1)
                restored.calculate()
                wait(restored)
                self.assertIsNotNone(restored._result,restored.status.text())
                np.testing.assert_array_equal(restored._grid.po,base)
                restored.moisture.setCurrentIndex(2)
                restored.calculate()
                wait(restored)
                np.testing.assert_array_equal(restored._result['methods'][method]['q'],q)
                current=restored._result
                bad=Path(folder)/'dañado.zip'
                bad.write_bytes(b'bad')
                restored.load_saved_project(bad)
                wait(restored)
                self.assertIs(restored._result,current)

    def test_exact_step_and_missing_basin(self):
        main=QMainWindow()
        dialog=ClarkDialog(SimpleNamespace(mainWindow=lambda:main),lambda:[])
        self.addCleanup(dialog.dispose);self.addCleanup(dialog.close)
        self.assertFalse(dialog.save_project_button.isEnabled())
        self.assertFalse(dialog.po_threshold.isEnabled())
        dialog.storm_mode.setCurrentIndex(1);dialog.end_time.setCurrentIndex(23)
        dialog.count.setEditText('7');dialog.count.lineEdit().editingFinished.emit()
        self.assertAlmostEqual(dialog.rain_table._ends[0],23*60/7)
        self.assertEqual(dialog._step_seconds(),60.)
        self.assertEqual(dialog.iso.value(),7)
        dialog.dt.setValue(3.2)
        self.assertAlmostEqual(dialog._step_seconds(),192.)
        dialog.iso.setValue(17)
        dialog.tc.setValue(3.)
        dialog.count.setEditText('8');dialog.count.lineEdit().editingFinished.emit()
        self.assertEqual(dialog.iso.value(),17)
        self.assertAlmostEqual(dialog._step_seconds(),192.)

    def test_ki_reference_and_replay(self):
        from caumax_consulta.clark_engine import solve,Event,ki_coefficients
        from caumax_consulta.clark_routed_frames import ModClarkFrames
        from datetime import datetime,timedelta
        import numpy as np
        gain,retained=ki_coefficients([.213],.1)
        self.assertAlmostEqual(gain[0]/2,.190,places=3)
        self.assertAlmostEqual(1-gain[0],.620,places=3)
        # Reference slide 11: consecutive inflow ordinates 0, 0.06, 1.64.
        start=datetime(2026,12,19)
        event=Event(start,start+timedelta(hours=4),360,(360.,720.),(.06,1.64))
        result=solve(event,360000.,1.,.213,0.,['modclark_ki'],
                     distances=[1.],cell_areas=[360000.],po_cells=[0.])
        q=result['methods']['modclark_ki']['q']
        self.assertAlmostEqual(q[10],.01,places=2)
        self.assertAlmostEqual(q[11],.33,places=2)
        grid=SimpleNamespace(mask=np.ones((2,2),bool),cell_area=90000.,po=np.array([[0.,.1],[.2,0.]]))
        opts=dict(distances=[0.,.001,.335,1.],cell_areas=[90000.]*4,po_cells=grid.po.flatten())
        r=solve(event,360000.,1.,.213,0.,['modclark_ki','clark_d8'],**opts)
        d=r['methods']['modclark_ki']
        self.assertEqual(d['substepped_cells'],1)
        self.assertLess(abs(d['error_m3']),1e-8)
        self.assertFalse(np.allclose(d['q'],r['methods']['clark_d8']['q']))
        frames=ModClarkFrames(r,grid,'modclark_ki')
        for i in [0,1,17,4,35,2,39]+list(range(40)):
            self.assertAlmostEqual(frames.values(i,'routed_q').sum(),d['q'][i],places=11)
            self.assertAlmostEqual(frames.values(i,'routed_volume').sum(),sum(d['q'][:i+1])*360,places=8)
            self.assertEqual(frames.values(i,'routed_storage')[0],0.)
        self.assertAlmostEqual(frames.values(39,'routed_storage').sum(),d['storage_m3'])
        coarse=solve(event,360000.,1.,.01,0.,['modclark_ki'],**opts)
        self.assertTrue((coarse['methods']['modclark_ki']['q']>=0).all())

    def test_saved_project_without_live_analysis(self):
        from unittest.mock import patch
        from qgis.PyQt.QtWidgets import QFileDialog
        from caumax_consulta.clark_context import capture_saved
        fixture=spatial.SpatialTests();fixture.setUp();self.addCleanup(fixture.doCleanups)
        a=fixture.a;a.values={'tc_h':1.}
        direction=fixture.raster('d8.tif',[[2,4],[1,0]])
        p=fixture.raster('po.tif',[[10,20],[30,40]])
        state={'basin_fingerprint':basin_fingerprint(a),'po_source':'internal',
               'po_internal_result':{'status':'ok','mean_mm':25.,'source_path':str(p),'valid_fraction':1.},
               'po_internal_info':{'soil_method':'igme'}}
        storm={'inputs':dict(area_km2=.0016,precipitation_mm=180.,concentration_time_h=1.,
                            torrentiality=10.,return_period=25.),
               'controls':dict(block_count=10,block_minutes=6.,pattern='alternating',
                               duration_mode='tc',duration_hours=1.)}
        saved=SimpleNamespace(analysis=a,query=SimpleNamespace(directions_path=str(direction)),
                        smoothing_state={'basin_hydrology':state,'storm_blocks':storm})
        main=QMainWindow()
        dialog=ClarkDialog(SimpleNamespace(mainWindow=lambda:main),lambda:[])
        self.addCleanup(dialog.dispose);self.addCleanup(dialog.close)
        dialog.show();self.app.processEvents()
        self.assertTrue(dialog.open_project_button.isVisible())
        self.assertFalse(dialog.run.isEnabled())
        with patch.object(QFileDialog,'getOpenFileName',return_value=('proyecto.json','')), \
                patch('caumax_consulta.clark_dialog.load_session',return_value=saved) as loader:
            dialog.open_project_button.click()
            loader.assert_called_once_with('proyecto.json',allow_manual=False)
        self.assertIn('Proyecto · proyecto',dialog.basin.currentText())
        self.assertIn('km² · MDT 20x20m',dialog.basin.currentText())
        self.assertIn('P₀ = 25,00 mm interno HidroCAUMAX (NC=67,02)',dialog.basin.currentText())
        self.assertEqual(dialog.refresh_button.text(),'Actualizar')
        self.assertFalse(dialog.refresh_button.icon().isNull())
        self.assertEqual(dialog.refresh_button.iconSize().width(),16)
        self.assertEqual(dialog._context.po_mean,25.)
        self.assertEqual(dialog.tc.value(),1.)
        self.assertTrue(dialog.modclark.isChecked())
        self.assertEqual(dialog.storm_mode.currentData(),'synthetic')
        self.assertEqual(len(dialog.storm_data()[1]),10)
        self.assertEqual(dialog.iso.value(),10)
        self.assertEqual(dialog.dt.value(),1.)
        dialog.refresh_context()
        self.assertEqual(dialog.basin.count(),1)
        dialog.suggest_end();dialog.calculate()
        deadline=time.monotonic()+10
        while dialog._task is not None and time.monotonic()<deadline:QTest.qWait(20)
        self.assertIsNotNone(dialog._result,dialog.status.text())
        self.assertEqual(set(dialog._result['methods']),{'clark','modclark_ki'})
        result=dialog._result
        with patch.object(QFileDialog,'getOpenFileName',return_value=('','')):
            dialog.open_project_button.click()
        self.assertIs(dialog._result,result)
        p.unlink()
        self.assertEqual(capture_saved(saved).po_path,'')
        dialog.refresh_context()
        self.assertFalse(dialog.modclark.isEnabled())
        self.assertTrue(dialog.run.isEnabled())
        state['po_source']='none'
        dialog.refresh_context()
        self.assertIsNone(dialog._context.po_mean)
        self.assertFalse(dialog.run.isEnabled())

    def test_post_update_actions_only_after_success_and_correct_order(self):
        for message,expected in [('Actualización de HidroCAUMAX completada.',['limpiar','cargar']),
                                 ('No se ha completado la actualización: error',[])]:
            events=[];updater=SimpleNamespace(installing=True,last_detail='Descargando')
            timer=QTimer();timer.setSingleShot(True)
            owner=SimpleNamespace(iface=SimpleNamespace(_hidrocaumax_updater=updater),
                _post_update_timer=timer,_enabled=True,
                _clear_generated_layers=lambda:events.append('limpiar'),
                action=SimpleNamespace(trigger=lambda:events.append('cargar')))
            NativeCaumaxPlugin._schedule_post_update_actions(owner)
            QTest.qWait(20);self.assertEqual(events,[])
            updater.installing=False;updater.last_detail=message
            QTest.qWait(160)
            self.assertEqual(events,expected)
