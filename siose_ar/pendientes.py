"""Pendiente SNCZI: MDT métrico, sin remuestreo; NoData conservado."""
def clasificar_pendiente(p):
    import math
    if not math.isfinite(p) or p < 0:
        return None
    return 1 if p < 3.0 else 2

def generar_pendientes(mdt, salida, reclasificada):
    from osgeo import gdal, osr
    import numpy as np
    ds = gdal.Open(mdt)
    if ds is None:
        raise ValueError("MDT no accesible")
    srs = osr.SpatialReference(wkt=ds.GetProjection())
    if not srs.IsProjected() or abs(srs.GetLinearUnits()-1)>1e-8:
        raise ValueError("Se requiere MDT proyectado en metros y cotas en metros")
    slope = gdal.DEMProcessing(salida, ds, "slope", slopeFormat="percent", computeEdges=False)
    if slope is None:
        raise RuntimeError("No se pudo calcular la pendiente")
    band = slope.GetRasterBand(1)
    out = gdal.GetDriverByName("GTiff").Create(reclasificada, slope.RasterXSize, slope.RasterYSize, 1, gdal.GDT_Byte, options=["COMPRESS=LZW","TILED=YES"])
    out.SetGeoTransform(slope.GetGeoTransform())
    out.SetProjection(slope.GetProjection())
    ob = out.GetRasterBand(1)
    ob.SetNoDataValue(0)
    nodata = band.GetNoDataValue()
    for y in range(0,slope.RasterYSize,256):
        a = band.ReadAsArray(0,y,slope.RasterXSize,min(256,slope.RasterYSize-y))
        valid = np.isfinite(a) & (a>=0)
        if nodata is not None:
            valid &= a!=nodata
        b = np.where(valid,np.where(a<3,1,2),0).astype("uint8")
        ob.WriteArray(b,0,y)
    out.FlushCache()
    out = None
    slope = None
    return salida,reclasificada
