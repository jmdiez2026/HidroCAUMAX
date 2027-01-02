"""Interpret aggregated SCS results for the user-defined storm."""

import json

from .basin_interpretation_panel import BasinInterpretationPanel
from .morphology_ai import MorphologyRequest
from .native_decimal import format_decimal


class StormRunoffRequest(MorphologyRequest):
    system_prompt = """Interpreta el resultado de un episodio de lluvia con el método SCS-MOPU.
Escribe un párrafo breve en español y devuelve un objeto JSON con una cadena llamada interpretacion.
Usa solo los datos del resumen. Relaciona el Po de cálculo con la humedad antecedente y con la
fracción de lluvia que genera escorrentía. El inicio indicado es el principio del primer intervalo
con escorrentía positiva. Si el inicio es nulo, explica por qué no se generó escorrentía. Cita cifras
con coma decimal. Evita estimar caudales, tiempos dentro del intervalo o riesgos de inundación."""

    def _interpret(self, content, truncated):
        try:
            result = json.loads(content)
        except (ValueError, RecursionError) as error:
            raise ValueError('Respuesta inválida para el episodio de lluvia.') from error
        text = result.get('interpretacion') if isinstance(result, dict) else None
        if truncated or not isinstance(text, str) or not 0 < len(text.strip()) <= 500:
            raise ValueError('Respuesta incompleta para el episodio de lluvia.')
        text = ' '.join(text.split())
        return text, {'interpretacion': text}


def _reading(runoff, moisture):
    rain = format_decimal(runoff.rainfall_mm, '.2f')
    po = format_decimal(runoff.threshold_mm, '.2f')
    if runoff.onset_index is None:
        return (f'Con {moisture} se aplica un Po de {po} mm. '
                f'Los {rain} mm de lluvia acumulada no superan ese umbral y la escorrentía es cero.')
    minutes = format_decimal(runoff.onset_minutes, '.2f')
    depth = format_decimal(runoff.total_mm, '.2f')
    percent = format_decimal(100 * runoff.event_coefficient, '.1f')
    return (f'Con {moisture} se aplica un Po de {po} mm. De los {rain} mm de lluvia, '
            f'{depth} mm se convierten en escorrentía ({percent} %). El primer intervalo '
            f'con escorrentía es el {runoff.onset_index + 1} y comienza a los {minutes} min.')


class StormRunoffInterpretation(BasinInterpretationPanel):
    def __init__(self, parent):
        super().__init__(parent, name='HidroCAUMAXInterpretacionEscorrentia',
                         tooltip='Pollinations recibe el resumen numérico del episodio. La lectura local está disponible sin conexión.',
                         request_type=StormRunoffRequest, request_delay_ms=600,
                         waiting_text='Completa la lluvia por intervalos y elige un Po para interpretar la escorrentía.')
        self._episode = None
        self.suspend(True)

    def refresh(self, runoff, moisture):
        if runoff is None:
            if self._episode is not None:
                self._episode = None
                self._set_reading()
            return
        totals = dict(humedad=moisture, po_mm=runoff.threshold_mm, lluvia_mm=runoff.rainfall_mm,
                      escorrentia_mm=runoff.total_mm, porcentaje_escorrentia=100 * runoff.event_coefficient,
                      inicio_primer_intervalo_min=runoff.onset_minutes,
                      primer_intervalo=None if runoff.onset_index is None else runoff.onset_index + 1)
        if totals != self._episode:
            self._episode = totals
            summary = json.dumps(totals, ensure_ascii=False, allow_nan=False)
            self._set_reading(dict(purpose='user_storm_runoff', summary=summary), _reading(runoff, moisture))

    def showEvent(self, event):
        super().showEvent(event)
        self.suspend(False)

    def hideEvent(self, event):
        super().hideEvent(event)
        self.suspend(True)
