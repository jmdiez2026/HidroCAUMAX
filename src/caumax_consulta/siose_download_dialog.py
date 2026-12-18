"""Guided download with automatic cache, extraction and import.

Uses the official CNIG download control. When the QGIS distribution provides
QtWebEngine the download is initiated in the dialog and captured directly.
Otherwise the system browser shows the exact record and the dialog picks up
the finished ZIP automatically. CNIG verification/login remains in its UI.
"""
from pathlib import Path
from qgis.PyQt.QtCore import QSettings, QStandardPaths, QTimer, QUrl
from qgis.PyQt.QtGui import QDesktopServices
from qgis.PyQt.QtWidgets import (QDialog, QVBoxLayout, QHBoxLayout, QLabel,
                                 QPushButton, QFileDialog, QMessageBox)
from .siose_provinces import local_package, import_package, manifest


def choose_folder(parent):
    from .storage_layout import results_directory
    settings=QSettings()
    initial=settings.value('HidroCAUMAX/siose_cache', '', type=str)
    if initial and Path(initial).is_dir():
        return Path(initial)
    initial=results_directory('SIOSE_AR',create=True)
    name=QFileDialog.getExistingDirectory(parent,'Guardar GeoPackage provinciales SIOSE AR',str(initial))
    if name:
        settings.setValue('HidroCAUMAX/siose_cache',name)
        return Path(name)


