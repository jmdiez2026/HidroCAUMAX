"""SIOSE crosswalk for the manual, using HidroCAUMAX's exact SNCZI profiles.

The PDF builder uses an offline snapshot. To refresh after a change to the
plugin rules, run python scripts/siose_rows.py --refresh in the QGIS Python
environment. Run without arguments there to check for drift.
"""
from collections import defaultdict
import json
from pathlib import Path
import sys


DATA = Path(__file__).with_name('manual_assets') / 'siose.json'
STATUS = {'stable': 'Coincidente', 'provisional': 'Provisional', 'required': 'Revisión'}


def _snapshot():
    """Only the refresh/check step requires GDAL and the plugin's data modules."""
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
    from caumax_consulta import siose_wfs as wfs
    from caumax_consulta.siose_ar import RULES

    classes = {}
    profiles = {}
    for number, (name, _) in sorted(wfs.CATALOG.items()):
        code = wfs.tagged(number)
        keys = wfs.candidate_rules(code)
        initial = wfs.default_rule(code)
        if initial is not None and initial not in keys:
            raise ValueError(f'Perfil ausente en la clase SIOSE {number}')
        classes[str(number)] = [name, wfs.profile_status(code), initial, keys]
        for key in keys:
            rule = RULES[key]
            label = rule.description
            if rule.steep.tillage != '—':
                label += ' · ' + rule.steep.tillage
            profiles[key] = [rule.code, label, rule.flat.values, rule.steep.values]
    # One record per line keeps the generated snapshot easy to review.
    def records(data):
        return ',\n'.join(f'    "{k}": {json.dumps(data[k], ensure_ascii=False)}'
                           for k in sorted(data))
    return ('{\n  "classes": {\n' + records(classes) +
            '\n  },\n  "profiles": {\n' + records(profiles) + '\n  }\n}\n')


def _profile(data, key):
    if key is None:
        return dict(key=None, clc='—', label='Selección manual',
                    low=('—',) * 4, high=('—',) * 4)
    code, label, low, high = data['profiles'][key]
    return dict(key=key, clc=code, label=label,
                low=tuple(map(str, low)), high=tuple(map(str, high)))


def rows():
    """One row per WFS/CODIIGE class. A dash never denotes zero rainfall."""
    data = json.loads(DATA.read_text(encoding='utf-8'))
    return [dict(_profile(data, initial), code=code, name=name, status=STATUS[status],
                 alternatives=[key for key in keys if key != initial])
            for code, (name, status, initial, keys) in data['classes'].items()]


def alternatives():
    """Group only non-default pairs. Retain all land-use and tillage variants."""
    data = json.loads(DATA.read_text(encoding='utf-8'))
    classes = defaultdict(list)
    for code, (_, _, initial, keys) in data['classes'].items():
        for key in keys:
            if key != initial:
                classes[key].append(code)
    return [dict(_profile(data, key), codes=classes[key]) for key in sorted(classes)]


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--refresh', action='store_true')
    args = parser.parse_args()
    snapshot = _snapshot()
    if args.refresh:
        DATA.parent.mkdir(parents=True, exist_ok=True)
        DATA.write_text(snapshot, encoding='utf-8', newline='\n')
    elif DATA.read_text(encoding='utf-8') != snapshot:
        raise SystemExit('Los perfiles SIOSE del manual requieren una actualización con --refresh.')
    print(f'{len(rows())} clases SIOSE WFS y {len(alternatives())} perfiles alternativos.')
