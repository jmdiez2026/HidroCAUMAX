"""Shared display ranges for the viewer, QGIS and the local interpretation report."""
# Use the same fixed scale on both dates, even if only one image contains a forest.
INDEX = ((-1., '#294277'), (0., '#b17a50'), (.2, '#f2d594'), (.45, '#a9ce79'),
         (.7, '#30965b'), (1., '#06472e'))
WATER = ((-1., '#77361b'), (-.5, '#d58a45'), (0., '#f2eed2'), (.35, '#6bb5b6'),
         (.7, '#226f99'), (1., '#12395e'))
DELTA = ((-2., '#882816'), (-.35, '#c34a24'), (-.1, '#f5ae73'), (0., '#faf9f2'),
         (.1, '#85cdc3'), (.35, '#007d79'), (2., '#003e48'))
BARE = ((-1., '#16472b'), (-.3, '#4e9a5c'), (0., '#f1efcf'), (.3, '#c48445'), (1., '#74360c'))
SOIL = ((0., '#87431a'), (25., '#d5a862'), (50., '#eff3d8'), (75., '#4bafd3'), (100., '#11458c'))
RATE = ((0., '#eff4f7'), (.1, '#7bcbfa'), (1., '#4279cd'), (5., '#00a666'), (10., '#abdb34'),
        (20., '#ffde29'), (40., '#fb871a'), (60., '#d82426'), (100., '#9c2995'), (200., '#430942'))


RADAR_PPI = ((12, '0000fc'), (18, '0094fc'), (24, '00fcfc'), (30, '438323'),
        (36, '00c000'), (42, '00ff00'), (48, 'ffff00'), (54, 'ffbb00'),
        (60, 'ff7f00'), (66, 'ff0000'), (72, 'c8005a'))
RADAR_RAIN = ((.5, '001eff'), (1, '0064ff'), (2, '0087ff'), (4, '00b4ff'), (8, '438323'),
         (16, '00d200'), (32, 'ffbb00'), (64, 'ff7f00'), (128, 'ff0000'), (256, 'ff00ff'))


def palette(product, difference=False):
    rain = product.startswith(('opera_', 'euradclim_'))
    if difference:
        if product == 's2_nbr':
            return tuple((-value, color) for value, color in reversed(DELTA))
        limit = (200. if rain else {'h40b': 200., 's1_ssm': 100.}.get(product))
        if limit:
            return tuple((limit * value / 2., color) for value, color in DELTA)
        return DELTA
    if rain:
        return RATE
    return {'s2_ndmi': WATER, 's2_bsi': BARE, 's1_ssm': SOIL, 'h40b': RATE}.get(product, INDEX)
