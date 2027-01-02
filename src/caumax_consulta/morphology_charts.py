"""Cartography and statistics shared by the basin explorer and its PDF."""
from pathlib import Path
from tempfile import TemporaryDirectory
import csv
import math

import numpy as np
from qgis.PyQt.QtCore import QPointF, QRectF, Qt
from qgis.PyQt.QtGui import (QColor, QFont, QImage, QLinearGradient, QPainter, QPainterPath,
                            QPdfWriter, QPen, QPolygonF, QTransform)

from .basin_morphology import hypsometric_curve
from .hypsometry import curve_plot_data
from .morphology_geomorphons import GEOMORPHONS, LANDFORMS, LANDFORM_COLORS, scale_description
from .native_decimal import format_decimal
from .pfafstetter import MODE, METRICS


_PALETTE = ('#165678','#127c8b','#259893','#57ad8b','#8bc17c','#bed581',
            '#e9dc82','#f4c767','#ef9e55','#dd794b','#b85241','#893743')
_WATER = ('#6dbbd3','#2987ba','#1261a0','#233d83','#312460','#191c4a')
_INK = '#18354a'


def fmt(n, digits=3):
    if n is None:
        return '—'
    if 0 < abs(n) < 10**-digits:
        return f'{n:.3g}'.replace('.',',')
    return f'{n:.{digits}f}'.rstrip('0').rstrip('.').replace('.',',')


def _font(p, size, bold=False):
    f = QFont(p.font())
    f.setBold(bold)
    f.setPixelSize(size)
    p.setFont(f)
    p.setPen(QColor(_INK))


HIGHLIGHT = '#ffd1e1'
FREE_BASIN_HIGHLIGHT = '#fff3a8'


def _highlight_color(opacity, color=HIGHLIGHT):
    color = QColor(color)
    color.setAlphaF(max(0.,min(1.,float(opacity))))
    return color


def _ramp(count, network):
    palette = _WATER if network else _PALETTE
    # Interpolate for arbitrary class counts instead of repeating 12 swatches.
    stops = np.array([QColor(c).getRgb()[:3] for c in palette])
    pos = np.linspace(0,len(stops)-1,count)
    channels = [np.interp(pos,np.arange(len(stops)),v) for v in stops.T]
    return [QColor(*rgb) for rgb in np.rint(np.column_stack(channels)).astype(int).tolist()]


def _raster(image, colors, selected=-1):
    # A lookup rather than Qt's 8-bit palette keeps class 256 and above intact.
    palette = [0]+[col.rgba() for col in colors]
    if 0 <= selected < len(colors):
        palette[selected+1] = QColor(HIGHLIGHT).rgba()
    pixels = np.ascontiguousarray(np.array(palette,np.uint32)[image])
    rows,cols = pixels.shape
    return QImage(pixels.data,cols,rows,4*cols,QImage.Format_ARGB32).copy()


def _draw_mask(p,rect,mask,color):
    p.save()
    p.setRenderHint(QPainter.SmoothPixmapTransform,False)
    p.drawImage(rect,_raster(mask.astype(np.uint8),[color]))
    p.restore()


def _draw_classes(p,rect,grid,colors,selected,opacity,*,highlight_opacity=1.,
                  highlight_color=HIGHLIGHT):
    p.save()
    p.setOpacity(opacity)
    p.drawImage(rect,_raster(grid,colors))
    p.restore()
    if 0 <= selected < len(colors) and highlight_opacity > 0:
        _draw_mask(p,rect,grid==selected+1,_highlight_color(highlight_opacity,highlight_color))


def draw_map(p, box, data, field=None, *, dimensions=False, network=False, selected=-1,
             section=None, contours=None):
    p.save()
    p.setClipRect(box, Qt.IntersectClip)
    p.setRenderHint(QPainter.Antialiasing)
    p.fillRect(box,QColor('#f6f9fa'))
    west,south,east,north = data.extent
    width,height = east-west,north-south
    scale = min((box.width()-52)/width,(box.height()-82)/height)
    if scale <= 0:
        p.restore()
        return
    rect = QRectF(box.center().x()-width*scale/2,box.center().y()-height*scale/2,
                  width*scale,height*scale)
    paint_layers(p,rect,data,field,dimensions,network,selected,section,contours=contours)
    map_key(p,box,data,field,network,scale,backdrop=contours is not None)
    p.restore()


def mapped_rect(bounds, frame, scale, center):
    west,south,east,north = bounds
    return QRectF(frame.center().x()+(west-center[0])*scale,
                  frame.center().y()+(center[1]-north)*scale,(east-west)*scale,(north-south)*scale)


