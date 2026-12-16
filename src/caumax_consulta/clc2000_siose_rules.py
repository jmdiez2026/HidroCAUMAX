"""Conservative SNCZI subtypes inferred from SIOSE 2005 within a CLC2000 family.

These are ancillary estimates, not the original five-level CORINE inventory.
The source years differ. Never assign a different family or infer a land use
from the numerical Po of either reference raster.

CODE grammar and labels: IGN, Estructura y consulta de la base de datos SIOSE
v3, §3 and annexes I–II, https://www.siose.es/documents/d/guest/estruc_cons_bas_dat_siose_v3
Targets: SNCZI, Anejo II, Tabla 2 (see internal_po_rules). The majority and
mixed-cover tests below are local safeguards, not an official crosswalk.
"""
from collections import Counter
from fractions import Fraction
import math
import re
from typing import NamedTuple


class Cover(NamedTuple):
    name: str
    attributes: frozenset
    percent: Fraction
    association: str


_TOKEN = re.compile(r'(100|[0-9]{2})?([A-Z]{3}|[AIRM])((?:[a-z]{2})*)')
_MOSAICS = {'A', 'I', 'R', 'M'}
_CROPS = {'CHA', 'CHL', 'LFC', 'LFN', 'LVI', 'LOL', 'LOC'}
_IRRIGATION = {'sc', 'rr', 'rn'}
_ATTRIBUTES = set('ea em va vd nv ec sc rr rn ab fz pl fr fc ct pc am ra ze cu'.split())


def parse_siose(code):
    """Return weighted leaves of a complete CODE, or () for a malformed label.

    An omitted percentage means 100. A child's percentage is relative to
    its parent. Retain the named association (e.g. DHS or ECG) separately
    so summing its leaves counts the polygon only once.
    """
    if not isinstance(code, str) or not code or len(code) > 4096:
        return ()
    text = ''.join(code.split())
    covers = []

    def parse_node(pos, parent_share, association, depth):
        token = _TOKEN.match(text, pos)
        if not token or depth > 8:
            raise ValueError
        weight, name, suffix = token.groups()
        weight = int(weight or '100')
        if not weight:
            raise ValueError
        attributes = frozenset(suffix[i:i+2] for i in range(0, len(suffix), 2))
        if not attributes <= _ATTRIBUTES or len(attributes & _IRRIGATION) > 1:
            raise ValueError
        share = parent_share * weight / 100
        pos = token.end()
        if text[pos:pos+1] == '(':
            if name not in _MOSAICS:
                association = name
            total = 0
            while True:
                pos, part = parse_node(pos + 1, share, association, depth + 1)
                total += part
                if text[pos:pos+1] != '_':
                    break
            if total != 100 or text[pos:pos+1] != ')':
                raise ValueError
            pos += 1
        else:
            if name in _MOSAICS:
                raise ValueError
            covers.append(Cover(name, attributes, share, association))
        return pos, weight

    try:
        end, weight = parse_node(0, Fraction(100), '', 0)
    except ValueError:
        return ()
    return tuple(covers) if end == len(text) and weight == 100 else ()


_DIRECT = {
    '112': {'UEN': '11210', 'UDS': '11220'},
    # Small service sites can be part of a larger industrial estate.
    '121': {'IPO': '12110', 'IPS': '12110', 'IAS': '12110'},
    '122': {'NRV': '12210', 'NRF': '12220'},
    '142': {'ECG': '14210', 'EDP': '14220', 'TPR': '14220', 'TCG': '14220'},
    # An RMB can also be the mouth of a rambla crossing a beach.
    '331': {'PDA': '33110'},
    '332': {'CCH': '33220', 'CLC': '33230'},
    '512': {'ALG': '51210', 'AEM': '51220'},
}


