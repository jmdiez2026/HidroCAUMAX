// Read the single-band, tiled Float32 GeoTIFFs written by satellite_output._write.
// Only the selected file is read. No remote TIFF, sidecar or XML resource is opened.
async function import3dProduct(file, key, gridInfo, zone) {
  const rain = key === 'h40b';
  const label = rain ? 'Meteosat H40B' : 'Sentinel 1-SSM';
  function check(ok, message) {
    if (!ok) throw Error(message || 'GeoTIFF incompleto o incompatible. Usa el archivo original de Satélite.');
  }
  check(rain || key === 'ssm', 'Producto desconocido.');
  check(file && file.size >= 16 && file.size <= 16*1024*1024, 'Selecciona un GeoTIFF de hasta 16 MB.');
  check(typeof DecompressionStream !== 'undefined', 'Este navegador no permite descomprimir el GeoTIFF.');
  const {width: W, height: H, gt} = gridInfo;
  const {width, height} = zone;
  check([W,H,width,height].every(n=>Number.isInteger(n) && n>0 && n<=8192) &&
        width*height <= 4194304 && gt.length===6 && gt.every(Number.isFinite) &&
        gt[1]>0 && gt[5]<0 && gt[2]===0 && gt[4]===0, 'Malla de Vista 3D no válida.');

  const view = new DataView(await file.arrayBuffer());
  const u16 = p => view.getUint16(p,true), u32 = p => view.getUint32(p,true);
  check(view.byteLength === file.size && u16(0)===0x4949 && u16(2)===42);
  const dir=u32(4), tags=new Map();
  check(dir>=8 && dir+2<=file.size);
  const count=u16(dir);
  check(count<=128 && dir+6+count*12<=file.size);
  for(let i=0; i<count; i++){
    const p=dir+2+i*12;
    check(!tags.has(u16(p)));
    tags.set(u16(p),p);
  }
  function field(id, types, max){
    const p=tags.get(id);
    check(p && types.includes(u16(p+2)));
    const type=u16(p+2), n=u32(p+4), stride=({2:1,3:2,4:4,12:8})[type];
    const start=n*stride<=4 ? p+8 : u32(p+8);
    check(n>0 && n<=max && start+n*stride<=file.size);
    if(type===2){
      const bytes=new Uint8Array(view.buffer,start,n);
      check(bytes[n-1]===0);
      return new TextDecoder().decode(bytes.subarray(0,n-1));
    }
    return Array.from({length:n},(_,i)=>{
      const offset=start+i*stride;
      return type===3 ? u16(offset) : type===4 ? u32(offset) : view.getFloat64(offset,true);
    });
  }
  const number = id => field(id,[3,4],1)[0];
  const cols=number(256), rows=number(257), tw=number(322), th=number(323);
  check(cols && rows && cols<=4096 && rows<=4096 && tw===256 && th===256 &&
        number(258)===32 && number(277)===1 && number(339)===3 &&
        [8,32946].includes(number(259)) && number(317)===3 && !tags.has(34264));
  const xml=field(42112,[2],65536), meta=new Map();
  check(xml.startsWith('<GDALMetadata>') && xml.trimEnd().endsWith('</GDALMetadata>'));
  for(const [,name,value] of xml.matchAll(/<Item name="([A-Z_]+)">([^<]*)<\/Item>/g)){
    check(!meta.has(name));
    meta.set(name,value);
  }
  check(!meta.has('DATE_A') && !meta.has('DATE_B'), 'Selecciona una observación A o B. La diferencia B − A no es una toma.');
  check(meta.get('HIDROCAUMAX_PRODUCT')==='SATELLITE' &&
        meta.get('PRODUCT_ID')===(rain?'h40b':'s1_ssm') &&
        meta.get('VARIABLE')===(rain?'H40B (mm/h)':'SSM (%)'),
        'Selecciona una imagen de '+label+' descargada desde Satélite de HidroCAUMAX.');
  const date=meta.get('DATE_UTC');
  const valid=rain ? /^\d{4}-\d\d-\d\dT\d\d:\d\dZ$/ : /^\d{4}-\d\d-\d\d$/;
  const stamp=rain ? date : date+'T00:00Z';
  check(valid.test(date) && Number.isFinite(Date.parse(stamp)) &&
        new Date(stamp).toISOString().slice(0,16)+'Z'===stamp, 'Fecha UTC del producto no válida.');

  const keys=field(34735,[3],512), projection=new Map();
  check(keys[0]===1 && keys.length===4*(1+keys[3]));
  for(let k=4; k<keys.length; k+=4){
    if(keys[k+1]===0 && keys[k+2]===1) projection.set(keys[k],keys[k+3]);
  }
  check(projection.get(3072)===25830 && projection.get(1025)===1 &&
        (!projection.has(3076) || projection.get(3076)===9001),
        'La vista usa ETRS89 / UTM 30N (EPSG:25830). Carga esta capa en QGIS y vuelve a generar Vista 3D.');
  const [dx,dy]=field(33550,[12],3);
  const [x,y,,west,north]=field(33922,[12],6);
  check([west,north,dx,dy].every(Number.isFinite) && dx>0 && dy>0 && !x && !y &&
        field(42113,[2],32)==='-9999');
  const across=Math.ceil(cols/tw), tiles=across*Math.ceil(rows/th);
  const offsets=field(324,[3,4],tiles), sizes=field(325,[3,4],tiles);
  check(offsets.length===tiles && sizes.length===tiles);
  const raster = new Float32Array(cols*rows);
  const word = new DataView(new ArrayBuffer(4));
  for(let i=0; i<tiles; i++){
    const start=offsets[i], end=start+sizes[i];
    check(start>=8 && sizes[i]>0 && sizes[i]<=tw*th*5 && end<=file.size);
    const stream=file.slice(start,end).stream().pipeThrough(new DecompressionStream('deflate'));
    const reader=stream.getReader(), tile=new Uint8Array(tw*th*4);
    let length=0;
    try {
      for(;;){
        const {done,value}=await reader.read();
        if(done)break;
        if(length+value.length>tile.length){await reader.cancel();throw Error();}
        tile.set(value,length);
        length+=value.length;
      }
    } catch { throw Error('Bloque comprimido del GeoTIFF dañado.'); }
    check(length===tile.length);
    const left=i%across*tw, top=Math.floor(i/across)*th;
    // TIFF Predictor 3 differences continue across the four byte planes of
    // a scanline. Planes start with the most significant byte of each float.
    for(let r=0; r<th && top+r<rows; r++){
      const base=r*tw*4;
      for(let j=base+1; j<base+4*tw; j++)tile[j]+=tile[j-1];
      for(let c=0; c<tw && left+c<cols; c++){
        for(let b=0;b<4;b++)word.setUint8(b,tile[base+b*tw+c]);
        const v=word.getFloat32(0,false);
        raster[(top+r)*cols+left+c]=(v>=0 && v<=(rain?200:100)) ? v : NaN;
      }
    }
  }
  // Sample the centre of each destination pixel over the exact DEM bounds.
  const values = new Float32Array(width*height).fill(NaN);
  const stepX=W*gt[1]/width, stepY=H*gt[5]/height;
  for(let j=0; j<height; j++){
    const r=Math.floor((north-(gt[3]+(j+.5)*stepY))/dy);
    if(r<0 || r>=rows)continue;
    for(let i=0; i<width; i++){
      const c=Math.floor((gt[0]+(i+.5)*stepX-west)/dx);
      if(c>=0 && c<cols)values[j*width+i]=raster[r*cols+c];
    }
  }
  check(values.some(Number.isFinite), 'No hay datos válidos de '+label+' en esta vista. Comprueba la cuenca.');
  return {date,values};
}
