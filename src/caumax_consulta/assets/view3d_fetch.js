// Read only full-resolution Sentinel-2 L2A COG tiles intersecting this DEM.
// The browser only needs its native Fetch, Canvas and compression APIs.
async function fetch3dScene(items, data3D, signal, progress = () => {}) {
  const {gridInfo, zones} = data3D;
  const {width: W, height: H, gt} = gridInfo;
  const fine = zones.ndvi, coarse = zones.ndmi;
  if (!Array.isArray(items) || !items.length || items.length > 60 ||
      ![W,H].every(n => Number.isInteger(n) && n > 0 && n <= 8192) || W*H > 20000000 ||
      gt.length !== 6 || !gt.every(Number.isFinite) || ![.5, 2, 5, 25].includes(gt[1]) || gt[5] !== -gt[1] || gt[2] || gt[4] ||
      ![fine.width,fine.height,coarse.width,coarse.height].every(n => Number.isInteger(n) && n > 0 && n <= 2048))
    throw Error('La malla de Vista 3D o las teselas de Sentinel-2 no son válidas.');
  if (typeof CompressionStream === 'undefined' || typeof DecompressionStream === 'undefined')
    throw Error('Este navegador no permite descomprimir Sentinel-2. Actualiza Chrome o Edge.');
  const bucket = 'https://sentinel-cogs.s3.us-west-2.amazonaws.com/sentinel-s2-l2a-cogs/';
  const names = {scl:'SCL', nir:'B08', red:'B04', green:'B03', blue:'B02', swir16:'B11', swir22:'B12'};
  const controller = new AbortController();
  const cancel = () => controller.abort();
  function check() {
    if (signal?.aborted || controller.signal.aborted) throw new DOMException('Descarga cancelada.', 'AbortError');
  }
  function ensure(ok, text = 'Formato GeoTIFF incompatible en Sentinel-2.') {
    if (!ok) throw Error(text);
  }
  function bandAsset(item, key) {
    const asset = item.assets[key], href = asset.href;
    const match = typeof href === 'string' && href.startsWith(bucket) &&
      /^(\d{1,2})\/[A-Z]\/[A-Z]{2}\/\d{4}\/\d{1,2}\/(S2[A-Z]_[A-Z0-9_]+_L2A)\/([A-Z0-9]+)\.tif$/.exec(href.slice(bucket.length));
    ensure(match && match[2] === item.id && match[3] === names[key] && new URL(href).href === href,
           'Se ha rechazado una banda ajena al almacén de Sentinel-2.');
    const info = asset['raster:bands']?.[0];
    const scale = Number(info?.scale ?? .0001), nodata = Number(info?.nodata ?? 0);
    const offset = item.properties['earthsearch:boa_offset_applied'] ? 0 : Number(info?.offset ?? 0);
    ensure(info && scale > 0 && [scale, offset, nodata].every(Number.isFinite), 'Metadatos radiométricos incorrectos.');
    return {href, key, scale, offset, nodata, zone:Number(match[1])};
  }
  async function bounded(stream, size) {
    const reader = stream.getReader(), out = new Uint8Array(size);
    let at = 0;
    for (;;) {
      check();
      const {done, value} = await reader.read();
      if (done) break;
      if (at + value.length > size) {
        await reader.cancel();
        throw Error('Bloque Sentinel-2 mayor de lo solicitado.');
      }
      out.set(value, at);
      at += value.length;
    }
    ensure(at === size, 'Bloque de Sentinel-2 incompleto. Repite la descarga.');
    return out;
  }
  let budget = 256 * 1024 * 1024;
  async function range(asset, start, size) {
    check();
    ensure(start >= 0 && size > 0 && size <= 3*1024*1024 && start+size <= 2**32);
    budget -= size;
    ensure(budget >= 0, 'El recorte de Sentinel-2 es demasiado grande. Prueba una fecha con menos teselas.');
    const end = start + size - 1;
    const timer = setTimeout(cancel, 45000);
    try {
      const response = await fetch(asset.href, {headers:{Range:'bytes='+start+'-'+end}, mode:'cors',
        signal:controller.signal, redirect:'error', credentials:'omit', referrerPolicy:'no-referrer'});
      const cr = response.headers.get('Content-Range');
      if (response.status !== 206 || (cr && !cr.startsWith('bytes '+start+'-'+end+'/'))) {
        await response.body?.cancel();
        throw Error('El almacén no permite leer el intervalo de '+names[asset.key]+' solicitado.');
      }
      return await bounded(response.body, size);
    } finally { clearTimeout(timer); }
  }
  async function batch(list, work) {
    let next = 0;
    async function worker() {
      while (next < list.length) {
        check();
        await work(list[next++]);
      }
    }
    await Promise.all(Array.from({length:Math.min(5,list.length)},worker));
  }
  async function header(a) {
    const bytes = await range(a, 0, 16384);
    const v = new DataView(bytes.buffer);
    ensure(v.getUint16(0) === 0x4949 && v.getUint16(2,true) === 42);
    const u16 = i => v.getUint16(i,true), u32 = i => v.getUint32(i,true);
    const dir = u32(4), tags = new Map();
    ensure(dir >= 8 && dir+2 < bytes.length && dir+2+12*u16(dir) <= bytes.length);
    for (let i=0; i<u16(dir); i++) {
      const p = dir+2+i*12;
      tags.set(u16(p),p);
    }
    function tag(id, index=0, fallback) {
      const p = tags.get(id);
      if (!p && fallback !== undefined) return fallback;
      ensure(p);
      const type = u16(p+2), n = u32(p+4);
      const stride = ({3:2,4:4,12:8})[type];
      ensure(stride && index < n);
      const start = stride*n <= 4 ? p+8 : u32(p+8);
      ensure(start+n*stride <= bytes.length);
      const k = start + index*stride;
      return stride === 2 ? u16(k) : stride === 4 ? u32(k) : v.getFloat64(k,true);
    }
    const step = tag(33550), tw = tag(322), th = tag(323), bits = tag(258);
    const width = tag(256), height = tag(257), compression = tag(259), predictor = tag(317,0,1);
    ensure(step === (['swir16','swir22','scl'].includes(a.key) ? 20 : 10) && tag(33550,1) === step &&
           width*step === 109800 && height === width && tag(277,0,1) === 1 && tag(339,0,1) === 1 &&
           tw >= 128 && tw <= 1024 && th === tw && [8,16].includes(bits) &&
           [8,32946,1].includes(compression) && [1,2].includes(predictor));
    let epsg = 0;
    for (let k=1; k<=tag(34735,3); k++) if (tag(34735,4*k) === 3072) epsg = tag(34735,4*k+3);
    const x0 = tag(33922,3), y0 = tag(33922,4);
    ensure(Number.isFinite(x0) && Number.isFinite(y0) && !tag(33922) && !tag(33922,1) &&
           epsg === 32600+a.zone && a.zone >= 27 && a.zone <= 32, 'Referencia UTM de Sentinel-2 incorrecta.');
    Object.assign(a,{x0,y0,step,width,tw,bits,compression,predictor,tag});
  }
  async function unpack(job) {
    const {a, tx, ty, start, count} = job;
    let bytes = await range(a,start,count);
    const size = a.tw*a.tw*a.bits/8;
    if (a.compression !== 1) {
      const stream = new Blob([bytes]).stream().pipeThrough(new DecompressionStream('deflate'));
      bytes = await bounded(stream,size);
    }
    ensure(bytes.length === size);
    const samples = a.bits === 8 ? bytes : new Uint16Array(bytes.buffer);
    const left = Math.max(a.left, tx), right = Math.min(a.left+a.cols, tx+a.tw);
    const top = Math.max(a.top, ty), bottom = Math.min(a.top+a.rows, ty+a.tw);
    for (let row=top; row<bottom; row++) {
      const r = (row-ty)*a.tw;
      if (a.predictor === 2) {
        for (let i=r+1, end=r+right-tx; i<end; i++) samples[i] += samples[i-1];
      }
      a.pixels.set(samples.subarray(r+left-tx, r+right-tx), (row-a.top)*a.cols+left-a.left);
    }
  }
  // EPSG:25830 (GRS80) to the tile's WGS84 UTM zone, Krüger series through n^4.
  // Even within zone 30 the small difference between ellipsoids determines
  // which native cloud mask pixel contains a point on a grid boundary.
  const m=1/(2*298.257222101-1), n=1/(2*298.257223563-1);
  const factor = p => .9996*6378137/(1+p)*(1+p*p/4+p**4/64);
  const sourceK=factor(m), K=factor(n), sourceE=2*Math.sqrt(m)/(1+m), E=2*Math.sqrt(n)/(1+n);
  const inverse = [-m/2+2*m*m/3-37*m**3/96+m**4/360, -m*m/48-m**3/15+437*m**4/1440,
    -17*m**3/480+37*m**4/840, -4397*m**4/161280];
  const forward = [n/2-2*n*n/3+5*n**3/16+41*n**4/180, 13*n*n/48-3*n**3/5+557*n**4/1440,
    61*n**3/240-103*n**4/140, 49561*n**4/161280];
  function series(u,v,c) {
    let a=u, b=v;
    for (let j=0; j<4; j++) {
      const w = 2*(j+1);
      a += c[j]*Math.sin(w*u)*Math.cosh(w*v);
      b += c[j]*Math.cos(w*u)*Math.sinh(w*v);
    }
    return [a,b];
  }
  function project(x,y,zone) {
    const [u,v] = series(y/sourceK, (x-500000)/sourceK, inverse);
    const psi = Math.asinh(Math.sin(u)/Math.hypot(Math.sinh(v), Math.cos(u)));
    let sinPhi = Math.tanh(psi);
    for (let i=0; i<3; i++) sinPhi=Math.tanh(psi+sourceE*Math.atanh(sourceE*sinPhi));
    const t = Math.sinh(psi+sourceE*Math.atanh(sourceE*sinPhi)-E*Math.atanh(E*sinPhi));
    const lon = Math.atan2(Math.sinh(v), Math.cos(u)) + (30-zone)*Math.PI/30;
    const [U,V] = series(Math.atan2(t,Math.cos(lon)),
      Math.asinh(Math.sin(lon)/Math.hypot(t, Math.cos(lon))), forward);
    return [500000+V*K,U*K];
  }
  const spanX = W*gt[1], spanY = -H*gt[5];
  function plan(a) {
    let x1=a.width, y1=a.width, x2=0, y2=0;
    for (let i=0; i<=16; i++) for (const [u,v] of [[i/16,0],[i/16,1],[0,i/16],[1,i/16]]) {
      const [x,y] = project(gt[0]+u*spanX, gt[3]-v*spanY, a.zone);
      const col=(x-a.x0)/a.step, row=(a.y0-y)/a.step;
      x1=Math.min(x1,Math.floor(col)-2); x2=Math.max(x2,Math.ceil(col)+2);
      y1=Math.min(y1,Math.floor(row)-2); y2=Math.max(y2,Math.ceil(row)+2);
    }
    a.left=Math.max(0,x1); a.top=Math.max(0,y1);
    a.cols=Math.min(a.width,x2)-a.left;
    a.rows=Math.min(a.width,y2)-a.top;
    if (a.cols <= 0 || a.rows <= 0) return [];
    ensure(a.cols*a.rows <= 9000000, 'Recorte demasiado grande para el navegador.');
    a.pixels = new Uint16Array(a.cols*a.rows);
    const blocks = [], stride = Math.ceil(a.width/a.tw);
    for (let ty=Math.floor(a.top/a.tw)*a.tw; ty<a.top+a.rows; ty+=a.tw)
      for (let tx=Math.floor(a.left/a.tw)*a.tw; tx<a.left+a.cols; tx+=a.tw) {
        const id = ty/a.tw*stride + tx/a.tw;
        const start = a.tag(324,id), count = a.tag(325,id);
        if (!count) continue;
        ensure(start >= 1024);
        blocks.push({a, tx, ty, start, count});
      }
    ensure(blocks.length < stride*stride, 'Reduce la zona de consulta para usar descargas parciales.');
    return blocks;
  }
  function mask(a,scl) {
    const clear = [0,0,1,0,1,1,1,1,0,0,0,1];
    const ratio = a.step / scl.step;
    for (let j=0; j<a.rows; j++) {
      const r = Math.floor((j+a.top+.5)*ratio)-scl.top;
      for (let i=0; i<a.cols; i++) {
        const c = Math.floor((i+a.left+.5)*ratio)-scl.left;
        const k = j*a.cols+i;
        if (r<0 || r>=scl.rows || c<0 || c>=scl.cols || !clear[scl.pixels[r*scl.cols+c]] ||
            a.pixels[k] === a.nodata) a.pixels[k]=0;
      }
    }
  }
  // Cloud masks and NoData are applied at native resolution before averaging.
  // Source coordinates are measured from the top left pixel edge.
  function sample(a, x, y, dx, dy, nominal) {
    if (!a) return NaN;
    const u=(x-a.x0)/a.step-a.left, v=(a.y0-y)/a.step-a.top;
    if (u<0 || v<0 || u>=a.cols || v>=a.rows) return NaN;
    const average = nominal > 1.5*a.step;
    if (!average && !a.pixels[Math.floor(v)*a.cols+Math.floor(u)]) return NaN;
    const du=average ? dx/(2*a.step) : .5, dv=average ? dy/(2*a.step) : .5;
    const x0=u-du, x1=u+du, y0=v-dv, y1=v+dv;
    let sum=0, weight=0;
    for (let j=Math.max(0,Math.floor(y0)); j<y1 && j<a.rows; j++) {
      const h=Math.min(y1,j+1)-Math.max(y0,j);
      for (let i=Math.max(0,Math.floor(x0)); i<x1 && i<a.cols; i++) {
        const value = a.pixels[j*a.cols+i];
        if (!value) continue;
        const area=h*(Math.min(x1,i+1)-Math.max(x0,i));
        sum += value*area;
        weight += area;
      }
    }
    return weight ? Math.fround(Math.fround(Math.fround(sum/weight)*Math.fround(a.scale))+Math.fround(a.offset)) : NaN;
  }

  const size=fine.width*fine.height, nodata=-32768;
  const natural=new ImageData(fine.width,fine.height), infra=new ImageData(fine.width,fine.height);
  const ndvi=new Int16Array(size).fill(nodata);
  const ndmi=new Int16Array(coarse.width*coarse.height).fill(nodata);
  const nbr=new Int16Array(ndmi.length).fill(nodata);
  const filled = [0,0,0,0,0];
  const stretch = value => Math.round(255*Math.sqrt(Math.max(0,Math.min(1,value/.32))));
  function color(rgb,k,r,g,b,id) {
    if (rgb[k+3] || !Number.isFinite(r+g+b)) return;
    rgb[k]=stretch(r); rgb[k+1]=stretch(g); rgb[k+2]=stretch(b); rgb[k+3]=255;
    filled[id]++;
  }
  function index(out,k,a,b,id) {
    if (out[k] !== nodata || !(a>=0 && b>=0 && a+b>0)) return;
    // Match NumPy Float32 and round halfway cases to the even integer.
    const value=Math.fround(1000*Math.fround(Math.fround(a-b)/Math.fround(a+b)));
    const lo=Math.floor(value);
    out[k]=value-lo===.5 ? lo+(lo&1) : Math.round(value);
    filled[id]++;
  }
  async function render(bands, grid, swir) {
    const dx=spanX/grid.width, dy=spanY/grid.height;
    const zone=bands.scl.zone;
    let lastYield=performance.now();
    for (let j=0; j<grid.height; j++) {
      if (!(j%16) && performance.now()-lastYield>30) {
        await new Promise(resolve=>setTimeout(resolve,0));
        check();
        lastYield=performance.now();
      }
      const Y=gt[3]-(j+.5)*dy;
      for (let i=0; i<grid.width; i+=16) {
        const X=gt[0]+(i+.5)*dx;
        const [u,v]=project(X,Y,zone), [u1,v1]=project(X+16*dx,Y,zone);
        // For average resampling use the diagonal of the projected destination
        // cell, including the rotation and scale between UTM zones.
        let sx=dx, sy=dy;
        if (zone !== 30 && dx>15) {
          const lo=project(X-dx/2,Y+dy/2,zone), hi=project(X+dx/2,Y-dy/2,zone);
          sx=Math.abs(hi[0]-lo[0]); sy=Math.abs(hi[1]-lo[1]);
        }
        for (let n=0; n<16 && i+n<grid.width; n++) {
          const k=j*grid.width+i+n, p=4*k;
          const x=u+(u1-u)*n/16, y=v+(v1-v)*n/16;
          const nir=sample(bands.nir,x,y,sx,sy,dx);
          if (swir) {
            index(ndmi,k,nir,sample(bands.swir16,x,y,sx,sy,dx),3);
            index(nbr,k,nir,sample(bands.swir22,x,y,sx,sy,dx),4);
          } else {
            const red=sample(bands.red,x,y,sx,sy,dx), green=sample(bands.green,x,y,sx,sy,dx);
            color(infra.data,p,nir,red,green,0);
            color(natural.data,p,red,green,sample(bands.blue,x,y,sx,sy,dx),1);
            index(ndvi,k,nir,red,2);
          }
        }
      }
    }
  }
  function jpeg(img) {
    const canvas=document.createElement('canvas'), {width,height}=img;
    canvas.width=width; canvas.height=height;
    canvas.getContext('2d').putImageData(img,0,0);
    const src=canvas.toDataURL('image/jpeg',.92).split(',')[1];
    ensure(src, 'No se pudo componer la imagen de Sentinel-2.');
    return {width,height,src};
  }
  async function pack(values,{width,height}) {
    const stream=new Blob([values]).stream().pipeThrough(new CompressionStream('deflate'));
    const bytes=new Uint8Array(await new Response(stream).arrayBuffer());
    let text='';
    for (let i=0; i<bytes.length; i+=24576) text+=btoa(String.fromCharCode(...bytes.subarray(i,i+24576)));
    return {width,height,src:text};
  }
  signal?.addEventListener('abort',cancel,{once:true});
  try {
    check();
    const sources = [...items].sort((a,b) => a.properties['eo:cloud_cover']-b.properties['eo:cloud_cover']);
    const groups = sources.map(item => {
      const entries = Object.keys(names).filter(k=>item.assets[k]).map(k=>[k,bandAsset(item,k)]);
      return Object.fromEntries(entries);
    }).filter(bands=>bands.scl && (bands.nir || (bands.red && bands.green && bands.blue)));
    ensure(groups.length,'Faltan bandas de Sentinel-2 o la máscara de nubes (SCL).');
    const hasNBR=groups.some(bands=>bands.nir && bands.swir22);
    for (let i=0; i<groups.length; i++) {
      const bands=groups[i], headers=Object.values(bands);
      const message='Sentinel-2 · Tesela '+(i+1)+' de '+groups.length;
      const report=(fraction,text)=>progress(Math.round(94*(i+fraction)/groups.length),message+' · '+text);
      report(0,'Leyendo la malla…');
      await batch(headers,header);
      const {scl}=bands;
      ensure(headers.every(a=>a.zone===scl.zone && a.x0===scl.x0 && a.y0===scl.y0),
             'Las bandas no pertenecen a la misma malla de Sentinel-2.');
      const jobs=headers.flatMap(plan);
      if (!jobs.length || !scl.pixels) continue;
      let done=0;
      await batch(jobs,async job=>{
        await unpack(job);
        done++;
        report(.08+.74*done/jobs.length,done+' de '+jobs.length+' bloques');
      });
      check();
      report(.83,'Excluyendo nubes y sombras…');
      for (const a of headers) if (a !== scl) {
        if (a.pixels) mask(a,scl);
        else delete bands[a.key];
      }
      report(.87,'Calculando color e índices…');
      await render(bands,fine,false);
      if ((bands.swir16 || bands.swir22) && bands.nir) await render(bands,coarse,true);
      for (const a of headers) a.pixels=null;
      if (filled[0]===size && filled[1]===size && filled[2]===size && filled[3]===ndmi.length &&
          (!hasNBR || filled[4]===nbr.length)) break;
    }
    check();
    ensure(filled.some(Boolean), 'No hay píxeles válidos en esta zona y fecha tras excluir las nubes.');
    progress(95,'Preparando las imágenes de Sentinel-2…');
    const result = [filled[0] ? jpeg(infra) : null, filled[1] ? jpeg(natural) : null,
      filled[2] ? await pack(ndvi,fine) : null, filled[3] ? await pack(ndmi,coarse) : null,
      filled[4] ? await pack(nbr,coarse) : null];
    check();
    progress(100,'Imágenes de Sentinel-2 preparadas.');
    return result;
  } catch (error) {
    if (signal?.aborted) throw new DOMException('Descarga cancelada.', 'AbortError');
    if (controller.signal.aborted) throw Error('Se agotó el tiempo de descarga de Sentinel-2.');
    if (error instanceof TypeError) throw Error('No se pudo leer Sentinel-2. Comprueba la conexión o elige otra fecha.');
    throw error;
  } finally {
    cancel();
    signal?.removeEventListener('abort',cancel);
  }
}
