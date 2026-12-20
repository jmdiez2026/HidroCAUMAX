"""SIOSE AR 2017, declaration provenance, mixed land cover and page recovery."""
from io import BytesIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit

from qgis.core import QgsApplication
from qgis.PyQt.QtWidgets import QDialog, QLabel, QTableWidget
from caumax_consulta import siose_ar, siose_ar_dialog as dialog, siose_wfs as wfs
from caumax_consulta import siose_wfs_attributes as attributes
from caumax_consulta import siose_wfs_auxiliary as aux
from caumax_consulta.basin_hydrology_widget import BasinHydrologyWidget
import test_siose_wfs as pages
from test_siose_wfs_auxiliary import inv, data, rectangle


class ReviewTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QgsApplication.instance() or QgsApplication([], False)
        cls.app.initQgis()

    def setUp(self):
        import test_siose_wfs_auxiliary
        f = self.case = test_siose_wfs_auxiliary.AuxiliaryTests()
        f.setUp()
        self.original = inv([('x', f.one, [(210, 1.)])])

    def key(self, declaration, family=None, extra=()):
        d = {'auxiliary_sigpac':data([(declaration, self.case.one), *extra])}
        if family:
            d['auxiliary_clc2018'] = data([(family, self.case.one)])
        refined = aux.refine_inventory(self.original, d, self.case.analysis)
        return refined[1]['x'][0][0]

    def test_irrigation_declaration_alone_is_not_observed_irrigation(self):
        for campaign in ('2017', '2026'):
            key = self.key('R:' + campaign)
            rule, reason = aux.recommend(key[0], aux.context_info(key))
            self.assertEqual(rule, wfs.default_rule(key[0]))
            self.assertIn('riego efectivo', reason)
            self.assertIn(campaign, reason)
            self.assertEqual(wfs.decision_status(key[0], rule, reason), 'provisional')
            self.assertNotIn('otra fecha', reason)
            self.assertEqual('coincide' in reason, campaign == '2017')

    def test_joint_evidence_and_conflict(self):
        key = self.key('R:2017', '212')
        rule, note = aux.recommend(key[0], aux.context_info(key))
        self.assertEqual(rule, '21100-cereales-R')
        self.assertIn('21210-R', aux.context_info(key)['candidate_rules'])
        self.assertIn('coincide', note)
        self.assertIn('laboreo R/N', note)
        for key in (self.key('R:2026','211'), self.key('R:'), self.key('Q:2017')):
            self.assertTrue(aux.context_info(key)['conflict'])
            self.assertEqual(aux.recommend(key[0], aux.context_info(key))[0], wfs.default_rule(key[0]))

    def test_filter_preserves_support_and_rejects_overlaps(self):
        f = self.case
        extra = [('S:2025',f.two)] * 165
        self.assertEqual(self.key('R:2025', extra=extra), self.key('R:2025'))
        self.assertEqual(self.key('R:2025', extra=extra + [('S:2025',f.one)]),
                         (wfs.tagged(210), ()))
        self.assertEqual(self.key('R:2025', extra=[('S:2017',f.one)]), (wfs.tagged(210), ()))
        tile = rectangle(f.x, f.y, f.x+97, f.y+100)
        partial = aux.refine_inventory(self.original, {'auxiliary_sigpac':data([('R:2017',tile)])},
                                       f.analysis)
        self.assertEqual(partial[1], self.original[1])

    def test_sigpac_ignores_irrigation_capacity_and_identifiers(self):
        shape = dict(type='Polygon',coordinates=[[[-5,42],[-4.99,42],[-4.99,42.01],[-5,42.01],[-5,42]]])
        features = [dict(id=i, properties=d, geometry=shape) for i,d in enumerate([
            dict(exp_ano=2017, coef_regadio=100), dict(exp_ano=2017,parc_sistexp='S',dn_pk=1234),
            dict(exp_ano=2026,parc_sistexp='R'),dict(parc_sistexp='R')])]
        page = dict(type='FeatureCollection',numberMatched=len(features), features=features)
        with patch.object(attributes, '_bounds', return_value=(-5.,42.,-4.9,42.1)), \
                patch.object(attributes, '_get', return_value=page):
            result = attributes.fetch_sigpac(None, lambda:False)
        self.assertEqual([x['code'] for x in result['features']], ['S:2017', 'R:2026'])
        self.assertTrue(all(set(x)=={'code','wkb'} for x in result['features']))

    def test_zero_area_counts_only_the_fraction_inside_basin(self):
        f = self.case
        mix = inv([('x', f.one, [(220,.6),(210,.4)])])
        hot, dry, outside = (wfs.tagged(220),()), (wfs.tagged(210),()), (wfs.tagged(512),())
        chosen = {hot:'21220', dry:'21210-R'}
        self.assertEqual(dialog._zero_profile_area(mix[2], chosen), 6000.)
        extra = dict(chosen)
        extra[outside]='51200'
        self.assertEqual(dialog._zero_profile_area(mix[2], extra), 6000.)
        rule = siose_ar.make_cover(mix,chosen,f.analysis.crs_wkt).features[0].siose_rule
        for expected, actual in zip((18.8,10.,6.4,5.2),rule.flat.values):
            self.assertAlmostEqual(expected, actual)
        for fraction in (.6, -1., 1.01, float('nan')):
            bad = inv([('x', f.one, [(220,fraction)])])
            with self.assertRaisesRegex(ValueError, 'reparto completo'):
                siose_ar.make_cover(bad,{hot:'21220'},f.analysis.crs_wkt)

    def test_review_summary_updates_when_zero_assignment_changes(self):
        mix = inv([('x', self.case.one, [(220,.6),(210,.4)])])
        def check(dlg):
            table = dlg.findChild(QTableWidget)
            label = dlg.findChild(QLabel, 'HidroCAUMAXSioseZeroArea')
            self.assertTrue(label.isHidden())
            box = table.cellWidget(0,3)
            box.setCurrentIndex(box.findData('21220'))
            self.assertFalse(label.isHidden())
            self.assertIn('0,600 ha', label.text())
            self.assertIn('60,00 %', label.text())
            box.setCurrentIndex(box.findData('21210-R'))
            self.assertTrue(label.isHidden())
            return QDialog.Rejected
        with patch.object(QDialog, 'exec_', check):
            dialog.review(None, mix)

    def test_automatic_choices_are_revisited_and_manual_ones_respected(self):
        key = self.key('R:2026')
        inventory = inv([('x', self.case.one, [(210,1.)])])
        inventory = aux.refine_inventory(inventory, {'auxiliary_sigpac':data([('R:2026',self.case.one)])},
                                         self.case.analysis)
        for previous, expected in [('Provisional WFS · SIGPAC', wfs.default_rule(key[0])),
                                   ('Visita de campo 2017, riego observado', '21210-R')]:
            def check(dlg):
                table = dlg.findChild(QTableWidget)
                box = table.cellWidget(0,3)
                note = table.cellWidget(0,5)
                self.assertIn('riego efectivo', table.item(0,1).text())
                self.assertEqual(box.currentData(), expected)
                if expected == '21210-R':
                    self.assertEqual(note.text(), previous)
                    box.setCurrentIndex(box.findData('21100-cereales-R'))
                    self.assertEqual(note.text(), '')
                return QDialog.Rejected
            with patch.object(QDialog, 'exec_', check):
                dialog.review(None, inventory, approved={key:'21210-R'}, prior_reasons={key:previous})

    def test_source_remains_legible_after_resize(self):
        widget = BasinHydrologyWidget()
        self.addCleanup(widget.deleteLater)
        widget.enable_internal_po()
        for width in (740,530,900):
            widget.fit_width(width)
            check=widget.po_source_checks['siose']
            self.assertFalse(check.font().strikeOut())
            self.assertIn('Ajustar uso',check.toolTip())


