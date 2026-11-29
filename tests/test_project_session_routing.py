import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock
sys.path.insert(0,str(Path(__file__).resolve().parents[1] / 'src'))
from caumax_consulta.project_session_routing import classify_session,open_validated_json


class RoutingTests(unittest.TestCase):
    def setUp(self):
        self.snczi=Mock()
        self.rational=Mock()
        self.load=Mock()

    @staticmethod
    def obj(kind, context=None, *, include_kind=True):
        q=SimpleNamespace(rational_context=context)
        if include_kind: q.source_kind=kind
        return SimpleNamespace(query=q)

    def run_route(self, source):
        return open_validated_json(source,loader=self.load,
            open_snczi=self.snczi,open_rational=self.rational)

    def test_snczi_in_both_paths_uses_content_not_path(self):
        self.load.return_value=self.obj('caumax_raster')
        for path in [r'C:\HidroCAUMAX\ConsultaMapasMaximos\a.json',
                     r'C:\HidroCAUMAX\IC-5.2 Aplicaciones\a.json']:
            result=self.run_route(path)
            self.assertEqual(result.kind,'snczi')
        self.assertEqual(self.snczi.call_count,2)
        self.rational.assert_not_called()

    def test_rational_in_both_paths_uses_content_not_path(self):
        self.load.return_value=self.obj('rational',{'version':1})
        for path in [r'C:\HidroCAUMAX\ConsultaMapasMaximos\a.json',
                     r'C:\HidroCAUMAX\IC-5.2 Aplicaciones\a.json']:
            result=self.run_route(path)
            self.assertEqual(result.kind,'rational')
        self.assertEqual(self.rational.call_count,2)
        self.snczi.assert_not_called()

    def test_legacy_missing_source_kind_routes_to_snczi(self):
        self.load.return_value=self.obj('',include_kind=False)
        self.assertEqual(self.run_route('historico.caumax.json').kind,'snczi')

    def test_inconsistent_snczi_context_is_rejected_without_opening(self):
        self.load.return_value=self.obj('caumax_raster',{'native':'fake'})
        with self.assertRaisesRegex(ValueError,'incompatibles'):
            self.run_route('a.json')
        self.snczi.assert_not_called();self.rational.assert_not_called()

    def test_rational_missing_context_is_rejected_without_opening(self):
        self.load.return_value=self.obj('rational')
        with self.assertRaisesRegex(ValueError,'carece'):
            self.run_route('a.json')
        self.snczi.assert_not_called();self.rational.assert_not_called()

    def test_unknown_type_is_rejected_without_opening(self):
        self.load.return_value=self.obj('untrusted')
        with self.assertRaisesRegex(ValueError,'no admitido'):
            self.run_route('a.json')
        self.snczi.assert_not_called();self.rational.assert_not_called()

    def test_parser_error_never_opens_dialog(self):
        self.load.side_effect=ValueError('JSON inválido')
        with self.assertRaisesRegex(ValueError,'JSON inválido'):
            self.run_route('broken.json')
        self.snczi.assert_not_called();self.rational.assert_not_called()

    def test_returns_exact_loaded_object(self):
        loaded=self.obj('rational',{'v':1})
        self.load.return_value=loaded
        result=self.run_route('a.json')
        self.assertIs(result.session,loaded)
        self.rational.assert_called_once_with(loaded)
        self.load.assert_called_once_with('a.json')

if __name__=='__main__':unittest.main()
