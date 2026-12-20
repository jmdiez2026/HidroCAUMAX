"""Basic P₀ (mm) from SNCZI, Guía metodológica, Anejo II, Tabla 2, pp. 290–294.

Each source row gives A, B, C and D, in that order. A single tuple applies
regardless of slope. Two tuples are for <3 % and ≥3 %. Three tuples mean
<3 % (R/N), ≥3 % (R) and ≥3 % (N). R follows the fall line, N the contour.
A key starts with the five-digit code and can distinguish different land
uses assigned the same number in the appendix. Only the digits are shown
in the SNCZI code column. No regional, return-period or moisture adjustment.

Four printed code discrepancies on p. 294 are disambiguated by land use
and the consolidated 5.2-IC table (printed pp. 22–23): lava 22230 -> 33230
(<3 %), wetland 41000 -> 41100 and both reservoir rows 51120 -> 51220.
These are source-row corrections, not aliases for input CLC codes.
Ten steep bands on p. 293 print >3 %; the operational boundary is >=3 %
as in the consolidated 5.2-IC, including exactly 3 %. The values in mm
remain the historical SNCZI values, including the zero profiles for
nurseries and other irrigation. See docs/auditoria_tabla_po_snczi.md.
https://www.miteco.gob.es/content/dam/miteco/es/agua/publicaciones/guia_snczi_baja_optimizada_tcm30-422920.pdf
https://cdn.mitma.gob.es/portal-web-drupal/carreteras/52ic_fom2982016_err_fom1852017_res180326_consolidado.pdf
"""
from dataclasses import dataclass, replace


