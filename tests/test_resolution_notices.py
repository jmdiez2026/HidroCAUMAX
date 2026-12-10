"""Hidden MDT notices retain context, progress and errors in both basin methods."""
import unittest
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import patch

from qgis.PyQt.QtCore import QCoreApplication, QEvent, Qt
from qgis.core import QgsApplication, QgsCoordinateReferenceSystem
from qgis.gui import QgsMapCanvas

from caumax_consulta.basin_dialog import BasinDialog
from caumax_consulta.caumax_bridge import NativeQuery


class ResolutionNoticesTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QgsApplication.instance()
        if cls.app is None:
            cls.app = QgsApplication([], False)
            cls.app.initQgis()

    def test_removed_notices_in_both_modes_preserve_errors_and_context(self):
        crs = QgsCoordinateReferenceSystem('EPSG:25830')
        canvas = QgsMapCanvas()
        canvas.setDestinationCrs(crs)
        iface = SimpleNamespace(mapCanvas=lambda: canvas)
        base = NativeQuery(12., 100, 500062.5, 4699937.5, crs,
                           'unused-d8.tif', 'unused-dem.tif', 'q100')
        try:
            for kind in ('caumax_raster', 'rational'):
                with self.subTest(source_kind=kind):
                    query = replace(base, source_kind=kind)
                    with patch.object(BasinDialog, '_start') as start, patch.object(BasinDialog, '_setup_resolutions'):
                        dialog = BasinDialog(query, iface)
                        dialog.setAttribute(Qt.WA_DontShowOnScreen, True)
                        try:
                            start.assert_called_once_with()
                            self.assertIsNone(dialog.analysis)
                            dialog.show()
                            self.app.processEvents()
                            self.assertTrue(dialog.context_frame.isHidden())
                            point = dialog.context_point.text()
                            self.assertIn('Punto de cierre original:', point)
                            self.assertIn('EPSG:25830', point)
                            dialog._update_context()
                            self.assertEqual(dialog.context_point.text(), point)
                            self.assertTrue(dialog.context_frame.isHidden())
                            for resolution in ('2', '5', '25', '500', '12,5'):
                                dialog._set_resolution_status_text(
                                    f'MDT de {resolution} m: todos los cálculos actualizados automáticamente.')
                                self.assertTrue(dialog.resolution_status.isHidden())
                                self.assertEqual(dialog.resolution_status.text(), '')
                            for message in (
                                'Preparando el MDT de 25 m…',
                                'Recálculo terminado con incidencias: P₀ parcial.',
                                'No se pudo actualizar la cuenca del Método Racional.',
                            ):
                                dialog._set_resolution_status_text(message)
                                self.assertFalse(dialog.resolution_status.isHidden())
                                self.assertEqual(dialog.resolution_status.text(), message)
                            self.assertIs(dialog.query, query)
                            self.assertIsNone(dialog.analysis)
                        finally:
                            dialog.dispose()
                            dialog.close()
                            dialog.deleteLater()
                            self.app.processEvents()
                            QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        finally:
            canvas.deleteLater()
            QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
