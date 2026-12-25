"""Standalone Pfafstetter identification uses only a deliberate WMS request."""
import shutil
import subprocess
import unittest

from caumax_consulta.view3d_scene import viewer_template


class View3DPfafTests(unittest.TestCase):
    def test_hydrology_explains_optional_query(self):
        html = viewer_template()
        self.assertNotIn('Strahler', html)
        self.assertIn('Envía al MITECO la ubicación del cierre', html)
        self.assertEqual(html.count('id="pfafQuery"'), 1)
        self.assertIn("https://gis.miteco.gob.es/geoserver/agua/wms; base-uri", html)

    @unittest.skipUnless(shutil.which('node'), 'Se necesita Node para probar el JavaScript del visor.')
    def test_manual_lookup_no_implicit_fetch_and_safe_ambiguous_or_offline_results(self):
        html = viewer_template()
        script = html[html.index('function pfafLabels'):html.index("$('aerial').disabled=")]
        test = r"""
const assert=require('node:assert/strict');
const nodes={pfafQuery:{},pfafResult:{}}, $=id=>nodes[id];
const data3D={outlet:[354219,4618655],pfafstetter:'MITECO · resultado guardado'};
const trunk="Results for FeatureType 'workspaces/agua:cuencas_rios_comp_pfaf':\n-----\ncod_mar = A\nnom_rio = RIO DUERO\ncod_pfafrio = 1004\n-----\n";
const sub="Results for FeatureType 'workspaces/agua:subcuencas_pfaf_cx':\n-----\ncod_mar = A\nnom_rio = ARROYO DE POZO MOZA\ncod_pfafcuen = 1004831141\n-----\n";
let calls=0;
const fetch=async(url, options)=>{
 const request=new URL(url), query=request.searchParams;
 assert.equal(request.origin+request.pathname,'https://gis.miteco.gob.es/geoserver/agua/wms');
 assert.equal(query.get('request'),'GetFeatureInfo');
 assert.equal(query.get('query_layers'),'cuencas_rios_comp_pfaf,subcuencas_pfaf_cx');
 assert.equal(query.get('bbox'),'354218.5,4618654.5,354219.5,4618655.5');
 assert.equal(query.get('srs'),'EPSG:25830');
 assert.equal(options.credentials,'omit');
 if(calls++)throw Error('offline');
 return {ok:true,text:async()=>trunk+sub};
};
""" + script + r"""
assert.equal(calls,0);
assert.equal(nodes.pfafResult.textContent,data3D.pfafstetter);
(async()=>{
 await nodes.pfafQuery.onclick();
 assert.equal(calls,1);
 assert.match(nodes.pfafResult.textContent,/RIO DUERO · A1004.*ARROYO DE POZO MOZA · A1004831141/);
 assert.match(pfafLabels('no features were found'),/Sin cobertura/);
 assert.match(pfafLabels(sub+sub),/varias coincidencias/);
 assert.doesNotMatch(pfafLabels(sub+sub),/1004831141/);
 assert.match(pfafLabels(sub.replace('1004831141','0012')),/A0012/);
 assert.throws(()=>pfafLabels('<ServiceException/>'));
 await nodes.pfafQuery.onclick();
 assert.match(nodes.pfafResult.textContent,/A1004831141.*No se pudo consultar/);
 assert.equal(nodes.pfafQuery.disabled,false);
})().catch(error=>{console.error(error);process.exitCode=1});
"""
        result = subprocess.run(['node', '-'], input=test, capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
