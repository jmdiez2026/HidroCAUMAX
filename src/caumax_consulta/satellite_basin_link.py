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
    return _read_project(path, area, linking=True)


def read_basin_project(path):
    """Open the saved outline for a new satellite query, even without P₀ inputs."""
    return _read_project(path, None, linking=False)


def _read_project(path, area, *, linking):
    """Read the active grid on the GUI thread without applying any project settings."""
    from qgis.core import QgsProject
    from . import po_soil, project_panels
    from .internal_po_rules import validate_overrides
    from .po_soil_widget import NEW_SOIL_CHOICE
    from .portable_project import unpack_project

    try:
        project = unpack_project(path, allow_manual=not linking)
        saved = project.saved
        analysis = getattr(saved, 'analysis', None)
        if not getattr(analysis, 'geometry_wkb', None):
            raise ValueError('El proyecto no contiene una divisoria calculada para Satélite.')
        state = saved.smoothing_state or {}
        if linking and not matches_area(area, analysis, state.get('base_geometry_wkb')):
            raise ValueError('La divisoria de la cuenca elegida no coincide con la consulta de satélite.')
        tables = project.panels.get('variants', {}).get(project_panels._identity(analysis), {})
        clc = project_panels._vector_result(tables['clc']['result'], True) if 'clc' in tables else None
        if not clc or not clc.features:
            if linking:
                raise ValueError('El proyecto no contiene el recorte CLC2000 de esta cuenca y resolución.'
                                 if clc is None else 'El recorte CLC2000 de la cuenca no contiene usos del suelo.')
            # The worker can obtain a fresh crop for a new consultation.
            clc = None
        dem = Path(str(saved.query.dem_path).split('|', 1)[0])
        errors = []
        if not dem.is_file():
            errors.append('El MDT guardado para esta cuenca no está disponible.')
            dem = None
        hydrology = state.get('basin_hydrology') or {}
        # Match the basin widget: new analyses compare both sources, whereas
        # older saved hydrology states without a criterion used only HYSOGs.
        choice = po_soil.normalise_choice(hydrology.get('po_soil') if hydrology or linking
                                          else NEW_SOIL_CHOICE)
        overrides = validate_overrides((hydrology.get('po_internal_info') or {}).get('overrides'))

        # Reuse the same source selection and IGME version check as an open study.
        soil = tables.get('soil', {}).get('path')
        hysogs = Path(soil) if soil and Path(soil).is_file() else None
        context = SimpleNamespace(analysis=analysis)
        if 'igme' in tables:
            igme = project_panels._vector_result(tables['igme']['result'], False)
            context._igme_hydrogeology_controller = SimpleNamespace(analysis=analysis, result=igme)
        sources = po_soil.inputs(context, QgsProject.instance(), choice, hysogs=hysogs)
        required = choice['checked'] if not linking and 'aggregate' in choice else [choice['active']]
        if 'hysogs' in required and not sources['hysogs']:
            errors.append('No se encuentra el ráster HYSOGs necesario para calcular el P₀.')
        # A missing IGME cache is fetched by po_soil.source_for in the worker.
        if (not linking and 'igme' in required and sources['igme'] is not None
                and not sources['igme'].features):
            errors.append('Faltan los grupos de permeabilidad del IGME necesarios para calcular el P₀.')
        if linking and errors:
            raise ValueError(errors[0])
        free_key = None
        if getattr(saved.query, 'source_kind', '') == 'free_basin':
            # Use the same identity as the live outline, including the original
            # click, effective outlet and resolution even after relocation.
            from .boundary_layers import boundary_key
            free_key = boundary_key(analysis, saved.query)
        return SimpleNamespace(analysis=analysis, clc=clc, dem=dem, choice=choice, free_key=free_key,
                               overrides=overrides, sources=sources, po_error=' '.join(errors))
    except (OSError, RuntimeError, TypeError, AttributeError, KeyError, IndexError, OverflowError) as error:
        raise ValueError('No se pudieron leer los datos de P₀ del proyecto de cuenca.') from error
