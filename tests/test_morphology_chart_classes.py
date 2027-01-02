"""Interval visibility, and preservation of the chosen classes in both exports."""
import csv
from dataclasses import replace
import re
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np
from qgis.PyQt.QtCore import QPointF, QRectF
from qgis.PyQt.QtGui import QColor, QImage, QPainter

import test_free_basin_chain as fixture
from caumax_consulta import basin_morphology as morph
from caumax_consulta import morphology_charts as charts
from caumax_consulta import morphology_contours as contours


class MorphologyChartClasses(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        fixture.FreeBasinChain.setUpClass()

    def test_map_legend_formats_only_the_lower_elevation_to_two_decimals(self):
        labels = []

        class CapturePainter(QPainter):
            def drawText(self, rect, flags, text):
                labels.append(text)
                return super().drawText(rect, flags, text)

        low, high = 620.8892822265625, 1350.946044921875
        altitude = SimpleNamespace(name='Altitud', area=[1.], edges=(low, high), unit='m')
        relief = SimpleNamespace(distributions=[altitude])
        image = QImage(450, 210, QImage.Format_ARGB32)
        frame = QRectF(image.rect())
        with CapturePainter(image) as painter, patch.object(
                charts, '_map_key_text', wraps=charts._map_key_text) as legend:
            charts.map_key(painter, frame, relief, None, False, 1.)
            self.assertEqual(labels[-2:], ['620,889', '1350,946 m'])
            charts.map_key(painter, frame, relief, None, False, 1., free_basin=True)
            self.assertEqual([call.args[-1] for call in legend.call_args_list[-2:]], ['620,89', '1350,946 m'])
            self.assertEqual(altitude.edges, (low, high))
            classes = ([QColor('blue')], 620.9, high)
            charts.map_key(painter, frame, relief, altitude, False, 1., 1.96, class_key=classes, free_basin=True)
            self.assertEqual([call.args[-1] for call in legend.call_args_list[-2:]], ['620,90', '1350,946 m'])
            tri = SimpleNamespace(name='TRI de Riley', area=[1.], edges=(.12345, 28.6781), unit='m')
            charts.map_key(painter, frame, relief, tri, False, 1., free_basin=True)
            self.assertEqual([call.args[-1] for call in legend.call_args_list[-2:]], ['0,123', '28,678 m'])

    def test_free_3d_key_is_vertical_without_its_old_background_or_mdt_box(self):
        low_color, high_color = QColor('#207c9c'), QColor('#aa4927')
        terrain = QColor('#67643d')
        image = QImage(450, 240, QImage.Format_ARGB32)
        image.fill(terrain)
        box = QRectF(image.rect())
        altitude = SimpleNamespace(name='Altitud', unit='m')
        data = SimpleNamespace(distributions=[altitude])
        with QPainter(image) as painter:
            compass, legend = charts.map_key(painter, box, data, None, False, 1., 1.96, True,
                                             class_key=((low_color, high_color), 500., 920.), free_basin=True)
        self.assertGreater(legend.height(), legend.width())
        self.assertFalse(legend.intersects(compass))
        x = round(legend.left()+5.)
        self.assertEqual(image.pixelColor(x, round(legend.top()+15.)), high_color)
        self.assertEqual(image.pixelColor(x, round(legend.bottom()-15.)), low_color)
        self.assertEqual(image.pixelColor(round(legend.right()-2.), round(legend.center().y())), terrain)
        self.assertEqual(image.pixelColor(10, image.height()-8), terrain)

    def test_large_class_indices_preserve_color_transparency_and_selection(self):
        grid = np.array([[0,1,255,256,257,4096]],np.uint16)
        colors = charts._ramp(4096,False)
        plain = charts._raster(grid,colors)
        self.assertEqual(plain.pixelColor(0,0).alpha(),0)
        for x,index in enumerate(grid[0,1:],start=1):
            self.assertEqual(plain.pixelColor(x,0),colors[index-1])
        selected = charts._raster(grid,colors,selected=255)
        self.assertEqual(selected.pixelColor(0,0).alpha(),0)
        self.assertEqual(charts.HIGHLIGHT, '#ffd1e1')
        self.assertEqual(selected.pixelColor(3,0),QColor(charts.HIGHLIGHT))
        for x in (1, 2, 4, 5):
            self.assertEqual(selected.pixelColor(x,0),plain.pixelColor(x,0))

    def test_class_highlight_opacity_leaves_surrounding_texture_unchanged(self):
        grid = np.array([[0,1,256,257]],np.uint16)
        colors = charts._ramp(257,False)
        def render(selected, opacity):
            image = QImage(40,10,QImage.Format_ARGB32)
            image.fill(0)
            painter = QPainter(image)
            try:
                charts._draw_classes(painter,QRectF(image.rect()),grid,colors,selected,.4,
                                     highlight_opacity=opacity)
            finally:
                painter.end()
            return image

        plain = render(-1, 1.)
        self.assertEqual(render(255, 0.), plain)
        selected = render(255, 1.)
        self.assertEqual(selected.pixelColor(5,5).alpha(),0)
        self.assertTrue(0 < selected.pixelColor(15,5).alpha() < 255)
        self.assertEqual(selected.pixelColor(19,5),plain.pixelColor(19,5))
        self.assertEqual(selected.pixelColor(35,5),plain.pixelColor(35,5))
        self.assertEqual(selected.pixelColor(25,5),QColor(charts.HIGHLIGHT))

    def test_free_basin_background_is_more_visible_under_classes_and_yellow_selection(self):
        data = SimpleNamespace(extent=(0, 0, 2, 1), outline=(), outlet=(0, 0),
                               elevations=np.array([[1100., 1200.]]))
        threshold = SimpleNamespace(indices=(1,), mask=data.elevations >= 1150.)
        field = SimpleNamespace(name='Altitud', area=[1., 1.], image=np.array([[1, 2]], np.uint16))
        background = QColor('#e8edf2')
        yellow = QColor('#fff3a8')
        colors = charts._ramp(2, False)

        def render(perspective, backdrop, opacity=.50, selected=1, **options):
            image = QImage(80, 40, QImage.Format_ARGB32)
            image.fill(background)
            painter = QPainter(image)
            try:
                charts.paint_layers(painter, QRectF(image.rect()), data, field, False, False, selected, None,
                                    backdrop=backdrop, perspective=perspective,
                                    highlight_color=yellow, highlight_opacity=opacity, **options)
            finally:
                painter.end()
            return image

        def rgb(color):
            return np.array(color.getRgb()[:3])

        for perspective, old, new in ((False, .56, .25), (True, .43, .17)):
            with self.subTest(perspective=perspective):
                normal = render(perspective, True)
                def base(index, opacity):
                    return (1-opacity)*rgb(background) + opacity*rgb(colors[index])

                np.testing.assert_allclose(rgb(normal.pixelColor(20, 20)), base(0, old), atol=2)
                np.testing.assert_allclose(rgb(normal.pixelColor(60, 20)),
                                           (base(1, old) + rgb(yellow))/2, atol=2)
                for alpha in (.15, .50):
                    free = render(perspective, True, alpha, emphasize_background=True)
                    np.testing.assert_allclose(rgb(free.pixelColor(20, 20)), base(0, new), atol=2)
                    # The yellow tint replaces the selected class over the background.
                    np.testing.assert_allclose(rgb(free.pixelColor(60, 20)),
                                               (1-alpha)*rgb(background) + alpha*rgb(yellow), atol=2)
                    for selection in ({'threshold': threshold}, {'above': 1150.}):
                        self.assertEqual(free, render(perspective, True, alpha, selected=-1,
                                                      emphasize_background=True, **selection))
                hidden = render(perspective, True, 0., emphasize_background=True)
                self.assertEqual(hidden, render(perspective, True, selected=-1, emphasize_background=True))
                np.testing.assert_allclose(rgb(hidden.pixelColor(60, 20)), base(1, new), atol=2)
                plain = render(perspective, False, emphasize_background=True)
                self.assertEqual(plain, render(perspective, False))
                self.assertEqual(plain.pixelColor(20, 20), colors[0])
                np.testing.assert_allclose(rgb(plain.pixelColor(60, 20)), (rgb(colors[1])+rgb(yellow))/2, atol=2)

    def basin(self, altitude_width=.1):
        f = fixture.FreeBasinChain()
        self.addCleanup(f.doCleanups)
        f.setUp()
        s = f.source
        data = morph.calculate(s.analysis,s.dem_path,s.directions_path,
                               widths={'Altitud':altitude_width,'TRI de Riley':.25,'Pendiente D8':.5})
        return data,s.analysis,f.directory

    def test_free_altitude_axis_and_click_follow_the_narrow_last_interval(self):
        values = np.array([[740.31, 745.31, 750.31, 751.28]])
        field = morph._distribution('Altitud', 'm', values, np.isfinite(values), None, 1., 1, 5.,
                                    with_thresholds=True)
        self.assertEqual(charts._altitude_ticks(field.edges),
                         [(740.31, '740,3'), (745.31, '745'), (750.31, '750'), (751.28, '751,3')])
        image = QImage(450, 180, QImage.Format_ARGB32)
        painter = QPainter(image)
        try:
            hit = charts.draw_plot(painter, QRectF(image.rect()), SimpleNamespace(official=None),
                                   None, 'Altitud', field, selected=2)
        finally:
            painter.end()
        self.assertAlmostEqual(hit.bar_edges[-1]-hit.bar_edges[-2], hit.rect.width()*.97/10.97)
        before = QPointF(hit.rect.left()+.85*hit.rect.width(), hit.rect.center().y())
        after = QPointF(hit.points[2].x(), hit.rect.center().y())
        self.assertEqual(hit.index(before), 1)
        self.assertEqual(hit.index(after), 2)
        self.assertEqual(image.pixelColor(after.toPoint()), QColor(charts.HIGHLIGHT))

    def test_plot_highlights_a_subpixel_bar(self):
        data,analysis,_ = self.basin()
        altitude = data.distributions[0]
        self.assertEqual(len(altitude.area),350)
        self.assertGreater(altitude.area[260],0.)
        image = QImage(310,180,QImage.Format_ARGB32)
        painter = QPainter(image)
        try:
            hit = charts.draw_plot(painter,QRectF(image.rect()),data,analysis,'Altitud',altitude,260)
        finally:
            painter.end()
        self.assertTrue(any(image.pixelColor(x,int(hit.rect.bottom())-1)==QColor(charts.HIGHLIGHT)
                            for x in range(image.width())))

    def test_plot_highlight_opacity_leaves_other_bars_unchanged(self):
        data, analysis, _ = self.basin(5.)
        altitude = data.distributions[0]
        occupied = np.flatnonzero(altitude.area)
        self.assertGreater(len(occupied), 1)
        selected, other = int(occupied[0]), int(occupied[-1])

        def render(index, opacity):
            image = QImage(310,180,QImage.Format_ARGB32)
            image.fill(0)
            painter = QPainter(image)
            try:
                hit = charts.draw_plot(painter,QRectF(image.rect()),data,analysis,'Altitud',altitude,
                                       index,highlight_opacity=opacity)
            finally:
                painter.end()
            return image, hit

        plain, _ = render(-1, 1.)
        hidden, _ = render(selected, 0.)
        self.assertEqual(hidden, plain)
        opaque, hit = render(selected, 1.)
        for index in (selected, other):
            top = hit.points[index]
            pixel = QPointF(top.x(), (top.y()+hit.rect.bottom())/2).toPoint()
            expected = QColor(charts.HIGHLIGHT) if index == selected else plain.pixelColor(pixel)
            self.assertEqual(opaque.pixelColor(pixel), expected)

    def test_pdf_maps_clip_the_surrounding_terrain_to_their_frame(self):
        data,_,_ = self.basin()
        west,south,east,north = data.extent
        # A DEM with a full basin-width halo, as in a larger downloaded tile.
        data.terrain = replace(data.terrain,extent=(west-600,south-600,east+600,north+600))
        lines = contours.build_contours(data.terrain,2.5)
        image = QImage(500,500,QImage.Format_ARGB32)
        image.fill(0)
        painter = QPainter(image)
        try:
            charts.draw_map(painter,QRectF(100,100,300,300),data,contours=lines)
        finally:
            painter.end()
        self.assertEqual(image.pixelColor(250,250).alpha(),255)
        pixels = np.frombuffer(image.constBits().asstring(image.byteCount()),np.uint32)
        pixels = pixels.reshape(500,500)
        self.assertEqual(np.count_nonzero(pixels),300*300)

    def test_csv_and_pdf_use_all_custom_distributions(self):
        data,analysis,directory = self.basin()
        lines = contours.build_contours(data.terrain,2.5)
        csv_file = directory/'intervalos.csv'
        charts.export(csv_file,data,analysis,contours=lines)
        with csv_file.open(encoding='utf-8-sig',newline='') as stream:
            rows = list(csv.reader(stream,delimiter=';'))
        for field in data.distributions:
            section = [r for r in rows if r[0]==field.name and r[2]!='Desde']
            self.assertEqual(len(section),len(field.area))
            numbers = np.array([[float(n.replace(',','.')) for n in r[2:]] for r in section])
            np.testing.assert_allclose(numbers[:,0],field.edges[:-1])
            np.testing.assert_allclose(numbers[:,1],field.edges[1:])
            np.testing.assert_allclose(numbers[:,2],field.area)
            self.assertAlmostEqual(numbers[:,3].sum(),100.)

        pdf = directory/'intervalos.pdf'
        with patch.object(charts,'draw_plot',wraps=charts.draw_plot) as plot, \
                patch.object(contours,'draw_contours',wraps=contours.draw_contours) as draw:
            charts.export(pdf,data,analysis,contours=lines)
        document = pdf.read_bytes()
        self.assertTrue(document.startswith(b'%PDF-'))
        self.assertEqual(len(re.findall(rb'/Type\s*/Page\b',document)),3)
        drawn = [call.args[5] for call in plot.call_args_list if call.args[5] is not None]
        self.assertEqual([field.width for field in drawn],[.1,.25,.5])
        self.assertTrue(draw.called)
        self.assertTrue(all(call.args[2] is lines for call in draw.call_args_list))

    def test_integer_axis_labels_have_exactly_the_displayed_scale(self):
        for low,high in [(740.31,786.17),(-15.27,5.2),(0,.047),(0,15e6),(-.003,0)]:
            ticks,suffix,step = charts.axis_ticks(low,high,9)
            self.assertGreaterEqual(len(ticks),5)
            self.assertEqual(len(set(label for _,label in ticks)),len(ticks))
            for number,label in ticks:
                exponent = int(suffix[6:].translate(str.maketrans('⁻⁰¹²³⁴⁵⁶⁷⁸⁹','-0123456789'))) if suffix else 0
                self.assertAlmostEqual(number,int(label)*10.**exponent)
                self.assertGreaterEqual(number,low-1e-8)
                self.assertLessEqual(number,high+1e-8)

    def test_plot_fits_close_titles_and_more_readable_integer_labels(self):
        painted = []

        class CapturePainter(QPainter):
            def drawText(self, rect, flags, text):
                painted.append((self.transform().mapRect(rect), text))
                return super().drawText(rect, flags, text)

        image = QImage(626,205,QImage.Format_ARGB32)
        frame = QRectF(image.rect())
        painter = CapturePainter(image)
        try:
            grid,_,_ = charts._axes(painter,frame,(0.,100.),(0.,100.),'Altitud (m)','Área (%)',False,12)
        finally:
            painter.end()
        xticks = [bounds for bounds, label in painted if bounds.top() >= grid.bottom() and label.isdigit()]
        yticks = [bounds for bounds, label in painted if bounds.right() < grid.left() and label.isdigit()]
        self.assertGreater(len(xticks), len(charts.axis_ticks(0.,100.,(626-84)/44)[0]))
        self.assertGreater(len(yticks), len(charts.axis_ticks(0.,100.,(205-54)/25)[0]))
        self.assertTrue(all(left.right() < right.left() for left,right in zip(xticks,xticks[1:])))
        self.assertTrue(all(lower.top() > upper.bottom() for lower,upper in zip(yticks,yticks[1:])))
        x_title, y_title = (bounds for bounds, label in painted if label in ('Altitud (m)','Área (%)'))
        self.assertLessEqual(x_title.top() - xticks[0].bottom(), 2)
        self.assertLessEqual(yticks[0].left() - y_title.right(), 5)
        self.assertTrue(frame.contains(x_title))
        self.assertTrue(frame.contains(y_title))
