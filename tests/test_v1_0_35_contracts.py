"""Dependency-free release contracts for consolidated HidroCAUMAX v1.0.35.

These tests complement real PyQGIS tests. They do not claim a native CAUMAX
session has been executed on the user's Windows workstation.
"""
import ast
import hashlib
import json
from pathlib import Path
import unittest
import xml.etree.ElementTree as ET

PROJECT_ROOT = Path(__file__).resolve().parents[1]
ROOT = (PROJECT_ROOT / 'src' / 'caumax_consulta' if
        (PROJECT_ROOT / 'src' / 'caumax_consulta').is_dir() else
        PROJECT_ROOT / 'caumax_consulta')


def contents(name):
    return (ROOT / name).read_text(encoding='utf-8')


class ConsolidatedReleaseTests(unittest.TestCase):
    def test_metadata_version(self):
        version = next(line.partition('=')[2] for line in contents('metadata.txt').splitlines() if line.startswith('version='))
        self.assertGreaterEqual(tuple(map(int, version.split('.'))), (1, 0, 35))

    def test_maximum_flow_title(self):
        self.assertIn("else 'HidroCAUMAX v.1.0 · SNZI-Análisis Cuenca'", contents('basin_dialog.py'))

    def test_four_buttons_in_single_row(self):
        source = contents('basin_dialog.py')
        for name in ('Nueva selección', 'Ajuste Punto de Cierre', 'Borrar Delineado', 'Generar capas D8'):
            self.assertIn(name, source)
        self.assertIn("resolution_actions.addWidget(button, 1, index)", source)
        self.assertIn('setColumnStretch(index, 0)', source)

    def test_d8_has_single_resolution_selector(self):
        source = contents('basin_dialog.py')
        self.assertIn('self.d8_resolution_combo = None', source)
        self.assertIn('d8_layout.addWidget(drainage_group)', source)
        self.assertIn('self._d8_window.setObjectName(\'HidroCAUMAXCaudalesD8Dialog\')', source)
        self.assertIn('self._open_maximum_flow_d8', source)

    def test_save_snzi_label_and_pdf(self):
        source = contents('basin_dialog.py')
        self.assertIn('Guardar consulta Caudales SNZI', source)
        self.assertIn("'clip_report_ramps'", source)
        self.assertIn('state[\'chart_snapshots\'] = capture_available_charts(self)', source)

    def test_ramps_and_selected_icons(self):
        source = contents('basin_hydrology_widget.py')
        for filename in ('recorte_pd_modelo2.svg', 'exportar_pd_modelo3.svg',
                         'rampa_pd_modelo2.svg', 'rampa_gradiente_modelo2.svg'):
            self.assertIn(filename, source)
            self.assertTrue((ROOT / 'assets' / filename).is_file())
        for key in ('contrast', 'contrast_max', 'terrain', 'terrain_warm',
                    'blue_red', 'green_yellow_red'):
            self.assertIn("('" + key + "',", contents('po_style.py'))

    def test_plot_heights_are_compact(self):
        source = contents('basin_hydrology_widget.py')
        self.assertIn('PLOT_HEIGHT = 237', source)
        self.assertIn('self.setMaximumHeight(self.PLOT_HEIGHT)', source)
        self.assertIn('policy.setHeightForWidth(True)', source)
        self.assertIn('self.setFixedHeight(252)', contents('course_flow_profile.py'))

    def test_official_50_km_coverage_only(self):
        source = contents('course_flow_profile.py')
        tree = ast.parse(source)
        fn = next(node for node in tree.body if isinstance(node, ast.FunctionDef)
                  and node.name == 'extend_headwater_profile')
        self.assertNotIn('pow(', ast.get_source_segment(source, fn) or '')
        self.assertIn('return flows, [False] * len(flows)', ast.get_source_segment(source, fn))
        self.assertIn('river_length = max(valid_distances)', source)
        self.assertIn('Red > 50 km² del SNCZI.', source)
        self.assertNotIn('extend_headwater_profile(official, self._areas)', source)

    def test_chart_click_ignores_nodata(self):
        source = contents('course_flow_profile.py')
        self.assertIn('valid_indices = [i for i, flow in enumerate(self.flows) if flow is not None]', source)
        self.assertIn('self.chosen.emit(valid_indices[index])', source)

    def test_report_contains_available_outputs_and_map_previews(self):
        source = contents('reports.py')
        for token in ('_saved_hydrology_clips_report_html', '_generated_d8_report_html',
                      '_captured_dialog_charts_html', 'render_clip_map',
                      'Rásteres hidrológicos recortados', 'Red > 50 km²'):
            self.assertIn(token, source)
        self.assertIn('ReadAsArray(', contents('raster_report_preview.py'))
        self.assertIn('NoData', contents('raster_report_preview.py'))

    def test_manifest_points_to_actual_pdf(self):
        manual = ROOT / 'docs' / 'manual'
        data = json.loads((manual / 'pages.json').read_text(encoding='utf-8'))
        pdf = manual / 'Manual_HidroCAUMAX_v1.0.pdf'
        self.assertTrue(pdf.read_bytes().startswith(b'%PDF'))
        self.assertEqual(hashlib.sha256(pdf.read_bytes()).hexdigest(), data['pdf_sha256'])
        self.assertGreaterEqual(len(data['titles']), 15)
        for index in range(len(data['titles'])):
            self.assertTrue((manual / f'page-{index+1:02d}.png').read_bytes().startswith(b'\x89PNG'))

    def test_old_output_sources_kept_in_plugin(self):
        source = contents('storage_layout.py')
        self.assertIn("WINDOWS_RESULTS_ROOT = 'C:/HidroCAUMAX'", source)
        self.assertIn('def legacy_profile_root', source)
        self.assertIn('def results_root', source)
        self.assertTrue((ROOT / 'results_migration.py').is_file())

    def test_svg_icons_are_valid(self):
        for name in ('rampa_gradiente_modelo2.svg', 'recorte_pd_modelo2.svg',
                     'exportar_pd_modelo3.svg', 'rampa_pd_modelo2.svg'):
            root = ET.parse(ROOT / 'assets' / name).getroot()
            self.assertTrue(root.tag.endswith('svg'))

    def test_all_python_files_parse(self):
        for file in ROOT.rglob('*.py'):
            if '__pycache__' not in file.parts:
                with self.subTest(file=str(file.relative_to(ROOT))):
                    ast.parse(file.read_text(encoding='utf-8'))


if __name__ == '__main__':
    unittest.main()
