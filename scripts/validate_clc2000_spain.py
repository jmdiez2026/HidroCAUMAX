"""Check local IGN CLC2000 v2 crops at 50 provincial capitals and Ceuta/Melilla.

Example (QGIS Python, from the repository root):
    python-qgis-ltr.bat scripts/validate_clc2000_spain.py CLC2000/MiraMon_20261005/Corine_lonlat_wgs84.pol --output result.csv

No downloads. The .pol and the eight companion files must be present. Each
square is 3 km on a side in the local WGS84 UTM zone. The windows are not
clipped to administrative or coastal boundaries. Ceuta and Melilla in
particular can include sea and territory outside the Spanish inventory.
This tests decoding and clipping at selected locations, not thematic accuracy
or the completeness of geographic coverage elsewhere in Spain.
"""
import argparse
import csv
from contextlib import nullcontext
import math
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))


# Provincial code, settlement, longitude and latitude. Derived from IGN
# Núcleos de población (Nuc), CC BY 4.0 ign.es, coordinates rounded to 6 dp.
# https://api-features.ign.es/collections/nuc?f=html
# Fields cpro, nombre, longitud, latitud. Capital flags 001100, 011100,
# 011110 and 111100, plus 010100 for provincial codes 51 and 52.
CENTRES = (
    ('01', 'Vitoria-Gasteiz', -2.672037, 42.850964),
    ('02', 'Albacete', -1.860245, 38.988844),
    ('03', 'Alacant/Alicante', -0.491955, 38.354831),
    ('04', 'Almería', -2.454652, 36.841184),
    ('05', 'Ávila', -4.689046, 40.655341),
    ('06', 'Badajoz', -6.970963, 38.870702),
    ('07', 'Palma', 2.652352, 39.574951),
    ('08', 'Barcelona', 2.154650, 41.394708),
    ('09', 'Burgos', -3.678558, 42.349128),
    ('10', 'Cáceres', -6.371845, 39.474510),
    ('11', 'Cádiz', -6.292955, 36.529594),
    ('12', 'Castelló de la Plana', -0.037849, 39.986045),
    ('13', 'Ciudad Real', -3.928485, 38.984898),
    ('14', 'Córdoba', -4.776242, 37.885200),
    ('15', 'A Coruña', -8.395826, 43.371495),
    ('16', 'Cuenca', -2.130079, 40.077851),
    ('17', 'Girona', 2.824786, 41.983072),
    ('18', 'Granada', -3.598691, 37.174289),
    ('19', 'Guadalajara', -3.167414, 40.633609),
    ('20', 'Donostia/San Sebastián', -1.985721, 43.321523),
    ('21', 'Huelva', -6.949574, 37.256536),
    ('22', 'Huesca', -0.409022, 42.140628),
    ('23', 'Jaén', -3.790869, 37.764576),
    ('24', 'León', -5.574232, 42.597629),
    ('25', 'Lleida', 0.626734, 41.614704),
    ('26', 'Logroño', -2.439098, 42.466307),
    ('27', 'Lugo', -7.555632, 43.010023),
    ('28', 'Madrid', -3.691978, 40.419026),
    ('29', 'Málaga', -4.414980, 36.720262),
    ('30', 'Murcia', -1.130208, 37.983456),
    ('31', 'Pamplona/Iruña', -1.644406, 42.818565),
    ('32', 'Ourense', -7.863837, 42.335531),
    ('33', 'Oviedo/Uviéu', -5.844629, 43.360518),
    ('34', 'Palencia', -4.532801, 42.011120),
    ('35', 'Las Palmas de Gran Canaria', -15.428470, 28.124924),
    ('36', 'Pontevedra', -8.646859, 42.431994),
    ('37', 'Salamanca', -5.663629, 40.965505),
    ('38', 'Santa Cruz de Tenerife', -16.254486, 28.470005),
    ('39', 'Santander', -3.809990, 43.462343),
    ('40', 'Segovia', -4.124229, 40.950564),
    ('41', 'Sevilla', -5.994477, 37.388637),
    ('42', 'Soria', -2.464068, 41.763034),
    ('43', 'Tarragona', 1.254162, 41.117453),
    ('44', 'Teruel', -1.108028, 40.343544),
    ('45', 'Toledo', -4.025285, 39.856491),
    ('46', 'València', -0.377393, 39.469901),
    ('47', 'Valladolid', -4.723349, 41.652328),
    ('48', 'Bilbao', -2.923459, 43.264219),
    ('49', 'Zamora', -5.747018, 41.503904),
    ('50', 'Zaragoza', -0.877318, 41.656208),
    ('51', 'Ceuta', -5.306751, 35.888102),
    ('52', 'Melilla', -2.936808, 35.292252),
)
AREA_M2 = 9_000_000
TOLERANCE_M2 = 0.1


def _reference(epsg):
    from osgeo import osr
    crs = osr.SpatialReference()
    crs.ImportFromEPSG(epsg)
    crs.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    return crs


