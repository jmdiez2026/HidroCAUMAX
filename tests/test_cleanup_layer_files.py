from pathlib import Path
import sqlite3
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from caumax_consulta.cleanup_layer_files import plan_layer_files, remove_layer_files


def layer(source, provider='gdal', **properties):
    return SimpleNamespace(
        source=lambda: str(source), providerType=lambda: provider,
        customProperty=lambda key, default: properties.get(key.split('/')[-1], default))


class LayerFilesTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve() / 'HidroCAUMAX'
        self.root.mkdir()

    def file(self, name, data='sample'):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(data, encoding='utf8')
        return path

    def test_only_local_sources_and_associated_files(self):
        shape = [self.file('zona/ríos' + ext) for ext in
                 ('.shp', '.shx', '.dbf', '.prj', '.cpg', '.shp.xml')]
        grid = [self.file('map/po' + ext) for ext in ('.tif', '.tfw', '.tif.ovr', '.tif.aux.xml')]
        csv = self.file('datos medidos.csv')
        other = [self.file(p) for p in ('zona/ríos.qgz', 'zona/ríos.pdf', 'map/po.qml',
                                        'map/po.xlsx', 'map/no_cargado.tif', 'export.tif')]
        removed = [layer(str(shape[0]) + '|subset=id>1', 'ogr'), layer(grid[0]), layer(grid[0]),
                   layer(csv.as_uri() + '?delimiter=,', 'delimitedtext'),
                   layer(other[0], 'ogr'), layer(other[-1], 'wms')]
        plan = plan_layer_files(removed, [], self.root)
        self.assertCountEqual(plan, shape + grid + [csv])
        self.assertTrue(all(p.is_file() for p in plan))
        self.assertEqual(remove_layer_files(plan, self.root), ())
        self.assertFalse(any(p.exists() for p in plan))
        self.assertTrue(all(p.is_file() for p in other))
        self.assertTrue(grid[0].parent.is_dir())

    def test_kept_sources_direct_references_and_vrt_inputs(self):
        clip = self.file('po.tif')
        vrt = self.file('safe.vrt', '<VRTDataset><SourceFilename relativeToVRT="1">'
                        'po.tif</SourceFilename></VRTDataset>')
        ref = self.file('ref.shp')
        dbf = self.file('ref.dbf')
        dem = self.file('mdt.tif')
        aux = self.file('mdt.tif.ovr')
        targets = [layer(clip), layer(vrt), layer(dem), layer(dbf, 'ogr'), layer(ref, 'ogr')]
        self.assertEqual(plan_layer_files(targets, [layer(vrt), layer(ref, 'ogr')],
                                          self.root, protected_paths=[str(dem)]), ())
        self.assertTrue(aux.exists())

    def test_verified_buffer_view_links_only(self):
        stem = 'boundaries/vistas_recortes/vista_' + 'a' * 32
        mask = self.file(stem + '_alfa.tif')
        clip = self.file('PoRecortes/Po_Cuenca_' + 'b' * 32 + '.tif')
        foreign = self.file('unrelated.tif')
        vrt = self.file(stem + '.vrt', '<VRTDataset>' + ''.join(
            '<SourceFilename>' + str(p) + '</SourceFilename>' for p in (mask, clip, foreign)
        ) + '</VRTDataset>')
        preview = layer(vrt, hydrology_clip_path=str(clip),
                        hydrology_clip_view_files=[str(vrt), str(mask)])
        self.assertCountEqual(plan_layer_files([preview], [], self.root), [vrt, mask, clip])
        self.assertCountEqual(plan_layer_files([preview], [layer(clip)], self.root), [vrt, mask])
        self.assertCountEqual(plan_layer_files([layer(vrt)], [], self.root), [vrt])
        self.assertEqual(plan_layer_files([preview, layer(foreign)], [preview], self.root), ())

    def test_shared_package_requires_all_tables_and_no_live_journal(self):
        path = self.root / 'cuencas.gpkg'
        db = sqlite3.connect(path)
        try:
            db.execute('CREATE TABLE gpkg_contents (table_name TEXT)')
            db.executemany('INSERT INTO gpkg_contents VALUES (?)', [('a',), ('b',)])
            db.commit()
        finally:
            db.close()
        a, b = [layer(str(path) + '|layername=' + name, 'ogr') for name in 'ab']
        self.assertEqual(plan_layer_files([a], [], self.root), ())
        self.assertEqual(plan_layer_files([a, b], [a], self.root), ())
        self.assertEqual(plan_layer_files([layer(path, 'ogr')], [], self.root), ())
        plan = plan_layer_files([a, b], [], self.root)
        self.assertEqual(plan, (path,))
        self.file('cuencas.gpkg-wal')
        self.assertEqual(plan_layer_files([a, b], [], self.root), ())
        self.assertEqual(remove_layer_files(plan, self.root), (path,))
        self.assertTrue(path.exists())

    def test_project_inside_geopackage_is_always_preserved(self):
        path = self.root / 'proyecto.gpkg'
        db = sqlite3.connect(path)
        try:
            db.executescript("""
                CREATE TABLE gpkg_contents (table_name TEXT);
                INSERT INTO gpkg_contents VALUES ('cuenca');
                CREATE TABLE cuenca (id INTEGER);
                CREATE TABLE qgis_projects (name TEXT);
            """)
        finally:
            db.close()
        self.assertEqual(plan_layer_files([layer(str(path) + '|layername=cuenca', 'ogr')],
                                          [], self.root), ())
        self.assertTrue(path.exists())

    def test_escaped_paths_network_and_unreviewed_paths_are_ignored(self):
        inside = self.file('po.tif')
        outside = self.file('../HidroCAUMAX-otro/po.tif').resolve()
        foreign = [outside, self.root / '..' / self.root.name / 'po.tif',
                   r'\\server\share\network.tif', 'file://server/path/po.tif',
                   'https://example.test/po.tif', 'po.tif', inside.parent]
        self.assertEqual(plan_layer_files([layer(x) for x in foreign], [], self.root), ())
        self.assertEqual(remove_layer_files([inside], self.root), (inside,))
        plan = plan_layer_files([layer(inside)], [], self.root)
        self.assertEqual(remove_layer_files(plan, self.root.parent), (inside,))
        self.assertTrue(inside.exists() and outside.exists())

    def test_reject_hardlinks_and_parent_junctions_even_after_review(self):
        target = self.file('alias/po.tif')
        plan = plan_layer_files([layer(target)], [], self.root)
        self.assertEqual(plan, (target,))
        original = Path.lstat
        # Test NTFS metadata without needing permissions to create links.
        for alias, metadata in [(target, {'st_nlink': 2}), (target.parent, {'st_file_attributes': 0x400})]:
            def simulated(path):
                info = original(path)
                if path == alias:
                    return SimpleNamespace(st_mode=info.st_mode, **metadata)
                return info
            with self.subTest(alias=alias), patch.object(Path, 'lstat', simulated):
                self.assertEqual(plan_layer_files([layer(target)], [], self.root), ())
                self.assertEqual(remove_layer_files(plan, self.root), (target,))
                self.assertTrue(target.exists())

    def test_detect_replacements_and_do_not_report_auto_removed_files(self):
        shape, aux = self.file('map.shp'), self.file('map.shx')
        grid, cache = self.file('po.tif'), self.file('po.tif.ovr')
        plan = plan_layer_files([layer(shape, 'ogr'), layer(grid)], [], self.root)
        aux.write_bytes(b'changed after confirmation')
        grid.unlink()
        self.assertCountEqual(remove_layer_files(plan, self.root), [shape, aux])
        self.assertTrue(shape.exists() and aux.exists())
        self.assertFalse(cache.exists())

    def test_locked_source_does_not_remove_sidecars(self):
        shape, dbf = self.file('map.shp'), self.file('map.dbf')
        plan = plan_layer_files([layer(shape, 'ogr')], [], self.root)
        with patch.object(Path, 'unlink', side_effect=PermissionError()):
            self.assertCountEqual(remove_layer_files(plan, self.root), [shape, dbf])
        self.assertTrue(shape.exists() and dbf.exists())