def _individual(family, cover):
    name, attrs, _, association = cover
    if family in _DIRECT:
        return _DIRECT[family].get(association or name)
    if association not in ('', 'OVD', 'UER'):
        return None
    if family == '333' and name == 'SDN' and 'ze' in attrs:
        return '33320'
    if not attrs & _IRRIGATION:
        return None
    dry = 'sc' in attrs
    if family == '212' and name == 'CHL' and not dry:
        return '21210'
    if family == '221' and name == 'LVI':
        return '22110' if dry else '22120'
    if family == '222' and name in ('LFC', 'LFN'):
        if dry:
            return '22210'
        # LFN does not distinguish tropical fruit from other non-citrus.
        return '22221' if name == 'LFC' else '22220'
    if family == '223' and name == 'LOL':
        return '22310' if dry else '22320'
    return None


def _agricultural(family, covers):
    # Keep prados (PRD) distinct from natural pastizales (PST).
    eligible = ('DHS',) if family == '244' else ('', 'OVD', 'UER')
    dry = wet = annual = permanent = meadow = 0
    for name, attrs, percent, association in covers:
        if association not in eligible:
            continue
        if name == 'PRD' or (family == '244' and name == 'PST'):
            meadow += percent
            continue
        elif name in _CROPS:
            if name in ('CHA', 'CHL'):
                annual += percent
            else:
                permanent += percent
        else:
            continue
        if 'sc' in attrs:
            dry += percent
        elif attrs & {'rn', 'rr'}:
            wet += percent
    crops = annual + permanent
    if family == '244':
        return '24410' if meadow > 50 else '24420' if crops > 50 else ''
    if crops <= 50 or dry + wet != crops or (dry and wet):
        return ''
    if family == '241' and annual and permanent:
        return '24110' if dry else '24120'
    return ''


def _mosaic_covers(rows, area_m2):
    """Return weighted covers and total m², including gaps and non-crop land."""
    covers = []
    observed = 0.0
    try:
        for label, weight in rows:
            weight = float(weight)
            if not math.isfinite(weight) or weight < 0:
                return (), 0.0
            observed += weight
            for name, attrs, percent, association in parse_siose(label):
                if association in ('', 'OVD', 'UER'):
                    covers.append((name, attrs, weight * float(percent / 100)))
        total = observed if area_m2 is None else float(area_m2)
    except (TypeError, ValueError, OverflowError):
        return (), 0.0
    if not math.isfinite(total) or total <= 0 or observed > total * 1.000001:
        return (), 0.0
    return covers, total


def infer_mosaic_242(rows, *, area_m2=None):
    """Classify a CLC 242 mosaic as a whole, never from one field.

    Supply (SIOSE CODE, m² of intersection) pairs for ONE CLC polygon
    intersected with the basin. Pass that clipped polygon's area to count
    gaps against coverage. If omitted, rows must cover the whole polygon.
    Include unknowns and non-crops in the denominator in both cases.
    """
    covers, total = _mosaic_covers(rows, area_m2)
    if not total:
        return ''
    shares = Counter()
    largest = 0.0
    for name, attrs, area in covers:
        if not attrs & _IRRIGATION or (name not in _CROPS and name != 'PRD'):
            continue
        # The national legend groups prados with annual crops.
        annual = name in ('CHL', 'CHA', 'PRD')
        shares['sc' in attrs, annual] += area
        largest = max(largest, area)

    # Local confidence checks, not official SNCZI thresholds. Do not
    # classify a single crop plus a sliver on the edge of the basin.
    dry = shares[True, True] + shares[True, False]
    wet = shares[False, True] + shares[False, False]
    if dry + wet < 0.75 * total or dry + wet - largest < 0.10 * total:
        return ''
    # A mix of irrigated and rainfed parcels in 2005 did not reliably
    # identify 24230 in the historical inventory. Keep explicit 24230 only.
    if min(dry, wet) > 0.10 * total:
        return ''
    annual, permanent = shares[dry > wet, True], shares[dry > wet, False]
    prefix = '2421' if dry > wet else '2422'
    # With both crop types, leave a margin for the unclassified parts
    # and for changes between 2000 and 2005.
    if annual + permanent >= 0.90 * total and min(annual, permanent) >= 0.25 * total:
        return prefix + '3'
    if max(annual, permanent) >= 0.75 * total and min(annual, permanent) <= 0.10 * total:
        return prefix + ('1' if annual > permanent else '2')
    return ''