# Original table order. Where no generic SNCZI code exists, the first
# subtype is an explicit, overridable assumption for the 3-digit CLC.
_TABLE = (
    # p. 290
    ('11100', 'Tejido urbano continuo', (1, 1, 1, 1)),
    ('11200', 'Tejido urbano discontinuo', (24, 14, 8, 6)),
    ('11200-urbanizaciones', 'Urbanizaciones', (24, 14, 8, 6)),
    ('11210', 'Estructura urbana abierta', (24, 14, 8, 6)),
    ('11220', 'Urbanizaciones exentas y/o ajardinadas', (24, 14, 8, 6)),
    ('12100', 'Zonas industriales y comerciales', (6, 4, 3, 3)),
    ('12100-granjas', 'Granjas agrícolas', (24, 14, 8, 6)),
    ('12110', 'Zonas industriales', (12, 7, 5, 4)),
    ('12120', 'Grandes superficies de equipamiento y servicios', (6, 4, 3, 3)),
    ('12200', 'Redes viarias, ferroviarias y terrenos asociados', (1, 1, 1, 1)),
    ('12210', 'Autopistas, autovías y terrenos asociados', (1, 1, 1, 1)),
    ('12220', 'Complejos ferroviarios', (12, 7, 5, 4)),
    ('12300', 'Zonas portuarias', (1, 1, 1, 1)),
    ('12400', 'Aeropuertos', (24, 14, 8, 6)),
    ('13100', 'Zonas de extracción minera', (16, 9, 6, 5)),
    ('13200', 'Escombreras y vertederos', (20, 11, 8, 6)),
    ('13300', 'Zonas de construcción', (24, 14, 8, 6)),
    ('14100', 'Zonas verdes urbanas', (53, 23, 14, 10)),
    ('14200', 'Instalaciones deportivas y recreativas', (79, 32, 18, 13)),
    ('14210', 'Campos de golf', (79, 32, 18, 13)),
    ('14220', 'Resto de instalaciones deportivas y recreativas', (53, 23, 14, 10)),
    ('21100-cereales', 'Tierras de labor en secano (cereales)',
     (34, 21, 14, 12), (29, 17, 10, 8), (32, 19, 12, 10)),
    ('21100-viveros', 'Tierras de labor en secano (viveros)', (0, 0, 0, 0)),
    ('21100-hortalizas', 'Tierras de labor en secano (hortalizas)',
     (29, 19, 14, 11), (23, 13, 8, 6), (25, 16, 11, 8)),
    ('21100-abandonadas', 'Tierras abandonadas', (20, 14, 11, 8), (16, 10, 7, 5)),
    ('21200', 'Terrenos regados permanentemente', (47, 25, 16, 13), (37, 20, 12, 9), (42, 23, 14, 11)),
    ('21210', 'Cultivos herbáceos en regadío', (47, 25, 16, 13), (37, 20, 12, 9), (42, 23, 14, 11)),
    ('21220', 'Otras zonas de irrigación', (0, 0, 0, 0)),
    ('21300', 'Arrozales', (47, 25, 16, 13)),
    # p. 291
    ('22100', 'Viñedos', (75, 34, 19, 14), (62, 28, 15, 10)),
    ('22110', 'Viñedos en secano', (75, 34, 19, 14), (62, 28, 15, 10)),
    ('22120', 'Viñedos en regadío', (75, 34, 19, 14), (62, 28, 15, 10)),
    ('22200', 'Frutales y plantaciones de bayas', (95, 42, 22, 15), (80, 34, 19, 14)),
    ('22210', 'Frutales en secano', (75, 34, 19, 14), (62, 28, 15, 10)),
    ('22220', 'Frutales en regadío', (95, 42, 22, 15), (80, 34, 19, 14)),
    ('22221', 'Cítricos', (95, 42, 22, 15), (80, 34, 19, 14)),
    ('22222', 'Frutales tropicales', (95, 42, 22, 15), (80, 34, 19, 14)),
    ('22223', 'Otros frutales en regadío', (95, 42, 22, 15), (80, 34, 19, 14)),
    ('22300', 'Olivares', (75, 34, 19, 14), (62, 28, 15, 10)),
    ('22310', 'Olivares en secano', (75, 34, 19, 14), (62, 28, 15, 10)),
    ('22320', 'Olivares en regadío', (75, 34, 19, 14), (62, 28, 15, 10)),
    ('23100', 'Prados y praderas', (120, 55, 22, 14), (70, 33, 18, 13)),
    ('23100-abandonados', 'Pastos en tierras abandonadas', (58, 25, 12, 7), (24, 14, 8, 6)),
    ('23100-arbolados', 'Prados arbolados', (120, 55, 22, 14), (70, 33, 18, 13)),
    ('24100', 'Cultivos anuales asociados con cultivos permanentes', (66, 29, 15, 10), (39, 20, 12, 8)),
    ('24110', 'Cultivos anuales asociados con cultivos permanentes en secano',
     (66, 29, 15, 10), (39, 20, 12, 8)),
    ('24120', 'Cultivos anuales asociados con cultivos permanentes en regadío',
     (106, 48, 22, 15), (75, 33, 18, 14)),
    ('24211', 'Mosaico de cultivos anuales y praderas de secano',
     (30, 19, 13, 10), (26, 15, 9, 6), (28, 17, 11, 8)),
    # p. 292
    ('24212', 'Mosaico de cultivos permanentes en secano', (75, 34, 19, 14), (62, 28, 15, 10)),
    ('24213', 'Mosaico de cultivos anuales y permanentes de secano', (66, 29, 15, 10), (39, 20, 12, 8)),
    ('24221', 'Mosaico de cultivos anuales y praderas de regadío',
     (47, 25, 16, 13), (37, 20, 12, 9), (42, 23, 14, 11)),
    ('24222', 'Mosaico de cultivos permanentes en regadío', (95, 42, 22, 15), (80, 34, 19, 14)),
    ('24223', 'Mosaico de cultivos anuales y permanentes de regadío', (106, 48, 22, 15), (75, 33, 18, 14)),
    ('24230', 'Mosaico de cultivos mixtos en secano y regadío',
     (37, 22, 14, 11), (31, 17, 10, 8), (34, 20, 13, 10)),
    ('24310', 'Secano con vegetación natural o seminatural',
     (30, 19, 13, 10), (26, 15, 9, 6), (28, 17, 11, 8)),
    ('24320', 'Regadío con vegetación natural o seminatural',
     (47, 25, 16, 13), (37, 20, 12, 9), (42, 23, 14, 11)),
    ('24330', 'Prados o praderas con vegetación natural o seminatural', (120, 55, 22, 14), (70, 33, 18, 13)),
    ('24400', 'Sistemas agroforestales', (80, 35, 17, 10), (53, 23, 14, 9)),
    ('24410', 'Pastizales, prados o praderas con arbolado adehesado', (80, 35, 17, 10), (53, 23, 14, 9)),
    # p. 293
    ('24420', 'Cultivos agrícolas con arbolado adehesado', (80, 35, 17, 10), (53, 23, 14, 9)),
    ('31100', 'Frondosas', (90, 47, 31, 23)),
    ('31110', 'Perennifolias', (90, 47, 31, 23)),
    ('31120', 'Caducifolias y marcescentes', (90, 47, 31, 23)),
    ('31130', 'Otras frondosas de plantación', (94, 42, 22, 15), (79, 34, 19, 14)),
    ('31140', 'Mezclas de frondosas', (90, 47, 31, 23)),
    ('31150', 'Bosques de ribera', (76, 34, 22, 16)),
    ('31160', 'Laurisilva macaronésica', (90, 47, 31, 23)),
    ('31200', 'Bosques de coníferas', (90, 47, 31, 23)),
    ('31210', 'Bosques de coníferas de hojas aciculares', (90, 47, 31, 23)),
    ('31220', 'Bosques de coníferas de hojas tipo cupresáceo', (90, 47, 31, 23)),
    ('31300', 'Bosque mixto', (90, 47, 31, 23)),
    ('32100', 'Pastizales naturales', (80, 35, 17, 10), (53, 23, 14, 9)),
    ('32100-alpinos', 'Prados alpinos', (120, 55, 22, 14), (70, 33, 18, 13)),
    ('32100-llanuras', 'Formaciones herbáceas de llanuras aluviales inundadas y llanuras costeras, tierras bajas',
     (120, 55, 22, 14), (70, 33, 18, 13)),
    ('32110', 'Pastizales supraforestales', (120, 55, 22, 14), (70, 33, 18, 13)),
    ('32111', 'Pastizales supraforestales templado-oceánicos, pirenaicos y orocantábricos',
     (120, 55, 22, 14), (70, 33, 18, 13)),
    ('32112', 'Pastizales supraforestales mediterráneos', (57, 25, 12, 7), (24, 14, 8, 6)),
    ('32121', 'Otros pastizales templado oceánicos', (79, 35, 17, 10), (53, 23, 14, 9)),
    ('32122', 'Otros pastizales mediterráneos', (57, 25, 12, 7), (24, 14, 8, 6)),
    ('32200', 'Landas y matorrales mesófilas', (76, 34, 22, 16)),
    ('32210', 'Landas y matorrales en climas húmedos. Vegetación mesófila', (76, 34, 22, 16)),
    ('32220', 'Fayal-brezal macaronésico', (60, 24, 14, 10)),
    ('32300', 'Vegetación esclerófila', (60, 24, 14, 10)),
    ('32311', 'Grandes formaciones de matorral denso o medianamente denso', (75, 34, 22, 16)),
    # p. 294
    ('32312', 'Matorrales subarbustivos o arbustivos muy poco densos', (60, 24, 14, 10)),
    ('32320', 'Matorrales xerófilos macaronésicos', (40, 17, 8, 5)),
    ('32400', 'Matorral boscoso de transición', (75, 34, 22, 16)),
    ('32400-claras', 'Claras de bosques', (40, 17, 8, 5)),
    ('32400-empantanadas', 'Zonas empantanadas fijas o en transición', (60, 24, 14, 10)),
    ('32410', 'Matorral boscoso de frondosas', (75, 34, 22, 16)),
    ('32420', 'Matorral boscoso de coníferas', (75, 34, 22, 16)),
    ('32430', 'Matorral boscoso de bosque mixto', (75, 34, 22, 16)),
    ('33110', 'Playas y dunas', (152, 152, 152, 152)),
    ('33120', 'Ramblas con poca o sin vegetación', (15, 8, 6, 4)),
    ('33200', 'Roquedo', (2, 2, 2, 2)),
    ('33210', 'Rocas desnudas con fuerte pendiente', (2, 2, 2, 2)),
    ('33220', 'Afloramientos rocosos y canchales', (4, 4, 4, 4), (2, 2, 2, 2)),
    ('33230', 'Coladas lávicas cuaternarias', (5, 5, 5, 5), (3, 3, 3, 3)),
    ('33300', 'Espacios con vegetación escasa', (58, 25, 12, 7), (24, 14, 8, 6)),
    ('33310', 'Xeroestepa subdesértica', (58, 25, 12, 7), (24, 14, 8, 6)),
    ('33320', 'Cárcavas y/o zonas en proceso de erosión', (15, 8, 6, 4)),
    ('33330', 'Espacios orófilos altitudinales con vegetación escasa', (58, 25, 12, 7), (24, 14, 8, 6)),
    ('33400', 'Zonas quemadas', (15, 8, 6, 4)),
    ('33500', 'Glaciares y nieves permanentes', (0, 0, 0, 0)),
    ('41100', 'Humedales y zonas pantanosas', (2, 2, 2, 2)),
    ('41200', 'Turberas y prados turbosos', (248, 99, 25, 16)),
    ('42100', 'Marismas', (2, 2, 2, 2)),
    ('42200', 'Salinas', (5, 5, 5, 5)),
    ('42300', 'Zonas llanas intermareales', (0, 0, 0, 0)),
    ('51100', 'Cursos de agua', (0, 0, 0, 0)),
    ('51110', 'Ríos y cauces naturales', (0, 0, 0, 0)),
    ('51120', 'Canales artificiales', (0, 0, 0, 0)),
    ('51210', 'Lagos y lagunas', (0, 0, 0, 0)),
    ('51210-almacenamiento', 'Lagos y lagunas (almacenamiento de agua)', (0, 0, 0, 0)),
    ('51220', 'Embalses', (0, 0, 0, 0)),
    ('51220-almacenamiento', 'Embalses (almacenamiento de agua)', (0, 0, 0, 0)),
    ('52100', 'Lagunas costeras', (0, 0, 0, 0)),
    ('52200', 'Estuarios', (0, 0, 0, 0)),
    ('52300', 'Mares y océanos', (0, 0, 0, 0)),
)


