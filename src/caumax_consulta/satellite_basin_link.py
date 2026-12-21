"""Match the unbuffered satellite footprint and read P₀ inputs without opening a study."""
from pathlib import Path
from types import SimpleNamespace


def matches_area(area, analysis, base_wkb=None):
    """Compare the actual outlines, allowing different ring orders and equivalent CRSs."""
    from qgis.core import (QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsCsException,
                           QgsGeometry, QgsProject, QgsWkbTypes)

    try:
        source = QgsCoordinateReferenceSystem.fromWkt(area.wkt)
        target = QgsCoordinateReferenceSystem.fromWkt(analysis.crs_wkt)
        if not source.isValid() or not target.isValid():
            return False
        basin = QgsGeometry()
        basin.fromWkb(bytes(area.basin_polygon))
        if basin.isEmpty() or basin.type() != QgsWkbTypes.PolygonGeometry or not basin.isGeosValid():
            return False
        if source != target:
            transform = QgsCoordinateTransform(source, target, QgsProject.instance())
            if basin.transform(transform) != 0:
                return False
        for raw in (analysis.geometry_wkb, base_wkb):
            if not raw:
                continue
            outline = QgsGeometry()
            outline.fromWkb(bytes(raw))
            if (not outline.isEmpty() and outline.type() == QgsWkbTypes.PolygonGeometry
                    and outline.isGeosValid() and basin.isGeosEqual(outline)):
                return True
    except (AttributeError, TypeError, ValueError, RuntimeError, QgsCsException):
        return False
    return False


def read_portable_basin(path, area):
    """Snapshot a matching .hidrocuenca on the GUI thread, without restoring its map or settings."""
    from qgis.core import QgsProject
    from . import po_soil, project_panels
    from .internal_po_rules import validate_overrides
    from .portable_project import unpack_project

    try:
        project = unpack_project(path, allow_manual=False)
        saved = project.saved
        analysis = saved.analysis
        state = saved.smoothing_state or {}
        if not matches_area(area, analysis, state.get('base_geometry_wkb')):
            raise ValueError('La divisoria de la cuenca elegida no coincide con la consulta de satélite.')
        tables = project.panels.get('variants', {}).get(project_panels._identity(analysis), {})
        if 'clc' not in tables:
            raise ValueError('El proyecto no contiene el recorte CLC2000 de esta cuenca y resolución.')
        clc = project_panels._vector_result(tables['clc']['result'], True)
        if not clc.features:
            raise ValueError('El recorte CLC2000 de la cuenca no contiene usos del suelo.')
        dem = Path(str(saved.query.dem_path).split('|', 1)[0])
        if not dem.is_file():
            raise ValueError('El MDT guardado para esta cuenca no está disponible.')
        hydrology = state.get('basin_hydrology') or {}
        choice = po_soil.normalise_choice(hydrology.get('po_soil'))
        overrides = validate_overrides((hydrology.get('po_internal_info') or {}).get('overrides'))

        # Reuse the same source selection and IGME version check as an open study.
        soil = tables.get('soil', {}).get('path')
        hysogs = Path(soil) if soil and Path(soil).is_file() else None
        context = SimpleNamespace(analysis=analysis)
        if 'igme' in tables:
            igme = project_panels._vector_result(tables['igme']['result'], False)
            context._igme_hydrogeology_controller = SimpleNamespace(analysis=analysis, result=igme)
        sources = po_soil.inputs(context, QgsProject.instance(), choice, hysogs=hysogs)
        if choice['active'] == 'hysogs' and not sources['hysogs']:
            raise ValueError('No se encuentra el ráster HYSOGs necesario para calcular el P₀.')
        return SimpleNamespace(analysis=analysis, clc=clc, dem=dem, choice=choice,
                               overrides=overrides, sources=sources)
    except (OSError, RuntimeError, TypeError, AttributeError, KeyError, IndexError, OverflowError) as error:
        raise ValueError('No se pudieron leer los datos de P₀ del proyecto de cuenca.') from error
