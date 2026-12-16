// node --test tests/view3d_import.test.cjs
const test = require('node:test');
const assert = require('node:assert/strict');
const {compileFunction} = require('node:vm');
const {inflateSync} = require('node:zlib');
const {readFileSync} = require('node:fs');
const path = require('node:path');
const source = readFileSync(path.join(__dirname, '../src/caumax_consulta/assets/view3d_import.js'), 'utf8');
const load = compileFunction(source+'\nreturn import3dProduct;')();

// Two zlib-compressed GeoTIFF fixtures written by satellite_output._write,
// EPSG:25830, gt=(350000,1000,0,4622000,0,-1000), using QGIS 3.44.15.
// Rain is a 3×2 image; soil is 257×257, with valid values only at its corners
// to exercise offsets, tile padding and the per-scanline floating point predictor.
const rain = inflateSync(Buffer.from(
  'eJzz9NRi4GBgYBBmYGBkZmAEspiBmBHKZgJhKFsBJAdlg3SwQdkgLIrElkFi2yKZ6QRlgwhnJLYLIwuYfQBomSuUbQ8kgp'+
  'H08jXzgGkRoJqmFh4GNiBbB8he384MdlcMkL2xnYlBDsieA2Q3LGFiUAJq/gTkNwLZIPW7QJ4BAht3F0cf39SSxJTEkkQ7'+
  'LgUFG8+S1FyFvMTcVFslF8cQ1/jQEGclOyMDIzNdA2NdQ7MQA1MrQ4MoG32QOnQNHp4uQf7OjqG+jhHxAUH+LqHOIUp2wU'+
  'BTfHw8Q1yx64Gqi/d0UbLLMDFIwq4qzDHI09HJx1XJzsPEwElBIzdXP0MTu1IX12DnIM+AEE9/PyWF4sTcghygoIGSQlE+'+
  'iJGSWpxclFlQkpmfh9UsG33UEIEEk0O/AwpNAByIEXUE0WsWBjrCxBjB8cfOwMACYTNCaSaWje1iIHmOje3sDGIMbBwg8T'+
  '5lBh4Q/SyFBUxrKruGBAVbWCroK4SG+CpU5eelKhgb+NVARGsYdC2BgKFizttzhrwNBgwsB/hOOHAwcx4TuCzIGSsl1sTE'+
  'dqehR/2h38GpqS+enn917RKrh+X1dH/5Sceyd11uX/LTg58Yfw1X8GOTONduTkYA6ZyTFA==','base64'));
const soil = inflateSync(Buffer.from(
  'eJzz9NRi4GBgYBBmYGBkZmAEshgZQRjBZoKyFYCYGcoG6WCDqQFiUSS2DBLbFspmBmInKBtEOCOxXRhZGFgYQPYwMLhC2Z'+
  '+AOBhJL18zD5jWYGJgaGrhYWADsh2A7PXtzGB3FQDZG9uZGOSA7A1AdsMSJqCbGBiEgLgRyAapP8fEAAZfgRYsAwpoA+UU'+
  'gPgKUPwkOwNDPh8Dwyx+BgYbdxdHH9/UksSUxJJEOy4FBRvPktRchbzE3FRbJRfHENf40BBnJTsjAyMzXQNjXUMzG32QAn'+
  'SVHp4uQf7OjqG+jhHxAUH+LqHOIUp2wUDtPj6eIa7Y9UDVxXu6KNkVG8YXF+diVxfmGOTp6OTjCjQw2FdBQ1UTuzIX12Dn'+
  'IM+AEE9/PyWF4sTcghygoIGSQlE+iJGSWpxclFlQkpmfh2GOjT5qIEBCjsGh3wGFJgAOxIg6gug1CwMdYWKM4DgFBjcLhM'+
  '0IpZlYNraLgeQ5NrazM4gxsHGAxPuUGXhA9LMUFjCtqewaEhRsYamgrxAa4qtQlZ+XqmBs4FcDEa1h0LUEAoaKOW8vGwoe'+
  'CmBgPajfwiTrU7JgRqdQi8sx7W9hB03L3zn/3nONNfp/duyGr9HsPQ9/z39vlfBmL5/E6/ro/7d/3b/2f9u/7V/3r/2f+z'+
  'd/VGhUaFRoVGgQC5n9/c/u78YoDyr0HDkPAwvWgxwrJwms+ObUOYmjs6fyTl/T3zffy1UkS+fvOvDLZteBXf92KQT9f820'+
  '+j/QLL0Nv4AGjXJGOaOcUc4oZ5RDK85t7puL/4FqqXOBggwCAqwOB2s601yEHVu4lY4ZJ5sf7Lu6z8y/akKore2JWy+J6V'+
  '0MW3BgsR5PLAsjKKgMeRkMOBg2nHw0ryAvRZFZKIr170+/1TPkBtqJAwoO2PGWmzMxAgDkG9YC','base64'));
const grid = {width:600,height:400,gt:[350000,5,0,4622000,0,-5]};
const zone = {width:3,height:2};
const read = (bytes,key='h40b',dem=grid,dst=zone)=>load(new Blob([bytes]),key,dem,dst);

test('Rain preserves UTC time, millimetres per hour, both endpoints and missing data',async()=>{
  const {date,values} = await read(rain);
  assert.equal(date,'2026-03-16T05:10Z');
  assert.deepEqual(values,Float32Array.of(0,1.25,200,NaN,120,10.5));
});

test('Terrain bounds, nearest-neighbour sampling and out-of-image cells',async()=>{
  const {values} = await read(rain,'h40b',{...grid,gt:[349000,5,0,4622000,0,-5]}, {width:6,height:2});
  assert.deepEqual(values,Float32Array.of(NaN,NaN,0,0,1.25,1.25,NaN,NaN,NaN,NaN,120,120));
  await assert.rejects(read(rain,'h40b',{...grid,gt:[450000,5,0,4622000,0,-5]}),/No hay datos/);
});

test('Soil saturation uses percentages and supports multi-tile GeoTIFFs',async()=>{
  const {date,values} = await read(soil,'ssm',{width:5140,height:5140,gt:[350000,50,0,4622000,0,-50]},
                                  {width:257,height:257});
  assert.equal(date,'2026-03-16');
  assert.deepEqual([...values.filter(Number.isFinite)],[0,.5,50,100]);
  assert.equal(values[256*257],50);
});

function substitute(from, to) {
  const copy = Buffer.from(rain);
  assert.equal(from.length,to.length);
  assert.notEqual(copy.indexOf(from),-1);
  copy.write(to,copy.indexOf(from),'ascii');
  return copy;
}
test('Reject mixed products, differences, invalid dates, incorrect projection and damaged files',async()=>{
  await assert.rejects(read(rain,'ssm'),/Sentinel 1-SSM/);
  await assert.rejects(read(soil),/Meteosat H40B/);
  await assert.rejects(read(substitute('DATE_UTC">','DATE_A">  ')),/diferencia/);
  await assert.rejects(read(substitute('2026-03-16','2026-02-29')),/Fecha UTC/);
  const otherZone=Buffer.from(rain);
  const epsg=otherZone.indexOf(Buffer.from([0,12,0,0,1,0,230,100]));
  assert.notEqual(epsg,-1);
  otherZone.writeUInt16LE(25831,epsg+6);
  await assert.rejects(read(otherZone),/25830/);
  await assert.rejects(read(rain.subarray(0,650)),/GeoTIFF/);
  await assert.rejects(load({size:17*1024*1024},'ssm',grid,zone),/16 MB/);
});