def paint_layers(p,rect,data,field,dimensions,network,selected,section,above=None,
                 backdrop=False,contours=None,perspective=False,*,highlight_opacity=1.,
                 highlight_color=HIGHLIGHT, threshold=None, emphasize_background=False,
                 profile=None, show_classes=True, classes=None):
    p.save()
    p.setRenderHint(QPainter.Antialiasing)
    west,south,east,north = data.extent
    scale = rect.width()/(east-west)
    def xy(pt):
        return QPointF(rect.left()+scale*(pt[0]-west),rect.top()+scale*(north-pt[1]))
    def path(points, color, size, style=Qt.SolidLine):
        if len(points)<2:
            return
        p.setPen(QPen(QColor(color),size,style,Qt.RoundCap,Qt.RoundJoin))
        p.setBrush(Qt.NoBrush)
        p.drawPolyline(QPolygonF([xy(a) for a in points]))
    field = field or data.distributions[0]
    highlight = _highlight_color(highlight_opacity,highlight_color)
    show_selection = highlight.alpha() > 0
    threshold_rows = set(threshold.indices) if threshold else set()
    backdrop_opacity = (.17 if perspective else .25) if emphasize_background else (
        .43 if perspective else .56)
    opacity = (.18 if dimensions or network else backdrop_opacity) if backdrop else (
        .34 if network else .8 if dimensions else 1.)
    if classes is not None and not backdrop:
        opacity = .55
    if network:
        result = data.official
        if result and result.picture:
            bounds = mapped_rect(result.bounds,rect,scale,((west+east)/2,(south+north)/2))
            p.setOpacity(.72 if backdrop else 1.)
            p.setRenderHint(QPainter.SmoothPixmapTransform,True)
            if bounds.width()<700 and not backdrop:
                for dx,dy in ((.6,0),(-.6,0),(0,.6),(0,-.6)):
                    p.drawImage(bounds.translated(dx,dy),result.picture)
            p.drawImage(bounds,result.picture)
            p.setRenderHint(QPainter.SmoothPixmapTransform,False)
            p.setOpacity(1.)
        if result and result.rows:
            transform = QTransform(scale,0,0,-scale,rect.left()-scale*west,rect.top()+scale*north)
            outline = QPen(QColor('#1e5361'),1.)
            for i,(shape,col) in enumerate(zip(result.paths,_ramp(len(result.rows),True))):
                col.setAlpha(155)
                polygon = transform.map(shape)
                p.fillPath(polygon,col)
                if show_selection and (selected==i or i in threshold_rows):
                    p.fillPath(polygon,highlight)
                p.strokePath(polygon,outline)
    elif show_classes:
        class_index = -1 if dimensions or above is not None else selected
        if classes is None:
            grid = field.image
            colors = ([QColor(c) for c in LANDFORM_COLORS] if field.name==GEOMORPHONS
                      else _ramp(len(field.area),False))
        else:
            grid, colors = classes
        selection_mask = None
        reveal_background = backdrop and emphasize_background
        if show_selection:
            if threshold is not None and threshold.mask is not None:
                selection_mask = threshold.mask
            elif above is not None:
                selection_mask = (grid>0)&(data.elevations>=above)
            elif reveal_background and 0 <= class_index < len(colors):
                selection_mask = grid==class_index+1
        if reveal_background and selection_mask is not None:
            # Paint the highlight over the backdrop without stacking two tints.
            grid = np.where(selection_mask,0,grid)
            class_index = -1
        _draw_classes(p,rect,grid,colors,class_index,opacity,
                      highlight_opacity=highlight_opacity,highlight_color=highlight_color)
        if selection_mask is not None:
            _draw_mask(p,rect,selection_mask,highlight)
    if contours is not None:
        from .morphology_contours import draw_contours
        bounds = mapped_rect(contours.extent,rect,scale,((west+east)/2,(south+north)/2))
        draw_contours(p,bounds,contours,basin_rect=rect,perspective=perspective)
    if network and result:
        for i,row in enumerate(result.rows):
            for line in row.lines:
                path(line,'#ffffff',3.6)
                path(line,'#06377a',2.2)
                if show_selection and (selected==i or i in threshold_rows):
                    path(line,highlight,2.2)
    for ring in data.outline:
        if backdrop:
            path(ring,'#ffffff',3.2)
        path(ring,_INK,1.5 if backdrop else 1.3)
    if dimensions:
        path(data.course,'#ffffff',3.6)
        path(data.course,'#0064bf',2.2)
        path([data.origin,data.far],'#1b2b3d',2.2,Qt.DashLine)
        endpoints = data.sections[data.widest][2:]
        path(endpoints,'#ffffff',4)
        path(endpoints,'#9b2859',2.6)
        if show_selection and section is not None and 0 <= section < len(data.sections):
            path(data.sections[section][2:],highlight,2.6)
        if show_selection:
            for index in threshold_rows:
                path(data.sections[index][2:],highlight,2.6)
        p.setPen(QPen(QColor('white'),1.8))
        p.setBrush(QColor('#9b2859'))
        pt = xy(data.high)
        p.drawPolygon(QPolygonF([pt+QPointF(0,-6),pt+QPointF(-6,5),pt+QPointF(6,5)]))
        p.setBrush(QColor(_INK))
        p.drawEllipse(xy(data.origin),4.,4.)
    if profile is not None:
        from .course_terrain_widget import CENTRAL_COLOR, FULL_COLOR, PROFILE_LINE_WIDTH
        full, central = profile
        path(full, 'white', PROFILE_LINE_WIDTH + 1.8)
        path(full, FULL_COLOR, PROFILE_LINE_WIDTH)
        path(central, CENTRAL_COLOR, PROFILE_LINE_WIDTH)
    p.setPen(QPen(QColor('white'),1.7))
    p.setBrush(QColor('#ed501c'))
    p.drawEllipse(xy(data.outlet),5.,5.)
    p.restore()