class AdaptivePagingTests(unittest.TestCase):
    def test_repeated_service_limit_spaces_out_larger_requests(self):
        failed_offsets = []
        def respond(request,**kwargs):
            query = parse_qs(urlsplit(request.full_url).query)
            start, count = [int(query[k][0]) for k in ('STARTINDEX','COUNT')]
            if count > 25:
                failed_offsets.append(start)
                raise HTTPError(request.full_url,503,'Temporary failure',{},BytesIO())
            return pages.WfsTests._page_at(start,min(300-start,count),300)
        with TemporaryDirectory() as tmp, patch.object(wfs,'bounds_for',return_value=(42.600,-4.880,42.602,-4.878)), \
                patch.object(wfs,'urlopen',side_effect=respond), patch.object(wfs.time,'sleep'), \
                patch.object(wfs.time,'monotonic',side_effect=iter(range(5000))), \
                patch.object(wfs,'WFS_TIMEOUT_SECONDS',5000), \
                patch.object(wfs,'_enrich',side_effect=lambda a,r,*args:r):
            result = json.loads(wfs.fetch(None,tmp).read_text(encoding='utf-8'))
            self.assertEqual(failed_offsets,[0,75,225])
            self.assertEqual(len(result['features']),300)

    def test_recovers_count_even_when_resuming_cache_without_gaps(self):
        seen = []
        total = 105
        def respond(request,**kwargs):
            query = parse_qs(urlsplit(request.full_url).query)
            start, count = [int(query[k][0]) for k in ('STARTINDEX','COUNT')]
            seen.append((start,count))
            if start == 0 and count > 1:
                raise HTTPError(request.full_url,503,'Temporary failure',{},BytesIO())
            return pages.WfsTests._page_at(start,min(count,total-start),total)
        with TemporaryDirectory() as tmp, patch.object(wfs,'bounds_for',return_value=(42.600,-4.880,42.602,-4.878)), \
                patch.object(wfs,'urlopen',side_effect=respond), patch.object(wfs.time,'sleep'), \
                patch.object(wfs.time,'monotonic',side_effect=iter(range(5000))), \
                patch.object(wfs,'WFS_TIMEOUT_SECONDS',5000), \
                patch.object(wfs,'_enrich',side_effect=lambda a,r,*args:r):
            with patch.object(wfs,'MAX_WFS_REQUESTS',8), self.assertRaises(RuntimeError):
                wfs.fetch(None, tmp)
            self.assertEqual(seen[-3:],[(0,1),(1,1),(2,1)])
            seen.clear()
            result = json.loads(Path(wfs.fetch(None,tmp)).read_text(encoding='utf-8'))
            self.assertEqual(seen[0],(3,2))
            self.assertLess(len(seen),20)
            self.assertEqual(set(result['features']),{f'polygon-{i}' for i in range(total)})
            self.assertLessEqual(max(c for _,c in seen), wfs.PAGE_SIZE)
