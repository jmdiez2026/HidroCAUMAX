"""Shared QGIS-profile location for complete maximum-flow consultation projects.

Use the active QGIS profile rather than hard-coding the Windows account name.
"""
from pathlib import Path

from qgis.core import QgsApplication
from .storage_layout import results_directory


CONSULTATION_FOLDER = 'ConsultaMapasMaximos'
DEFAULT_CONSULTATION_FILENAME = 'Consulta_Mapas_Caudales_Máximos_naturales (Qci-n).hidrocuenca'
CONSULTATION_FILTER = 'Proyecto HidroCAUMAX (*.hidrocuenca)'
OPEN_PROJECT_FILTER = 'Proyectos HidroCAUMAX (*.hidrocuenca *.json)'


def project_filename(name):
    path = Path(name)
    if path.suffix.lower() == '.json':
        path = path.with_suffix('')
    return str(path) if path.suffix.lower() == '.hidrocuenca' else str(path) + '.hidrocuenca'


def consultation_directory(profile_root=None):
    """Create and return HidroCAUMAX/ConsultaMapasMaximos in the active profile."""
    folder = (results_directory(CONSULTATION_FOLDER) if profile_root is None
              else Path(profile_root) / 'HidroCAUMAX' / CONSULTATION_FOLDER)
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def default_consultation_path(profile_root=None):
    """Default location and filename for a complete consultation save."""
    return consultation_directory(profile_root) / DEFAULT_CONSULTATION_FILENAME




# Rational applications must never be mixed with SNCZI flow-map consultations.
APPLICATIONS_FOLDER = 'IC-5.2 Aplicaciones'


def application_directory(profile_root=None):
    """Create the IC-5.2 store and migrate the old Proyectos directory safely."""
    from .application_storage import prepare_applications_directory
    from .storage_layout import results_root
    base = (results_root() if profile_root is None
            else Path(profile_root) / 'HidroCAUMAX')
    return prepare_applications_directory(base)


def default_application_path(analysis, profile_root=None):
    """Suggest a portable IC-5.2 project named after the computed outlet in metres."""
    import math
    try:
        x, y = float(analysis.outlet_x), float(analysis.outlet_y)
    except (AttributeError, TypeError, ValueError, OverflowError) as error:
        raise ValueError('No están disponibles las coordenadas del cierre IC-5.2.') from error
    if not (math.isfinite(x) and math.isfinite(y)):
        raise ValueError('Las coordenadas del cierre IC-5.2 deben ser finitas.')
    return (application_directory(profile_root)
            / f'IC-5.2 Método Racional_X{round(x)}_Y{round(y)}.hidrocuenca')

REPORT_FOLDER = 'Informes'
DEFAULT_REPORT_FILENAME = 'Informe_Consulta_Máximos_Naturales (Qci-n).pdf'


def report_directory(profile_root=None):
    """Create the PDF report folder in the currently active QGIS profile."""
    folder = (results_directory(REPORT_FOLDER) if profile_root is None
              else Path(profile_root) / 'HidroCAUMAX' / REPORT_FOLDER)
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def default_report_path(profile_root=None):
    """Default fully qualified location for the maximum-flow Qci PDF report."""
    return report_directory(profile_root) / DEFAULT_REPORT_FILENAME