class DownloadDialog(QDialog):
    def __init__(self,parent,packages,folder):
        super().__init__(parent)
        self.setWindowTitle('Descargar GeoPackage provinciales · SIOSE AR')
        self.resize(820,550)
        self.packages=packages
        self.folder=Path(folder)
        self.files=[]
        self.current=None
        self.processing=False
        self.finished_download=None
        self.failed=set()
        self.web=None
        self.profile=None
        self.download=None
        self.scheduled=False
        self.layout=layout=QVBoxLayout(self)
        self.summary=QLabel(self)
        self.summary.setWordWrap(True)
        layout.addWidget(self.summary)
        self.status=QLabel(self)
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        row=QHBoxLayout()
        layout.addLayout(row)
        self.retry=QPushButton('Abrir descarga oficial',self)
        self.retry.clicked.connect(self.open_current)
        row.addWidget(self.retry)
        self.pick=QPushButton('Localizar ZIP / GeoPackage descargado',self)
        self.pick.clicked.connect(self.pick_file)
        row.addWidget(self.pick)
        change=QPushButton('Carpeta de guardado…',self)
        change.clicked.connect(self.change_folder)
        row.addWidget(change)
        cancel=QPushButton('Cancelar',self)
        cancel.clicked.connect(self.reject)
        row.addWidget(cancel)
        self.timer=QTimer(self)
        self.timer.setInterval(1800)
        self.timer.timeout.connect(self.scan)
        try:
            from qgis.PyQt.QtWebEngineWidgets import QWebEngineView, QWebEnginePage, QWebEngineProfile
            self.web=QWebEngineView(self)
            self.profile=QWebEngineProfile(self)
            self.page=QWebEnginePage(self.profile,self.web)
            self.web.setPage(self.page)
            self.profile.downloadRequested.connect(self.capture)
            self.web.loadFinished.connect(self.loaded)
            layout.addWidget(self.web,1)
        except (ImportError,RuntimeError):
            self.web=None
        self.timer.start()
        QTimer.singleShot(0,self.next_package)

    def update_summary(self):
        names=' · '.join(f'{p.name} {p.year}' for p in self.packages)
        self.summary.setText(f'{len(self.files)} / {len(self.packages)} provincias guardadas · {names}\n'
                             f'Carpeta: {self.folder}')

    def change_folder(self):
        if self.files or self.processing or self.download is not None:
            QMessageBox.information(self,'SIOSE AR','La carpeta solo puede cambiar antes de guardar el primer fichero.')
            return
        name=QFileDialog.getExistingDirectory(self,'Carpeta SIOSE AR',str(self.folder))
        if name:
            self.folder=Path(name)
            QSettings().setValue('HidroCAUMAX/siose_cache',name)
            self.update_summary()

    def next_package(self):
        if self.processing:
            return
        while len(self.files)<len(self.packages):
            self.current=self.packages[len(self.files)]
            try:
                local=local_package(self.current,self.folder)
            except Exception as exc:
                self.status.setText(str(exc)+' · Elimine o cambie de carpeta si el fichero está dañado.')
                return
            if local:
                self.files.append(local)
                continue
            self.update_summary()
            self.open_current()
            return
        self.update_summary()
        self.timer.stop()
        self.accept()

    def open_current(self):
        if not self.current or self.processing or self.download is not None:
            return
        p=self.current
        self.status.setText(f'{p.name} · SIOSE AR {p.year} · {p.mb:,.2f} MB. '
            'Se abre la ficha oficial; si CNIG solicita iniciar sesión o verificar la descarga, hágalo allí. '
            'HydroCAUMAX importará el ZIP al terminar.')
        if self.web:
            self.scheduled=True
            self.web.setUrl(QUrl(p.url))
        else:
            QDesktopServices.openUrl(QUrl(p.url))
            self.status.setText(self.status.text()+' En el navegador pulse el icono Descargar si es necesario.')

    def loaded(self,ok):
        if not self.scheduled or not self.web or not self.current:
            return
        self.scheduled=False
        if not ok or self.web.url().toString().split('#')[0]!=self.current.url:
            return
        # The public, visible button on the verified CNIG detail page.
        # No script is injected into verification/login pages.
        self.page.runJavaScript("var b=document.getElementById('bDescDir'); if(b){b.click();}")

    def capture(self,item):
        if self.download is not None or not self.current:
            item.cancel()
            return
        p=self.current
        try:
            name=item.downloadFileName() if hasattr(item,'downloadFileName') else Path(item.path()).name
        except RuntimeError:
            item.cancel()
            return
        if not p.matches(name):
            item.cancel()
            self.status.setText('CNIG no ha ofrecido el ZIP esperado. Use la descarga oficial en el navegador.')
            return
        staging=self.folder/'descargas'
        staging.mkdir(parents=True,exist_ok=True)
        target=staging/Path(name).name
        if target.exists():
            self.consume(target)
            item.cancel()
            return
        if hasattr(item,'setDownloadDirectory'):
            item.setDownloadDirectory(str(staging))
            item.setDownloadFileName(target.name)
        else:
            item.setPath(str(target))
        self.download=item
        def progress(received,total):
            if total>0:
                self.status.setText(f'{p.name} · descarga {100*received/total:.1f} %')
        if hasattr(item,'downloadProgress'):
            item.downloadProgress.connect(progress)
        def finished():
            self.download=None
            if item.state()==item.DownloadCompleted and target.is_file():
                self.consume(target)
            else:
                self.status.setText('Descarga no completada; puede reintentar o localizar el ZIP.')
        item.finished.connect(finished)
        item.accept()

    def scan(self):
        if not self.current or self.processing or self.download is not None:
            return
        p=self.current
        locations=[self.folder,self.folder/'descargas']
        location=QStandardPaths.writableLocation(QStandardPaths.DownloadLocation)
        if location:
            locations.append(Path(location))
        for directory in locations:
            if not directory.is_dir():
                continue
            for path in directory.iterdir():
                if path.is_file() and p.matches(path) and str(path) not in self.failed:
                    # Browser temp suffixes (.crdownload, .part) cannot match.
                    self.consume(path)
                    return

    def pick_file(self):
        if not self.current or self.processing:
            return
        location=QStandardPaths.writableLocation(QStandardPaths.DownloadLocation)
        file,_=QFileDialog.getOpenFileName(self,'ZIP o GeoPackage original de '+self.current.name,
                                          location,'SIOSE AR (*.zip *.ZIP *.gpkg *.GPKG)')
        if file:
            self.failed.discard(file)
            self.consume(Path(file))

    def consume(self,path):
        if self.processing or not self.current:
            return
        self.processing=True
        self.status.setText(f'Validando y guardando {self.current.name}…')
        from .siose_ar_dialog import _run
        pkg=self.current
        try:
            result=_run(self,'Preparando GeoPackage SIOSE AR…',
                        lambda task:import_package(pkg,path,self.folder,task.isCanceled))
            if result:
                self.files.append(result)
                self.failed.clear()
            else:
                self.failed.add(str(path))
                self.status.setText('Importación cancelada.')
        except Exception as exc:
            self.failed.add(str(path))
            self.status.setText(f'No se ha podido importar {path.name}: {exc}')
        finally:
            self.processing=False
        if len(self.files) and self.files[-1].name==pkg.cache_name:
            QTimer.singleShot(0,self.next_package)

    def reject(self):
        if self.download is not None:
            self.download.cancel()
        self.timer.stop()
        super().reject()


def acquire(parent, analysis, metres=0):
    from .siose_ar_dialog import _run
    from .siose_layers import expanded
    from .siose_provinces import provinces, editions
    folder=choose_folder(parent)
    if folder is None:
        return None
    target=expanded(analysis,metres) if metres else analysis
    territory=_run(parent,'Identificando provincias de la divisoria · IGN…',
                   lambda task:provinces(target,task.isCanceled))
    if not territory:
        return None
    packages=[editions(code,name)[0] for code,name in territory]
    # No download required when all original provincial files are already cached.
    files=[local_package(p,folder) for p in packages]
    if all(files):
        return manifest(packages,files,folder)
    dlg=DownloadDialog(parent,packages,folder)
    if dlg.exec_()==QDialog.Accepted:
        return manifest(packages,dlg.files,dlg.folder)
    return None