def map_key_rectangles(box):
    y = box.bottom()-40
    legend_width = box.width()*.44
    return (QRectF(box.right()-50,box.top()+4,44,44),
            QRectF(box.left(),y,min(170.,box.width()*.5),40),
            QRectF(box.right()-legend_width,y,legend_width,40))


def _vertical_key_box(box, width, height):
    top = box.bottom()-height-8.
    right = box.right()-8.
    if top < box.top()+52.:
        right -= 44.  # Leave the compass clear on very short viewports.
    return QRectF(right-width, top, width, height)


def _map_key_text(painter, x, y, text):
    """Outline only the letters so the terrain stays visible around them."""
    path = QPainterPath()
    path.addText(QPointF(x, y), painter.font(), text)
    painter.strokePath(path, QPen(QColor('white'), 2., Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    painter.fillPath(path, QColor(_INK))


def draw_vertical_ramp(painter, box, colors, minimum, maximum, *, title='', positions=None,
                       interpolate=False):
    """Place the low end at the bottom, with the numbers beside the ramp."""
    painter.save()
    painter.setRenderHint(QPainter.Antialiasing)
    _font(painter, 11)
    metrics = painter.fontMetrics()
    line_height = metrics.height()
    labels_width = max(metrics.horizontalAdvance(label) for label in (minimum, maximum))
    width = max(labels_width + 19., metrics.horizontalAdvance(title) + 2.)
    area = _vertical_key_box(box, width, min(160., box.height()-60.))
    start = area.top() + (line_height if title else 0.)
    bar = QRectF(area.left()+1., start+line_height/2., 11., area.bottom()-start-line_height)
    if interpolate:
        gradient = QLinearGradient(bar.bottomLeft(), bar.topLeft())
        for position, color in zip(positions, colors, strict=True):
            gradient.setColorAt(position, color)
        painter.fillRect(bar, gradient)
    else:
        if positions is None:
            positions = [index / len(colors) for index in range(len(colors)+1)]
        for index, (lower, upper) in enumerate(zip(positions, positions[1:])):
            y = bar.bottom()-upper*bar.height()
            height = (upper-lower)*bar.height()
            # A discrete class can contain only the exact maximum.
            height = max(2., height) if index == len(colors)-1 else height+.2
            painter.fillRect(QRectF(bar.left(), y, bar.width(), height), colors[index])
    painter.setPen(QPen(QColor('#78909a'), .65))
    painter.setBrush(Qt.NoBrush)
    painter.drawRect(bar)
    baseline_offset = (metrics.ascent()-metrics.descent())/2.
    label_x = bar.right()+5.
    if minimum:
        _map_key_text(painter, label_x, bar.bottom()+baseline_offset, minimum)
    _map_key_text(painter, label_x, bar.top()+baseline_offset, maximum)
    if title:
        _map_key_text(painter, area.left(), area.top()+metrics.ascent(), title)
    painter.restore()
    return area


def draw_vertical_classes(painter, box, entries, *, title='', selected=None):
    painter.save()
    painter.setRenderHint(QPainter.Antialiasing)
    labels = len(entries) + bool(title)
    available = box.height()-60.
    for size in (11, 10, 9, 8):
        _font(painter, size)
        metrics = painter.fontMetrics()
        row_height = metrics.height()+1.
        if row_height*labels <= available:
            break
    width = max([metrics.horizontalAdvance(title)+2.,
                 *(metrics.horizontalAdvance(label)+17. for label, _ in entries)])
    area = _vertical_key_box(box, width, row_height*labels)
    y = area.top()
    if title:
        _map_key_text(painter, area.left(), y+metrics.ascent(), title)
        y += row_height
    for index, (label, color) in enumerate(entries):
        swatch = QRectF(area.left()+1., y+(row_height-8.)/2., 9., 8.)
        painter.fillRect(swatch, color)
        if index == selected:
            painter.setPen(QPen(QColor(_INK), 1.))
            painter.setBrush(Qt.NoBrush)
            painter.drawRect(swatch.adjusted(-.5, -.5, .5, .5))
        _map_key_text(painter, swatch.right()+4., y+metrics.ascent(), label)
        y += row_height
    painter.restore()
    return area


def map_key(p,box,data,field,network,scale,perspective=None,backdrop=False,angle=0,*,draw_legend=None,
            class_key=None, free_basin=False):
    field = field or data.distributions[0]
    compass, ruler, legend = map_key_rectangles(box)
    if backdrop:
        p.fillRect(compass,QColor(255,255,255,215))
        shade = QColor(255,255,255,225)
        if not free_basin or perspective is None:
            p.fillRect(ruler,shade)
        if not free_basin:
            p.fillRect(legend,shade)
    p.setPen(QPen(QColor(_INK),2))
    center = QPointF(box.right()-28,box.top()+26)
    bearing = math.radians(angle)
    p.save()
    p.translate(center)
    p.rotate(angle)
    p.drawLine(QPointF(0,-8),QPointF(0,10))
    p.setBrush(QColor(_INK))
    p.drawPolygon(QPolygonF([QPointF(0,-8),QPointF(-3,-2),QPointF(3,-2)]))
    p.restore()
    _font(p,11,True)
    label = center+QPointF(15*math.sin(bearing),-15*math.cos(bearing))
    p.drawText(QRectF(label.x()-6,label.y()-7,12,14),Qt.AlignCenter,'N')
    x,y = box.left()+12,box.bottom()-18
    if perspective is None:
        target = box.width()*.21/scale
        unit = 10**math.floor(math.log10(target))
        dist = max(x*unit for x in (1,2,5) if x*unit<=target)
        p.drawLine(QPointF(x,y),QPointF(x+dist*scale,y))
        p.drawText(QRectF(x,y-20,110,17),Qt.AlignLeft,fmt(dist)+' m')
    elif not free_basin:
        p.drawText(QRectF(x,y-15,box.width()*.5,22),Qt.AlignLeft,
                   'MDT 3D · Z × '+fmt(perspective,2))
    if draw_legend is not None:
        _font(p, 11)
        drawn = draw_legend(p, box if free_basin else legend)
        if free_basin:
            legend = drawn
    elif network:
        _font(p,11,True)
        text = 'Pfafstetter · MITECO'
        if free_basin:
            legend = draw_vertical_classes(p, box, (), title=text)
        else:
            p.drawText(QRectF(box.center().x(),y-12,box.width()*.5-10,23),
                       Qt.AlignRight|Qt.AlignVCenter,text)
    elif field.name==GEOMORPHONS:
        if free_basin:
            entries = tuple((name, QColor(color)) for name, color in zip(LANDFORMS, LANDFORM_COLORS, strict=True))
            legend = draw_vertical_classes(p, box, entries, title=GEOMORPHONS)
        else:
            p.drawText(QRectF(box.center().x(),y-12,box.width()*.5-10,23),
                       Qt.AlignRight|Qt.AlignVCenter,GEOMORPHONS)
    else:
        if class_key is None:
            colors, minimum, maximum = _ramp(len(field.area), False), field.edges[0], field.edges[-1]
        else:
            colors, minimum, maximum = class_key
        minimum_label = format_decimal(minimum, '.2f') if free_basin and field.name == 'Altitud' else fmt(minimum)
        maximum_label = f'{fmt(maximum)} {field.unit}'
        if free_basin:
            legend = draw_vertical_ramp(p, box, colors, minimum_label, maximum_label)
        else:
            start = box.right()-box.width()*.42
            step = box.width()*.38/len(colors)
            for i,col in enumerate(colors):
                p.fillRect(QRectF(start+i*step,y-10,step+.2,8),col)
            _font(p,11)
            p.drawText(QRectF(start,y,84,17),Qt.AlignLeft,minimum_label)
            p.drawText(QRectF(start,y,step*len(colors),17),Qt.AlignRight,maximum_label)
    return tuple(rect for rect in (compass, ruler if not free_basin or perspective is None else None, legend)
                 if rect is not None)



class PlotHit:
    """Retain the exact coordinates last painted, also for the nonlinear curves."""
    def __init__(self,rect,points,bars,bar_edges=None):
        self.rect,self.points,self.bars = rect,points,bars
        self.bar_edges = bar_edges

    def index(self,pos):
        if not self.rect.adjusted(-3,-4,3,4).contains(QPointF(pos)):
            return None
        if self.bars:
            n = len(self.points)
            if self.bar_edges is not None:
                return max(0, min(n-1, int(self.bar_edges.searchsorted(pos.x(), side='right')) - 1))
            return max(0,min(n-1,int((pos.x()-self.rect.left())*n/self.rect.width())))
        return min(range(len(self.points)),key=lambda i:
                   (self.points[i].x()-pos.x())**2+(self.points[i].y()-pos.y())**2)


def axis_ticks(low,high,target):
    """Integer tick labels in a declared power-of-ten unit, never rounded data."""
    raw = (high-low)/max(1,target)
    if high-low >= 4:
        raw = max(1.,raw)
    decade = 10.**math.floor(math.log10(raw))
    step = min((m*decade for m in (1,2,5,10)),key=lambda x:abs(x-raw))
    exponent = min(0,round(math.log10(decade)))
    if step >= 1:
        exponent = 0
    elif step >= 10*decade:
        exponent += 1
    if step >= 10000:
        exponent = 3
    scale = 10.**exponent
    suffix = ('  × 10'+str(exponent).translate(str.maketrans('-0123456789','⁻⁰¹²³⁴⁵⁶⁷⁸⁹'))
              if exponent else '')
    start = math.ceil(low/step-1e-8)
    end = math.floor(high/step+1e-8)
    ticks = [(i*step,str(round(i*step/scale))) for i in range(start,end+1)]
    return ticks,suffix,step


def _altitude_ticks(edges):
    """Keep class limits exact and reserve the decimal for the two end labels."""
    if edges[0] == edges[-1]:
        return [(edges[0], format_decimal(edges[0], '.1f'))]
    return [(v, format_decimal(v, '.1f' if i in (0, len(edges)-1) else '.0f'))
            for i, v in enumerate(edges)]


def _axes(p,box,x_range,y_range,x_title,y_title,categorical,count,*,label_y_minimum=False,
          altitude_edges=None):
    left,right = x_range
    bottom,top = y_range
    _font(p,12,True)
    title_height = p.fontMetrics().height()
    _font(p,11)
    metrics = p.fontMetrics()
    tick_height = metrics.height()
    top_margin = tick_height/2+2
    bottom_margin = tick_height+title_height+8
    available_height = box.height()-top_margin-bottom_margin
    yticks,yunit,ystep = axis_ticks(bottom,top,available_height/(tick_height+4))
    displayed_y_step = abs(int(yticks[1][1]) - int(yticks[0][1])) if len(yticks) > 1 else 1
    if label_y_minimum:
        gap = (top-bottom)*(tick_height+2)/max(1.,available_height)
        yticks = [(bottom,fmt(bottom))] + [(value,fmt(value)) for value,_ in yticks if value-bottom >= gap]
        yunit = ''
    y_width = max((metrics.horizontalAdvance(label) for _,label in yticks),default=0)
    rect = box.adjusted(title_height+y_width+12,top_margin,-8,-bottom_margin)

    def x(v):
        return rect.left()+rect.width()*(v-left)/(right-left)
    def y(v):
        return rect.bottom()-rect.height()*(v-bottom)/(top-bottom)
    if altitude_edges is not None:
        xticks,xunit,xstep = _altitude_ticks(altitude_edges),'',None
        end_width = metrics.horizontalAdvance(xticks[-1][1])
        end_left = min(box.right()-end_width-2, x(xticks[-1][0])-end_width/2)
    elif categorical:
        width = metrics.horizontalAdvance(str(count))+10
        xstep = max(1,math.ceil(count*width/rect.width()))
        xticks,xunit = [(i,str(i)) for i in range(1,count+1,xstep)],''
    else:
        density = rect.width()/29
        xticks,xunit,xstep = axis_ticks(left,right,density)
        width = max((metrics.horizontalAdvance(label) for _,label in xticks),default=0)+8
        if width > rect.width()*xstep/(right-left):
            xticks,xunit,xstep = axis_ticks(left,right,rect.width()/(width*1.2))
    for ticks,step,low,high,horizontal in ((xticks,xstep,left,right,True),
                                            (yticks,ystep,bottom,top,False)):
        last_right = box.left()-4
        last_label = None
        for value,label in ticks:
            if horizontal:
                w = metrics.horizontalAdvance(label)
                cx = min(box.right()-w/2-2,x(value))
                if (altitude_edges is not None and value not in (left, right)
                        and (cx+w/2+4 > end_left or label == last_label)):
                    continue
                if cx-w/2 < last_right+4 and not (altitude_edges is not None and value == left):
                    continue
                last_right = cx+w/2
                last_label = label
            p.setPen(QPen(QColor('#dce7ea'),.8))
            if horizontal:
                p.drawLine(QPointF(x(value),rect.top()),QPointF(x(value),rect.bottom()))
            else:
                p.drawLine(QPointF(rect.left(),y(value)),QPointF(rect.right(),y(value)))
            p.setPen(QColor(_INK))
            if horizontal:
                p.drawText(QRectF(cx-w/2-1,rect.bottom()+4,w+2,tick_height),Qt.AlignCenter,label)
            else:
                p.drawText(QRectF(rect.left()-y_width-6,y(value)-tick_height/2,y_width,tick_height),
                           Qt.AlignVCenter|Qt.AlignRight,label)
        p.setPen(QPen(QColor('#668291'),1))
        if horizontal and (categorical or altitude_edges is not None):
            for value,_ in ticks:
                p.drawLine(QPointF(x(value),rect.bottom()),QPointF(x(value),rect.bottom()+5))
            continue
        displayed_step = displayed_y_step
        if horizontal:
            displayed_step = abs(int(ticks[1][1])-int(ticks[0][1])) if len(ticks)>1 else 1
        divisions = 5 if displayed_step%5==0 else 2 if displayed_step%2==0 else 1
        for i in range(math.ceil(low/step*divisions-1e-8),math.floor(high/step*divisions+1e-8)+1):
            value = i*step/divisions
            length = 5 if i%divisions==0 else 2
            if horizontal:
                p.drawLine(QPointF(x(value),rect.bottom()),QPointF(x(value),rect.bottom()+length))
            else:
                p.drawLine(QPointF(rect.left()-length,y(value)),QPointF(rect.left(),y(value)))
    p.drawPolyline(QPolygonF([rect.topLeft(),rect.bottomLeft(),rect.bottomRight()]))
    _font(p,12,True)
    p.drawText(QRectF(rect.left(),rect.bottom()+tick_height+5,rect.width(),title_height),
               Qt.AlignCenter,x_title+xunit)
    p.save()
    p.translate(box.left()+title_height/2+2,rect.center().y())
    p.rotate(-90)
    title = y_title+yunit
    while p.fontMetrics().horizontalAdvance(title)>rect.height()+10 and p.font().pixelSize()>8:
        _font(p,p.font().pixelSize()-1,True)
    p.drawText(QRectF(-rect.height()/2-8,-title_height/2,rect.height()+16,title_height),Qt.AlignCenter,title)
    p.restore()
    return rect,x,y


def draw_plot(p, box, data, analysis, mode, field, selected=-1, relative=False, metric='', *,
              highlight_opacity=1., highlight_color=HIGHLIGHT, threshold=None):
    p.save()
    try:
        p.setRenderHint(QPainter.Antialiasing)
        p.fillRect(box,QColor('white'))
        highlight = _highlight_color(highlight_opacity,highlight_color)
        show_selection = highlight.alpha() > 0
        network = mode==MODE
        forms = mode==GEOMORPHONS
        bars = network or field is not None
        error = 'No hay subcuencas disponibles.' if data.official else 'Abre Pfafstetter para consultar el MITECO.'
        lower = 0.
        outlet_reference = False
        altitude_edges = bar_edges = None
        if mode=='Hipsometría':
            curve = curve_plot_data(analysis,relative,outlet_data=getattr(data,'outlet_hypsometry',None))
            outlet_reference = curve['outlet_reference']
            error = curve['reason']
            values = np.asarray(curve['y'])
            xs = np.asarray(curve['x'])
            if curve['available']:
                if relative:
                    xs,values = xs*100,values*100
                    x_title,y_title = 'Superficie acumulada (%)','Cota relativa (%)'
                else:
                    xs = xs*curve['x_scale']
                    x_title,y_title = curve['x_label'].replace('Área acumulada por encima de la cota','Superficie acumulada'),'Altitud (m)'
                left,right = xs[0],xs[-1]
                lower = min(values)
        elif mode=='Dimensiones':
            values = [s[1]/(1000 if metric=='Anchura (km)' else 1) for s in data.sections]
            xs = [s[0] for s in data.sections]
            left,right = xs[0],xs[-1]
            x_title,y_title = 'Distancia longitudinal (m)',metric or 'Anchura (m)'
        elif network:
            rows = data.official.rows if data.official else ()
            values = [row.inside_m2/1e4 for row in rows]
            if metric==METRICS[1]:
                values = [100*row.inside_m2/data.area for row in rows]
            elif metric==METRICS[2]:
                values = [row.length_m for row in rows]
                if rows and not any(values):
                    values = []
                    error = 'Sin longitud de cauce oficial dentro de la divisoria.'
            left,right = .5,len(values)+.5
            x_title,y_title = 'N.º de fila de la subcuenca',metric or METRICS[0]
        elif forms:
            values = field.area if field and field.valid_m2 else []
            if len(values) and metric=='Área (ha)':
                values = values/1e4
            elif len(values) and metric=='% válido':
                values = 100*values/field.valid_m2
            left,right = .5,len(LANDFORMS)+.5
            x_title = 'Código de la forma (véase tabla)'
            y_title = 'Área válida (%)' if metric=='% válido' else metric or 'Área (m²)'
            error = 'Sin superficies clasificadas.'
        else:
            values = 100*field.area/field.valid_m2
            if metric in ('Área (ha)','Área (m²)'):
                values = field.area/(1e4 if metric=='Área (ha)' else 1.)
            left,right = field.edges[0],field.edges[-1]
            if mode == 'Altitud' and getattr(field, 'samples', None) is not None:
                altitude_edges = field.edges
            x_title = field.name+' ('+field.unit+')'
            y_title = 'Área válida (%)' if metric in ('','% válido') else metric
        if not len(values) or box.width()<100 or box.height()<65:
            _font(p,11)
            p.drawText(box,Qt.AlignCenter|Qt.TextWordWrap,error)
            return None
        if right <= left:
            left,right = left-.5,left+.5
        top = max(values)
        if top <= lower:
            lower,top = (lower if outlet_reference else top-.5),top+.5
        if not bars:
            margin = .04*(top-lower)
            top += margin
            if mode=='Hipsometría' and not outlet_reference:
                lower -= margin
        else:
            top += (top-lower)*.04
        rect,x,y = _axes(p,box,(left,right),(lower,top),x_title,y_title,network or forms,len(values),
                        label_y_minimum=outlet_reference, altitude_edges=altitude_edges)
        marked = set(threshold.indices) if threshold else set()
        if 0 <= selected < len(values):
            marked.add(selected)
        if not bars:
            points = [QPointF(x(t),y(v)) for t,v in zip(xs,values)]
            p.setPen(QPen(QColor('#007a80'),2))
            p.drawPolyline(QPolygonF(points))
            if mode=='Dimensiones' and 0 <= data.widest < len(points):
                marker = points[data.widest]
                widest = QColor('#9b2859')
                p.setPen(QPen(widest,1,Qt.DashLine))
                p.drawLine(marker,QPointF(marker.x(),rect.bottom()))
                p.drawLine(marker,QPointF(rect.left(),marker.y()))
                p.setPen(QPen(QColor('white'),1.6))
                p.setBrush(widest)
                p.drawEllipse(marker,5.,5.)
            if show_selection:
                p.setPen(Qt.NoPen)
                p.setBrush(highlight)
                for index in marked:
                    p.drawEllipse(points[index],5.,5.)
        else:
            step = rect.width()/len(values)
            colors = ([QColor(c) for c in LANDFORM_COLORS] if forms else _ramp(len(values),network))
            if altitude_edges is not None and altitude_edges[0] < altitude_edges[-1]:
                bar_edges = x(altitude_edges)
            points, bars_drawn = [], []
            for i,v in enumerate(values):
                start = bar_edges[i] if bar_edges is not None else rect.left()+i*step
                span = bar_edges[i+1]-start if bar_edges is not None else step
                gap = max(1.,(span-95)/2) if network and span>95 else min(1.,span*.12)
                pt = QPointF(start+span/2,y(v))
                points.append(pt)
                bar = QRectF(start+gap, pt.y(), max(1.,span-2*gap), rect.bottom()-pt.y())
                bars_drawn.append(bar)
                p.fillRect(bar, colors[i])
            if show_selection:
                # Keep the existing one-pixel marker legible for narrow bins.
                if step < 1.:
                    p.setRenderHint(QPainter.Antialiasing,False)
                for index in marked:
                    bar = bars_drawn[index]
                    bar.setTop(min(bar.top(),rect.bottom()-2.))
                    p.fillRect(bar,highlight)
        if threshold and show_selection:
            value = threshold.value
            guide = QColor('#846816')
            guide.setAlpha(highlight.alpha())
            p.setPen(QPen(guide,1.8,Qt.DashLine))
            if mode=='Hipsometría' and relative:
                value = 100*(value-curve['zmin_m'])/(curve['zmax_m']-curve['zmin_m'])
            if not bars or network or forms:
                if lower <= value <= top:
                    p.drawLine(QPointF(rect.left(),y(value)),QPointF(rect.right(),y(value)))
            elif left <= value <= right:
                p.drawLine(QPointF(x(value),rect.top()),QPointF(x(value),rect.bottom()))
        return PlotHit(rect,points,bars,bar_edges)
    finally:
        p.restore()


def export_csv(path, data, analysis):
    with Path(path).open('w',encoding='utf-8-sig',newline='') as stream:
        writer = csv.writer(stream,delimiter=';')
        def line(*values):
            writer.writerow([fmt(n,9) if isinstance(n,float) else n for n in values])
        line('Cierre X (m)','Cierre Y (m)','MDT (m)','Umbral de red (m²)')
        line(*data.outlet,analysis.cell_width,data.threshold)
        line('Parámetro','Unidad','Valor','Criterio')
        for row in data.dimensions:
            line(*row)
        for field in data.distributions:
            line(field.name,field.unit,'Desde','Hasta','Área (m²)','Superficie válida (%)')
            for i,v in enumerate(field.area):
                line(field.name,field.unit,field.edges[i],field.edges[i+1],v,100*v/field.valid_m2)
        if data.geomorphons is not None:
            forms = data.geomorphons
            line(GEOMORPHONS,scale_description(analysis))
            line('Código','Forma','Área (m²)','Superficie válida (%)')
            for i,(name,area) in enumerate(zip(LANDFORMS,forms.area),1):
                line(i,name,area,100*area/forms.valid_m2 if forms.valid_m2 else None)
        line('Área relativa acumulada por encima','Cota (m)')
        curve = hypsometric_curve(data,analysis)
        for pair in zip(curve.get('fraction',[]),curve.get('elevation_m',[])):
            line(*pair)
        line('Pfafstetter modificado · MITECO','Cuenca principal en el cierre',
             data.official.principal if data.official else 'Sin consultar')
        if data.official:
            line('Subcuenca de tramo en el cierre',data.official.subbasin)
            if data.official.notice:
                line('Aviso',data.official.notice)
            line('Fila','Nombre','Río','Subcuenca de tramo','Contiene cierre','Área oficial (km²)',
                 'Área en la divisoria (m²)','% de la divisoria','Cauce en la divisoria (m)')
            for i,row in enumerate(data.official.rows,1):
                line(i,row.name,row.river,row.code,'Sí' if row.outlet else 'No',row.area_km2,
                     row.inside_m2,100*row.inside_m2/data.area,row.length_m)
        line('Distancia al origen (m)','Ancho (m)','X1','Y1','X2','Y2')
        for x,w,a,z in data.sections:
            line(x,w,*a,*z)


def _pdf(path,data,analysis,contours=None):
    pdf = QPdfWriter(str(path))
    pdf.setResolution(120)
    pdf.setTitle('Morfología de la cuenca · HidroCAUMAX')
    p = QPainter(pdf)
    if not p.isActive():
        raise OSError('No se puede crear el informe.')
    try:
        p.setWindow(0,0,840,1188)
        def header(title,page):
            if page>1 and not pdf.newPage():
                raise OSError('No se pudo completar el informe.')
            _font(p,15,True)
            p.drawText(28,33,'HidroCAUMAX    /    Morfología de la cuenca')
            p.drawText(775,33,f'{page} / {4 if data.geomorphons is not None else 3}')
            _font(p,27,True)
            p.drawText(28,77,title)
            _font(p,14)
            p.drawText(28,108,f'MDT {fmt(analysis.cell_width)} m     ·     Cierre de cálculo   X {fmt(data.outlet[0])}    Y {fmt(data.outlet[1])}     ·     Área {fmt(data.area/1e6,6)} km²')
        header('Forma, dimensiones y relieve',1)
        draw_map(p,QRectF(25,125,790,316),data,dimensions=True,contours=contours)
        _font(p,13)
        p.drawText(30,464,'● Cierre naranja     ▲ Cota máxima     Azul · curso principal     Discontinua · eje     Granate · anchura máxima')
        p.drawText(QRectF(30,480,778,72),Qt.TextWordWrap,data.note)
        for i,(name,unit,value,definition) in enumerate(data.dimensions):
            y=560+21*i
            if i%2==0:
                p.fillRect(QRectF(24,y-15,792,21),QColor('#ecf3f5'))
            _font(p,13)
            p.drawText(30,y,name)
            p.drawText(QRectF(237,y-15,134,19),Qt.AlignRight|Qt.AlignVCenter,fmt(value,5)+' '+unit)
            _font(p,11)
            p.drawText(QRectF(382,y-14,431,18),Qt.AlignVCenter|Qt.AlignLeft,definition)
        header('Frecuencias de altitud, pendiente y rugosidad',2)
        if contours is not None:
            _font(p,13)
            p.drawText(28,127,'Equidistancia de las curvas de nivel del visor: '+fmt(contours.interval)+' m')
        for index,field in enumerate(data.distributions):
            top=148+327*index
            _font(p,17,True)
            p.drawText(28,top,field.name+'  ·  '+str(len(field.area))+(' intervalos' if len(field.area)>1 else ' intervalo')+
                       (' de '+fmt(field.width)+' '+field.unit if field.width else ' (automático)'))
            draw_map(p,QRectF(25,top+14,380,236),data,field,contours=contours)
            draw_plot(p,QRectF(413,top+14,400,236),data,analysis,field.name,field)
            _font(p,14)
            p.drawText(29,top+278,f'Media {fmt(field.mean)} {field.unit}    ·    Desviación típica {fmt(field.deviation)} {field.unit}    ·    Cobertura válida {fmt(100*field.valid_m2/data.area,2)} %')
        header('Hipsometría y clasificación Pfafstetter del MITECO',3)
        draw_plot(p,QRectF(25,132,790,330),data,analysis,'Hipsometría',None)
        draw_map(p,QRectF(25,483,380,320),data,network=True,contours=contours)
        draw_plot(p,QRectF(410,483,400,320),data,analysis,MODE,None)
        _font(p,14,True)
        result = data.official
        title = 'Consulta Pfafstetter en Morfología para incluir los datos del MITECO.'
        if result:
            title = '   /   '.join(filter(None,(result.principal,result.subbasin))) or 'Sin identificación en el cierre.'
        p.drawText(28,835,p.fontMetrics().elidedText(title,Qt.ElideRight,780))
        if result:
            _font(p,12)
            if result.notice:
                p.drawText(QRectF(28,843,780,45),Qt.TextWordWrap,result.notice)
            p.drawText(28,905,'Fila         Río                                              Código del río         Subcuenca                Área (ha)        Cauce (m)')
            for i,row in enumerate(result.rows[:10],1):
                vals = (str(i),row.name,row.river,row.code,fmt(row.inside_m2/1e4,5),fmt(row.length_m,2))
                for x,width,value in zip((28,80,303,446,605,706),(50,218,140,155,96,103),vals):
                    p.drawText(x,908+i*19,p.fontMetrics().elidedText(value,Qt.ElideRight,width))
            p.drawText(28,1125,'Superficie y longitud recortadas a la divisoria. El CSV incluye todas las filas y el área oficial.')
        _font(p,12)
        p.drawText(28,1164,'Fuente · MITECO, clasificación Pfafstetter modificada. El umbral D8 solo afecta a los indicadores locales.')
        if data.geomorphons is not None:
            forms = data.geomorphons
            header('Geomorphons · Formas del relieve',4)
            _font(p,13)
            p.drawText(28,135,scale_description(analysis))
            draw_map(p,QRectF(25,160,790,480),data,forms,contours=contours)
            draw_plot(p,QRectF(25,657,485,310),data,analysis,GEOMORPHONS,forms,metric='Área (ha)')
            _font(p,14,True)
            p.drawText(530,691,'Código y forma')
            p.drawText(733,691,'Área (ha)')
            for i,(name,area) in enumerate(zip(LANDFORMS,forms.area),1):
                y = 691+24*i
                _font(p,13)
                p.fillRect(QRectF(531,y-10,11,11),QColor(LANDFORM_COLORS[i-1]))
                p.drawText(550,y,f'{i} · {name}')
                p.drawText(733,y,fmt(area/1e4,5))
    finally:
        p.end()


def export(path,data,analysis,contours=None):
    path = Path(path)
    with TemporaryDirectory(dir=path.parent) as temp:
        target = Path(temp)/path.name
        if path.suffix.lower()=='.pdf':
            _pdf(target,data,analysis,contours)
        else:
            export_csv(target,data,analysis)
        target.replace(path)
