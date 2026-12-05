"""The shared action removes the map layers and keeps their files."""
from types import SimpleNamespace
import unittest
from unittest.mock import patch, sentinel

from caumax_consulta import clean_layers_ui as ui


class CleanupDialogTests(unittest.TestCase):
    def test_cleanup_passes_the_canvas_to_the_shared_operation(self):
        iface = SimpleNamespace(mapCanvas=lambda: sentinel.canvas)
        with (patch.object(ui, 'QMessageBox', create=True) as box,
              patch('caumax_consulta.generated_cleanup.clear_loaded_layers',
                    return_value=3) as clear):
            message = ui.confirm_cleanup(None, iface=iface)
        clear.assert_called_once_with(canvas=sentinel.canvas)
        box.assert_not_called()
        self.assertIn('3 capas de QGIS', message)
        self.assertIn('archivos generados se conservan', message)

    def test_empty_cleanup_reports_there_are_no_layers(self):
        with (patch.object(ui, 'QMessageBox', create=True) as box,
              patch('caumax_consulta.generated_cleanup.clear_loaded_layers',
                    return_value=0) as clear):
            message = ui.confirm_cleanup(None)
        self.assertIn('No hay capas', message)
        clear.assert_called_once_with(canvas=None)
        box.assert_not_called()


if __name__ == '__main__':
    unittest.main()
