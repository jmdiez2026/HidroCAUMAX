"""Render a self-contained MP4 through a local ffmpeg process."""
import shutil
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

from qgis.PyQt.QtCore import QRectF, Qt
from qgis.PyQt.QtGui import QColor, QFont, QImage, QPainter, QPainterPath, QPen, QTransform
from qgis.core import QgsTask


def frame_image(folder, frames, i, size, title, caption, chart, plot, outline=None, credit=''):
    width, height = size
    canvas = QImage(width, height, QImage.Format_RGBA8888)
    canvas.fill(QColor('#eef5f8'))
    painter = QPainter(canvas)
    painter.setRenderHint(QPainter.SmoothPixmapTransform)
    painter.setPen(QColor('#16384a'))
    font = QFont()
    font.setPixelSize(max(17, width // 62))
    font.setBold(True)
    painter.setFont(font)
    painter.drawText(QRectF(24, 7, width - 48, 27), Qt.AlignVCenter, title)
    if credit:
        font.setPixelSize(max(10, width // 110))
        font.setBold(False)
        painter.setFont(font)
        painter.drawText(QRectF(24, 33, width - 48, 15), Qt.AlignVCenter, credit)
    bottom = height - (height * .24 if chart else 10)
    row = frames[i]
    if caption:
        bottom -= 32
        text = row['day']
        if row['mean'] is not None:
            text += f" · Media {row['mean']:.4g} {row['unit']}"
        elif row['low'] is not None:
            high = row['high']
            bounds = f"≥ {row['low']:.4g}" if high is None else f"{row['low']:.4g}–{high:.4g}"
            text += f" · Media {bounds} {row['unit']}"
        else:
            text += ' · Media sin datos'
        if row['coverage'] is not None:
            text += f" · Cobertura {row['coverage']:.1f} %"
        painter.drawText(QRectF(24, bottom, width - 48, 30), Qt.AlignCenter, text)
    image = QImage(str(folder / row['image'])) if row.get('image') else QImage()
    if image.isNull():
        painter.drawText(QRectF(0, 40, width, bottom - 40), Qt.AlignCenter, 'Imagen no disponible')
    else:
        area = QRectF(20, 51, width - 40, bottom - 59)
        scaled = image.size()
        scaled.scale(area.size().toSize(), Qt.KeepAspectRatio)
        rect = QRectF(area.center().x() - scaled.width() / 2, area.center().y() - scaled.height() / 2,
                      scaled.width(), scaled.height())
        painter.drawImage(rect, image)
        if isinstance(outline, QPainterPath) and not outline.isEmpty():
            transform = QTransform(rect.width(), 0, 0, rect.height(), rect.left(), rect.top())
            painter.setPen(QPen(QColor('#ffffff'), 2))
            painter.drawPath(transform.map(outline))
            painter.setPen(QPen(QColor('#073450'), 1))
            painter.drawPath(transform.map(outline))
    if chart:
        painter.save()
        painter.translate(24, height * .76)
        plot(painter, QRectF(0, 0, width - 48, height * .23), frames, i)
        painter.restore()
    painter.end()
    return canvas


class VideoTask(QgsTask):
    def __init__(self, encoder, destination, folder, frames, order, options, render, done):
        super().__init__('HidroCAUMAX · Exportar secuencia MP4', QgsTask.CanCancel)
        self.encoder, self.destination, self.folder = encoder, Path(destination), folder
        self.frames, self.order, self.options, self.render = frames, order, options, render
        self.callback, self.error = done, ''

    def run(self):
        size, fps, seconds = self.options['size'], self.options['fps'], self.options['seconds']
        try:
            with TemporaryDirectory(prefix='.hc-video-', dir=self.destination.parent) as tmp:
                dest = Path(tmp) / 'video.mp4'
                with (Path(tmp) / 'ffmpeg.log').open('w+b') as log:
                    args = [self.encoder, '-nostdin', '-loglevel', 'error', '-f', 'rawvideo', '-pix_fmt', 'rgba',
                            '-s', f'{size[0]}x{size[1]}', '-r', str(fps), '-i', 'pipe:0', '-c:v', 'libx264',
                            '-threads', '2', '-pix_fmt', 'yuv420p', '-movflags', '+faststart', str(dest)]
                    with subprocess.Popen(args, stdin=subprocess.PIPE, stderr=log) as process:
                        try:
                            for j, i in enumerate(self.order):
                                if self.isCanceled():
                                    return False
                                image = self.render(self.folder, self.frames, i, **self.options['paint'])
                                rgba = image.constBits().asstring(image.sizeInBytes())
                                for _ in range(max(1, round(fps * seconds))):
                                    if self.isCanceled():
                                        return False
                                    process.stdin.write(rgba)
                                self.setProgress(100. * (j + 1) / len(self.order))
                            process.stdin.close()
                            if process.wait(timeout=45):
                                raise RuntimeError('FFmpeg no pudo codificar el archivo.')
                        except (OSError, RuntimeError, subprocess.SubprocessError) as error:
                            log.seek(0)
                            detail = log.read(700).decode('utf-8', errors='replace').strip()
                            raise ValueError(detail or str(error)) from error
                        finally:
                            if process.poll() is None:
                                process.kill()
                    if self.isCanceled():
                        return False
                    if not dest.is_file() or dest.stat().st_size < 128:
                        raise ValueError('FFmpeg no generó un vídeo válido.')
                    dest.replace(self.destination)
            return True
        except (ValueError, RuntimeError, OSError) as error:
            self.error = str(error)
            return False

    def finished(self, ok):
        if self.callback is not None:
            self.callback(self, ok)


def ffmpeg_executable():
    return shutil.which('ffmpeg')
