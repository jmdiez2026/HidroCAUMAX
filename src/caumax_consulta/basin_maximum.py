"""On-demand SNCZI lookup for a free outlet, independent of the IC-5.2 record."""
from qgis.PyQt.QtWidgets import QDialog, QLabel, QPushButton, QScrollArea, QVBoxLayout

from .flow_quantiles import FlowQuantileWidget, PERIODS, METHOD, _sample, _source_paths


def closure_quantiles(analysis, period, paths=None):
    """Sample the original click, never an adjacent pixel or a snapped CAUMAX reach."""
    x,y = analysis.selected_x,analysis.selected_y
    sources = _source_paths(None,paths)
    flows = [_sample(path,x,y,analysis.crs_wkt) for path in sources]
    by_period = dict(zip(PERIODS,flows))
    anchor = by_period.get(period)
    if anchor is None:
        anchor = next((q for q in flows if q is not None),0.)
    # input_flow seeds the inverse calculator only. Never assign to query.flow.
    return dict(version=1,periods=list(PERIODS),flows=flows,source_paths=sources,
                point=dict(x=x,y=y,crs_wkt=analysis.crs_wkt),input_period=period,
                input_flow=anchor,extrapolate=False,method=METHOD)


class MaximumDialog(QDialog):
    def __init__(self,parent):
        super().__init__(parent)
        self.setWindowTitle('HidroCAUMAX · Capas de máximos · SNCZI')
        self.resize(650,790)
        self.basin = parent
        self.analysis = None
        layout = QVBoxLayout(self)
        self.header = QLabel(self)
        self.header.setWordWrap(True)
        self.header.setStyleSheet('background:#e8f4f3;color:#14414a;padding:7px;')
        layout.addWidget(self.header)
        self.scroll = QScrollArea(self)
        self.scroll.setWidgetResizable(True)
        self.view = FlowQuantileWidget(self)
        self.view.changed.connect(self._remember)
        self.scroll.setWidget(self.view)
        layout.addWidget(self.scroll,1)
        self.refresh = QPushButton('Volver a consultar las capas en el punto marcado', self)
        self.refresh.clicked.connect(lambda: self.sync(resample=True))
        layout.addWidget(self.refresh)
        close = QPushButton('Cerrar',self)
        close.clicked.connect(self.close)
        layout.addWidget(close)
        self.finished.connect(self.stop)

    def stop(self,*_):
        self.view.course_profile.clear()
        self.analysis=None

    def _remember(self):
        if self.analysis is None or self.analysis is not self.basin.analysis:
            return
        state = self.view.snapshot()
        if state and any(q is not None for q in state['flows']):
            # Never reopen external raster paths supplied by a project.
            state['source_paths'] = [''] * len(PERIODS)
            self.basin._free_maximum = state

    def sync(self, *, resample=False):
        basin=self.basin
        ready = basin._flow_animation_available()
        self.refresh.setEnabled(ready)
        if not ready:
            self.stop()
            self.scroll.hide()
            self.header.setText('Esperando a la divisoria activa…')
            return
        if self.analysis is basin.analysis and not resample:
            return
        a=self.analysis=basin.analysis
        period=basin.basin_hydrology_widget.period_spin.value()
        saved = basin._free_maximum
        current = closure_quantiles(a,period) if not saved or resample else None
        use_saved = saved and (current is None or all(q is None for q in current['flows']))
        if use_saved:
            state = dict(saved, source_paths=_source_paths(None))
            label = ('Sin datos en las capas actuales. Se mantiene la consulta guardada. '
                     if resample else 'Consulta guardada en la cuenca. ')
        else:
            state = current
            label = ''
        self.scroll.show()
        self.view.restore(state)
        self.view.bind_basin(a,basin.iface)
        has_data=any(value is not None for value in state['flows'])
        for control in (self.view._flow_label,self.view.flow_spin,self.view.inverse_label,
                        self.view.plots,self.view.forward_label,self.view.extrapolate_check):
            control.setVisible(has_data)
        self.view.section_title.setText('Caudales máximos en régimen natural · SNCZI' if has_data
            else 'Sin caudal disponible en la celda del clic. Revisa las capas y su cobertura.')
        self.header.setText(
            f'Cuenca activa de {a.area_m2/1e6:.6f} km² · MDT {a.cell_width:g} m · '
            f'Clic en X {a.selected_x:.2f}  Y {a.selected_y:.2f}\n'
            f'{label}La tabla corresponde al punto marcado. El perfil sigue el curso principal '
            'de esta cuenca. El dato cartográfico corresponde a la malla oficial y puede representar '
            'otra superficie aportante. Se conserva el cierre y el cálculo del Método racional.')