def _sample(path, lon, lat):
    from osgeo import ogr, osr
    from caumax_consulta.clc2000_national import _read
    from caumax_consulta.internal_po_rules import options_for

    epsg = 32601 + int((lon + 180) // 6)
    crs = _reference(epsg)
    x, y, _ = osr.CoordinateTransformation(_reference(4326), crs).TransformPoint(lon, lat)
    centre = ogr.Geometry(ogr.wkbPoint)
    centre.AddPoint_2D(x, y)
    ring = ogr.Geometry(ogr.wkbLinearRing)
    for dx, dy in ((-1, -1), (1, -1), (1, 1), (-1, 1), (-1, -1)):
        ring.AddPoint_2D(x + 1500 * dx, y + 1500 * dy)
    square = ogr.Geometry(ogr.wkbPolygon)
    square.AddGeometry(ring)
    crop = _read(path, crs, square, square, None, lambda: False)
    if not crop or not crop.features:
        raise ValueError('Sin polígonos del inventario')
    codes, central = set(), set()
    covered = water = 0.0
    for feature in crop.features:
        code = feature.national_code
        if (len(code) != 5 or not code.isascii() or not code.isdigit()
                or code[:3] != feature.code or not options_for(code)
                or feature.inferred_code or feature.po_code != code):
            raise ValueError(f'Código nacional o procedencia incorrectos ({code!r})')
        polygon = ogr.CreateGeometryFromWkb(feature.geometry_wkb)
        area = polygon.GetArea()
        if not polygon.IsValid() or not math.isfinite(area) or area <= 0:
            raise ValueError(f'Geometría recortada inválida ({code})')
        if not square.Contains(polygon) and polygon.Difference(square).GetArea() > TOLERANCE_M2:
            raise ValueError('La geometría excede el recorte')
        covered += area
        if code.startswith('5'):
            water += area
        if polygon.Intersects(centre):
            central.add(code)
        codes.add(code)
    if not central or any(code.startswith('5') for code in central):
        raise ValueError(f'Centro sin clase terrestre ({sorted(central)})')
    gap = crop.uncovered_km2 * 1e6
    summary = sum(item.area_km2 for item in crop.rows if item.code) * 1e6
    if (not math.isfinite(gap + summary) or gap < 0
            or abs(crop.area_km2 * 1e6 - AREA_M2) > TOLERANCE_M2
            or abs(covered + gap - AREA_M2) > TOLERANCE_M2
            or abs(covered - summary) > TOLERANCE_M2):
        raise ValueError(f'Balance de superficie inválido ({covered} + {gap} m²)')
    return dict(epsg=epsg, codigo_centro=' '.join(sorted(central)), poligonos=len(crop.features),
                codigos=' '.join(sorted(codes)), cubierta_km2=f'{covered / 1e6:.8f}',
                agua_clc5_km2=f'{water / 1e6:.8f}', sin_datos_km2=f'{gap / 1e6:.8f}',
                estado='PARCIAL' if gap > TOLERANCE_M2 else 'COMPLETA')


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('pol', type=Path, help='Fichero local Corine_lonlat_wgs84.pol')
    parser.add_argument('--output', type=Path, help='CSV de resultados (por defecto, salida estándar)')
    args = parser.parse_args()
    from osgeo import gdal, ogr, osr
    from caumax_consulta.clc2000_miramon import MIRAMON_NAME, _STEM, _verified

    for module in (gdal, ogr, osr):
        module.UseExceptions()
    if gdal.GetDriverByName('MiraMonVector') is None:
        parser.error('GDAL no dispone de MiraMonVector')
    if args.pol.name != _STEM + '.pol' or not _verified(args.pol.parent, lambda: False):
        parser.error('Inventario local incompleto o distinto de la edición comprobada')
    if args.output and args.output.suffix.lower() != '.csv':
        parser.error('--output debe ser un CSV')
    if [row[0] for row in CENTRES] != [f'{i:02d}' for i in range(1, 53)]:
        parser.error('Se requieren exactamente las 52 ventanas')
    fields = ['cpro', 'capital', 'lon', 'lat', 'epsg', 'fuente', 'campo', 'codigo_centro',
              'poligonos', 'codigos', 'cubierta_km2', 'agua_clc5_km2', 'sin_datos_km2', 'estado', 'error']
    rows = []
    for province, name, lon, lat in CENTRES:
        row = dict(cpro=province, capital=name, lon=lon, lat=lat, fuente=MIRAMON_NAME, campo='CODE_00_5')
        try:
            row.update(_sample(args.pol, lon, lat))
        except (ValueError, OSError, RuntimeError) as exc:
            row.update(estado='ERROR', error=str(exc))
            print(f'{province} {name} · {exc}', file=sys.stderr)
        rows.append(row)
    if args.output:
        args.output.parent.mkdir(exist_ok=True, parents=True)
    destination = args.output.open('w', encoding='utf-8-sig', newline='') if args.output else nullcontext(sys.stdout)
    with destination as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
    print(' · '.join(f'{state} {sum(row["estado"] == state for row in rows)}'
                     for state in ('COMPLETA', 'PARCIAL', 'ERROR')), file=sys.stderr)
    return int(any(row['estado'] == 'ERROR' for row in rows))


if __name__ == '__main__':
    raise SystemExit(main())
