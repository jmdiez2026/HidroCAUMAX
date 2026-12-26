"""Illustrated guide opened from the QGIS outlet picker's drainage selector."""
from math import ceil

from qgis.PyQt.QtWidgets import QDialog, QDialogButtonBox, QTextBrowser, QVBoxLayout


class DrainageHelpDialog(QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle('HidroCAUMAX · Guía del MDT de base')
        self.setWindowIcon(parent.windowIcon())
        available = self.screen().availableGeometry()
        width = min(920, available.width() - 36)

        layout = QVBoxLayout(self)
        body = QTextBrowser(self)
        body.document().setDocumentMargin(12)
        body.setHtml('''
            <p>HidroCAUMAX sigue las direcciones de flujo D8 aguas arriba desde la celda de
            cierre. Las celdas que aportan a ese punto forman la cuenca.</p>
            <table width="100%" cellspacing="6" cellpadding="9">
              <tr><td bgcolor="#d9efe8"><b>Supervisado</b></td><td bgcolor="#dbeaf8"><b>Oficial MITECO</b></td>
                  <td bgcolor="#faead6"><b>Cuencas pequeñas, a partir de MDT05</b></td></tr>
              <tr><td bgcolor="#eff8f5">Explora con MDT100, MDT200 o MDT500</td>
                  <td bgcolor="#f1f6fc">Lee el D8 oficial de 25 m</td>
                  <td bgcolor="#fbf5eb">Descarga el MDT de 5 m</td></tr>
              <tr><td bgcolor="#eff8f5">↓ Hasta 50 km², calcula el D8 a 25 m<br>↓ Por encima, conserva la malla explorada</td>
                  <td bgcolor="#f1f6fc">↓ Sigue el D8 aguas arriba</td>
                  <td bgcolor="#fbf5eb">↓ Calcula las direcciones a 5 m</td></tr>
              <tr><td bgcolor="#eff8f5">↓ Revisa y acepta el cierre</td>
                  <td bgcolor="#f1f6fc">↓ Descarga el MDT para analizar la cuenca</td>
                  <td bgcolor="#fbf5eb">↓ Delimita desde la celda marcada</td></tr>
            </table>
            <p><b>Supervisado.</b> La exploración empieza a 100 m y amplía la ventana si la cuenca toca
            los bordes. Pasa a las mallas nativas de 200 o 500 m del IGN cuando crece la descarga. Puedes
            mover el cierre por el cauce y elegir un MDT más fino en <b>Análisis de cuenca</b>.</p>
            <p><b>Oficial MITECO.</b> Usa la red D8 oficial de España a 25 m como
            referencia común para comparar divisorias. Descarga las cotas después
            de delimitar la cuenca.</p>
            <p><b>Cuencas pequeñas, a partir de MDT05.</b> Elige esta opción si tienes bien
            localizada la salida y necesitas detalle. Calcula el D8 con cotas de 5 m.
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
        margins = layout.contentsMargins()
        frame = 2 * body.frameWidth()
        # The browser still has its initial viewport width before the dialog is shown.
        document = body.document().clone()
        document.setTextWidth(width - margins.left() - margins.right() - frame)
        height = (ceil(document.size().height()) + frame + buttons.sizeHint().height()
                  + margins.top() + margins.bottom() + layout.spacing())
        self.resize(width, min(height, available.height() - 50))
