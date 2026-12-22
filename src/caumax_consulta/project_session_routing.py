"""Pure, testable JSON session dispatch for HidroCAUMAX.

Used by the native opener and the shared basin dialog. Only validated
sessions are classified; session_store.load_session validates the full
document before any CAUMAX modal action is triggered.
"""

from dataclasses import dataclass
from typing import Any, Callable


@dataclass(frozen=True)
class RoutedSession:
    kind: str
    session: Any


def classify_session(loaded_session: Any) -> str:
    """Classify an already validated session by its authoritative source kind.

    Historic pre-rational JSON sessions omitted source_kind; they are SNCZI.
    Filenames and folders have no authority over the source kind.
    """
    query = getattr(loaded_session, 'query', None)
    if query is None:
        raise ValueError('El proyecto no incluye una consulta válida.')
    kind = getattr(query, 'source_kind', 'caumax_raster')
    context = getattr(query, 'rational_context', None)
    if kind == 'free_basin' and context is None:
        return kind
    if kind == 'caumax_raster':
        if context is not None:
            raise ValueError('La consulta de caudales contiene datos IC-5.2 incompatibles.')
        return 'snczi'
    if kind == 'rational':
        if not isinstance(context, dict) or not context:
            raise ValueError('La aplicación IC-5.2 carece de contexto racional validado.')
        return 'rational'
    raise ValueError('Tipo de proyecto HidroCAUMAX no admitido.')


def open_validated_json(source: Any, *, loader: Callable, open_snczi: Callable,
                        open_rational: Callable, open_free_basin=None) -> RoutedSession:
    """Validate once and dispatch exactly once, with no path-based guessing.

    The native callbacks must be implemented and integration-tested in QGIS.
    The archive .hidrocuenca is handled by the existing dedicated opener.
    """
    loaded = loader(source)
    kind = classify_session(loaded)
    if kind == 'free_basin':
        if open_free_basin is None:
            raise ValueError('Abre la cuenca de cierre libre desde la barra de HidroCAUMAX.')
        open_free_basin(loaded)
    elif kind == 'snczi':
        open_snczi(loaded)
    else:
        open_rational(loaded)
    return RoutedSession(kind, loaded)
