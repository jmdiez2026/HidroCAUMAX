"""A portable SIOSE calculation retains the exact rule log, cached WFS, and raster."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from caumax_consulta.project_files import read_archive, write_archive, MANIFEST
from zipfile import ZipFile


class SiosePortableFilesTests(unittest.TestCase):
    def test_embed_only_explicit_siose_files(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp)
            files={'clip':root/'po.recorte.tif','log':root/'po.siose.json',
                   'wfs_cache_path':root/'SIOSE_AR_WFS_test.json',
                   'source_path':root/'po.tif'}
            for k, path in files.items():
                path.write_bytes(k.encode())
            classes=files['source_path'].with_suffix('.classes.tif')
            classes.write_bytes(b'classes')
            unrelated=root/'personal.json'; unrelated.write_text('private')
            data=dict(settings={},panels={},map={},tab=0,session={
                'po_siose_info':{k:str(v) for k,v in files.items() if k!='source_path'},
                'po_siose_result':{'source_path':str(files['source_path'])},
                'not_a_reference':str(unrelated)})
            archive=root/'project.hcproj'
            write_archive(archive,data)
            with ZipFile(archive) as z:
                m=json.loads(z.read(MANIFEST))
                self.assertEqual({Path(n).name for n in m['files']},
                                 {v.name for v in files.values()}|{classes.name})
                self.assertTrue(m['session']['po_siose_info']['log'].startswith('hc-file:'))
            for v in [*files.values(),classes]:
                v.unlink()
            reopened=read_archive(archive,root/'reopened')['session']
            for k,v in files.items():
                block=reopened['po_siose_result' if k=='source_path' else 'po_siose_info']
                self.assertEqual(Path(block[k]).read_bytes(),k.encode())
            self.assertTrue(Path(reopened['po_siose_result']['source_path']).with_suffix('.classes.tif').is_file())


if __name__=='__main__':
    unittest.main()