@dataclass(frozen=True)
class PoBand:
    slope: str
    tillage: str
    values: tuple[int, int, int, int]


@dataclass(frozen=True)
class PoRule:
    key: str
    code: str
    description: str
    flat: PoBand
    steep: PoBand
    note: str = ''

    @property
    def needs_slope(self):
        return self.flat.slope != '—'

    @property
    def label(self):
        text = f'{self.code} · {self.description}'
        if self.steep.tillage != '—':
            text += f' · {self.steep.tillage} (≥ 3 %)'
        return text


def _expand(key, description, low, high=None, contour=None):
    """Produce user options, sharing the single R/N band below 3 %."""
    code = key[:5]
    if high is None:
        band = PoBand('—', '—', low)
        yield PoRule(key, code, description, band, band)
    elif contour is None:
        yield PoRule(key, code, description, PoBand('< 3 %', '—', low), PoBand('≥ 3 %', '—', high))
    else:
        flat = PoBand('< 3 %', 'R/N', low)
        for tillage, values in (('R', high), ('N', contour)):
            yield PoRule(f'{key}-{tillage}', code, description, flat, PoBand('≥ 3 %', tillage, values))


def snczi_rows():
    """All printed rows, before grouping equivalent choices by land use."""
    for entry in _TABLE:
        options = tuple(_expand(*entry))
        for option in options:
            yield option.code, option.description, option.steep
        if options[0].needs_slope:
            yield options[0].code, options[0].description, options[0].flat


