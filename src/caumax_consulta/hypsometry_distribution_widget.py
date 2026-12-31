"""Altitude intervals and their share of the basin's area."""

from .basin_distribution_widget import BasinDistributionWidget, interval_label


class HypsometryDistributionWidget(BasinDistributionWidget):
    def __init__(self, parent=None):
        super().__init__(parent, chart_title='Distribución altitudinal', axis_label='Altitud', unit='m',
                         table_title='Tabla hipsometría', empty_text='Sin datos de altitud')

    def set_distribution(self, rows):
        self._replace_distribution((lower, upper, interval_label(lower, upper), area, percent)
                                   for lower, upper, area, percent in rows)