def infer_mosaic_243(rows, *, area_m2=None):
    """Infer a CLC 243 subtype only from its full mix of agricultural and natural land.

    The inputs are the same clipped intersections as in infer_mosaic_242.
    The 25% minimum for each component is based on the CLC 243 convention.
    https://land.copernicus.eu/content/corine-land-cover-nomenclature-guidelines/html/index-clc-243.html
    The 75% coverage and 5% conflict limits are local confidence filters.
    """
    covers, total = _mosaic_covers(rows, area_m2)
    if not total:
        return ''
    crops = Counter()
    woody = pasture = unknown = 0.0
    for name, attrs, area in covers:
        if name in ('CNF', 'FDP', 'FDC', 'MTR'):
            woody += area
        elif name == 'PST':
            pasture += area
        elif name == 'PRD':
            crops['24330'] += area
        elif name in _CROPS:
            if attrs & _IRRIGATION:
                crops['24310' if 'sc' in attrs else '24320'] += area
            else:
                unknown += area
    if woody + pasture < 0.25 * total or woody + pasture + sum(crops.values()) < 0.75 * total:
        return ''
    if not crops:
        return ''
    code, area = crops.most_common(1)[0]
    if area < 0.25 * total or sum(crops.values()) - area + unknown > 0.05 * total:
        return ''
    # Natural pastizal (PST) is not evidence of a managed meadow (PRD).
    # Do not let a PRD/PST boundary alone decide that this is a 24330.
    if code == '24330' and woody < 0.25 * total:
        return ''
    return code


def _woodland(family, covers):
    trees = Counter()
    for name, attrs, percent, association in covers:
        if association:
            continue
        if name in ('FDC', 'FDP') and family == '311':
            if {'fr', 'pl'} <= attrs:
                return ''
            if 'fr' in attrs:
                name = 'riparian'
            elif 'pl' in attrs:
                name = 'plantation'
        trees[name] += percent
    deciduous, evergreen = trees['FDC'], trees['FDP']
    broad = deciduous + evergreen
    # Use the CLC mixed-forest convention (25–75% of the tree share) as
    # a safeguard for mixtures. SIOSE percentages are not canopy density.
    if family == '324':
        conifers = trees['CNF']
        total = broad + conifers
        if not total or not trees['MTR'] or total + trees['MTR'] <= 50:
            return ''
        if min(conifers, broad) * 4 >= total:
            return '32430'
        return '32410' if broad > conifers else '32420'
    if trees['riparian'] > 50:
        return '31150'
    if trees['plantation'] > 50:
        return '31130'
    if broad <= 50:
        return ''
    if min(deciduous, evergreen) * 4 >= broad:
        return '31140'
    return '31110' if evergreen > deciduous else '31120'


def infer_snczi(clc_code, siose_code):
    """Suggest one five-digit code within a general CLC family, or ''.

    A subtype already present in the inventory takes precedence. In
    particular MTR and MTRpc do not distinguish dense and sparse 323,
    CNF does not identify a conifer species, and PST gives no climate.
    """
    family = str(clc_code).strip()
    if len(family) != 3:
        return ''
    if family == '242':
        return infer_mosaic_242([(siose_code, 1.0)])
    if family == '243':
        # An irrigated plot in a landscape of dry farming is not grounds
        # to reclassify the entire mixed polygon. See infer_mosaic_243.
        return ''
    covers = parse_siose(siose_code)
    if not covers:
        return ''
    if family in ('241', '244'):
        return _agricultural(family, covers)
    if family in ('311', '324'):
        return _woodland(family, covers)
    shares = Counter()
    for cover in covers:
        subtype = _individual(family, cover)
        if subtype:
            shares[subtype] += cover.percent
    return next((code for code, percent in shares.items() if percent > 50), '')
