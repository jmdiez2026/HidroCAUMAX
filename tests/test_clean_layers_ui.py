"""Direct cleanup never opens a blocking message box."""
import unittest
from unittest.mock import MagicMock, patch, sentinel

from caumax_consulta import clean_layers_ui as ui


class CleanupDialogTests(unittest.TestCase):
    def test_cleanup_directly_executes_reviewed_plan_and_logs_failures(self):
        plan = dict(layers={'layer': 'Divisoria anterior'},
                    files={'/tmp/obsolete.gpkg': [42, 1, 1]},
                    reference_groups=[], references_loading=False,
                    protected=['original'])
        result = dict(layers=1, removed=[], failed=['/tmp/obsolete.gpkg: bloqueado'])
        iface = MagicMock()
        iface.mapCanvas.return_value = sentinel.canvas
        with (patch.object(ui, 'QMessageBox', create=True) as box,
              patch.object(ui, 'QgsMessageLog') as log,
              patch('caumax_consulta.generated_cleanup.deletion_plan', return_value=plan) as build,
              patch('caumax_consulta.generated_cleanup.delete_generated', return_value=result) as delete):
            message = ui.confirm_cleanup(None, iface=iface)
        build.assert_called_once_with()
        delete.assert_called_once_with(plan, canvas=sentinel.canvas)
        box.assert_not_called()
        self.assertIn('No se han podido eliminar 1 archivos', message)
        log.logMessage.assert_called_once()

    def test_empty_plan_does_not_delete_or_open_dialog(self):
        plan = dict(layers={}, files={}, reference_groups=[],
                    references_loading=False, protected=[])
        with (patch.object(ui, 'QMessageBox', create=True) as box,
              patch('caumax_consulta.generated_cleanup.deletion_plan', return_value=plan),
              patch('caumax_consulta.generated_cleanup.delete_generated') as delete):
            message = ui.confirm_cleanup(None)
        self.assertIn('No hay resultados', message)
        delete.assert_not_called()
        box.assert_not_called()

    def test_pending_references_also_clean_without_dialog(self):
        plan = dict(layers={}, files={}, reference_groups=[],
                    references_loading=True, protected=[])
        with (patch.object(ui, 'QMessageBox', create=True) as box,
              patch('caumax_consulta.generated_cleanup.deletion_plan', return_value=plan),
              patch('caumax_consulta.generated_cleanup.delete_generated',
                    return_value=dict(layers=0, removed=[], failed=[])) as delete):
            ui.confirm_cleanup(None)
        delete.assert_called_once_with(plan, canvas=None)
        box.assert_not_called()


if __name__ == '__main__':
    unittest.main()
