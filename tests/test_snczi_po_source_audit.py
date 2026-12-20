"""Regression against separately transcribed source rows, not generated values.

SNCZI, Anejo II Tabla 2, pp. 290–294; consolidated 5.2-IC, Tabla 2.3,
pp. 16–23. See docs/auditoria_tabla_po_snczi.md for provenance and scope.
"""
import csv
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from caumax_consulta import internal_po_rules as rules

FIX = Path(__file__).parent / 'fixtures'


def source_rows(name):
    with (FIX / name).open(encoding='utf-8', newline='') as f:
        return list(csv.DictReader(f))


def identity(row):
    return (row['perfil'], row['pendiente_impresa'].replace('>3', '≥3'),
            row['laboreo'])


def values(row):
    return tuple(int(row[g + '_mm']) for g in 'ABCD')


class SourceAuditTests(unittest.TestCase):
    def test_all_historical_values_and_band_semantics(self):
        rows = source_rows('snczi_po_historico.csv')
        observed = {}
        for entry in rules._TABLE:
            opts = tuple(rules._expand(*entry))
            bands = [o.steep for o in opts]
            if opts[0].needs_slope:
                bands.append(opts[0].flat)
            for b in bands:
                key = (entry[0], b.slope.replace(' ', '').replace('%', '').replace('—', ''),
                       b.tillage.replace('—', ''))
                self.assertNotIn(key, observed)
                observed[key] = b.values
        expected = {identity(r): values(r) for r in rows}
        self.assertEqual(len(expected), len(rows))
        self.assertEqual(len(rows), 178)
        self.assertEqual(sum(len(x) for x in expected.values()), 712)
        self.assertEqual(observed, expected)
        self.assertEqual(len(list(rules.snczi_rows())), 178)

    def test_printed_code_disambiguation_does_not_create_aliases(self):
        rows = source_rows('snczi_po_historico.csv')
        exceptions = {(r['codigo_impreso'], r['perfil']) for r in rows
                      if r['codigo_impreso'] != r['perfil'][:5]}
        self.assertEqual(exceptions, {('22230', '33230'), ('41000', '41100'),
                                     ('51120', '51220'), ('51120', '51220-almacenamiento')})
        self.assertFalse(rules.options_for('22230'))
        self.assertFalse(rules.options_for('41000'))
        self.assertEqual(rules.resolve_rule('51120').key, '51120')
        self.assertEqual(rules.resolve_rule('51220').key, '51220')
        self.assertEqual(sum(r['pendiente_impresa'] == '>3' for r in rows), 10)

    def test_consolidated_standard_is_separate_and_only_known_rows_differ(self):
        historical = {identity(r): values(r) for r in source_rows('snczi_po_historico.csv')}
        modern = {identity(r): values(r) for r in source_rows('ic52_po_consolidada.csv')}
        self.assertEqual(len(modern), 177)
        shared = historical.keys() & modern.keys()
        self.assertEqual(len(shared), 172)
        self.assertTrue(all(historical[k] == modern[k] for k in shared))
        self.assertEqual(historical.keys() - modern.keys(), {
            ('21100-viveros', '', ''), ('21220', '', ''), ('24100', '<3', ''),
            ('24100', '≥3', ''), ('51210-almacenamiento', '', ''),
            ('51220-almacenamiento', '', '')})
        self.assertEqual({k: modern[k] for k in modern.keys() - historical.keys()}, {
            ('21100-viveros', '<3', ''): (75, 34, 19, 14),
            ('21100-viveros', '≥3', ''): (62, 28, 15, 10),
            ('21220', '≥3', 'R'): (37, 20, 12, 9),
            ('21220', '≥3', 'N'): (42, 23, 14, 11),
            ('21220', '<3', 'R/N'): (47, 25, 16, 13)})
        for key in ('21100-viveros', '21220'):
            opt = next(o for o in rules.options_for(key[:5]) if o.key == key)
            self.assertEqual(opt.flat.values, (0, 0, 0, 0))
            self.assertEqual(opt.steep.values, (0, 0, 0, 0))