def _build_options():
    national = {}
    for entry in _TABLE:
        for option in _expand(*entry):
            national.setdefault(option.code, []).append(option)

    choices = {}
    families = {}
    for code, options in national.items():
        # Some names refer to the same subtype and have identical values.
        if len({(o.flat, o.steep) for o in options}) == 1:
            options = options[:1]
        choices[code] = tuple(options)
        families.setdefault(code[:3], []).extend(options)
    for code, options in families.items():
        # A generic code alone suffices when every subtype has the same
        # response (e.g. 112 and 312). Keep every explicit national code.
        if code + '00' in national and len({(o.flat, o.steep) for o in options}) == 1:
            options = options[:1]
        choices[code] = tuple(options)
        # Some inventories pad three digits even without a generic SNCZI
        # row. 24300, for instance, must resolve to a real subtype.
        choices.setdefault(code + '00', choices[code])
    # ICV retains the intermediate class "Otros pastizales" where the
    # inventory does not distinguish the two climate-specific SNCZI rows.
    choices['32120'] = choices['32122'] + choices['32121']
    return choices


_OPTIONS = _build_options()


def options_for(code):
    """Choices for one input CLC code. A 5-digit subtype takes precedence."""
    return _OPTIONS.get(str(code).strip(), ())


def validate_overrides(overrides):
    """Validate persisted selections against the exact source code."""
    if overrides is None:
        return {}
    if not isinstance(overrides, dict) or len(overrides) > len(_OPTIONS):
        raise ValueError('Selección de usos CLC2000 no válida.')
    for code, key in overrides.items():
        if code not in _OPTIONS or not any(option.key == key for option in _OPTIONS[code]):
            raise ValueError('El uso o laboreo elegido no corresponde al código CLC2000.')
    return dict(overrides)


def resolve_rule(code, overrides=None):
    """Return one choice or None for unknown land use, never a zero fallback.

    Cereal and dryland mosaic, with R on the steep band, are the initial
    assumptions for 211 and 243. These defaults are not observations.
    """
    code = str(code).strip()
    options = options_for(code)
    if not options:
        return None
    if overrides and code in overrides:
        for option in options:
            if option.key == overrides[code]:
                return option
        raise ValueError(f'Asignación de uso o laboreo no válida para CLC {code}.')
    selected = options[0]
    if len(options) > 1:
        return replace(selected, note=f'CLC {code} · Se supone {selected.label}.')
    return selected
