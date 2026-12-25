"""Illustrated guide opened from the QGIS outlet picker's drainage selector."""
from pathlib import Path

from qgis.PyQt.QtWidgets import QDialog, QDialogButtonBox, QTextBrowser, QVBoxLayout


class DrainageHelpDialog(QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle('HidroCAUMAX · Guía de la red de drenaje')
        self.setWindowIcon(parent.windowIcon())
        available = self.screen().availableGeometry()
        width = min(920, available.width() - 36)
        self.resize(width, min(570, available.height() - 50))

        layout = QVBoxLayout(self)
        body = QTextBrowser(self)
        body.document().setDocumentMargin(12)
        figure = Path(__file__).parent / 'assets' / 'outlet' / 'guia-red-de-drenaje.png'
        figure_width = width - 72
        body.setHtml(f'''
            <p>HidroCAUMAX sigue las direcciones de flujo D8 aguas arriba desde la celda de
            cierre. Las celdas que aportan a ese punto forman la cuenca.</p>
            <p align="center"><img src="{figure.as_uri()}" width="{figure_width}"
            alt="Esquema de los procedimientos de Supervisado, Oficial MITECO y MDT05"></p>
            <p><b>Supervisado.</b> Úsalo si quieres confirmar el ramal antes de aceptar.
            La exploración comienza a 100 m. En extensiones grandes pasa a las mallas nativas de
            200 o 500 m del IGN. La red de 25 m propone el cierre que puedes mover aguas arriba o abajo.</p>
            <p><b>Oficial MITECO.</b> Usa la red D8 oficial de España a 25 m como
            referencia común para comparar divisorias. Descarga las cotas después
            de delimitar la cuenca.</p>
            <p><b>Calcular desde MDT05.</b> Úsalo si tienes bien localizada la salida y
            necesitas detalle en una cuenca pequeña. Calcula el D8 con cotas de 5 m.
            Para la misma superficie usa 25 veces más celdas que una malla de 25 m.</p>
            <p><b>Refinar desde Análisis de cuenca.</b> Al elegir 5 m en
            <b>Resolución MDT</b> se usan cotas nativas de 5 m. Si coinciden la red D8
            y la celda de cierre, el delineado directo y el refinado dan la misma divisoria.</p>
        ''')
        layout.addWidget(body, 1)

        buttons = QDialogButtonBox(QDialogButtonBox.Close, self)
        buttons.button(QDialogButtonBox.Close).setText('Cerrar')
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
