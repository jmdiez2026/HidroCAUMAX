// The scene keeps three independent time axes: Sentinel-2, Meteosat and SSM.
function maxCode(i){return i===5?200000:i===6?100000:1000}
function stamp(day){
 if(!day)return '';
 if(day.includes('T'))return shortDate(day)+' · '+day.slice(11,16)+' UTC';
 return new Date(day+'T12:00:00Z').toLocaleDateString('es-ES',{day:'numeric',month:'short',year:'numeric',timeZone:'UTC'})
}
function productDates(){
 const days=daysFor(choice);
 for(let j=0;j<2;j++){
  const name=dateNames[j]=stamp(days[j]),button=$(j?'sept':'june');
  button.textContent=name;button.hidden=!name;
  document.querySelector('.date'+j).textContent=name
 }
 dateNames[2]=dateNames.slice(0,2).filter(Boolean).join(' / ');
 $('satDesc').textContent=[dates.length?dates.map(stamp).join(' / ')+' · '+sentinelCredit:'',
   ...[5,6].map(i=>daysFor(i).length?satLabels[i]+' · '+daysFor(i).map(stamp).join(' / '):'')].filter(Boolean).join(' · ')||'Sin imágenes de satélite para esta vista.'
}
function colorRamp(pal){
 const low=pal[0][0],high=pal.at(-1)[0],result=new Uint8Array(4*2001);
 for(let i=0,j=1;i<=2000;i++){
  const val=low+(high-low)*i/2000;
  while(j<pal.length-1&&val>pal[j][0])j++;
  const [a,c]=pal[j-1],[b,d]=pal[j],t=(val-a)/(b-a);
  for(let k=0;k<3;k++){
   const x=parseInt(c.substr(1+k*2,2),16),y=parseInt(d.substr(1+k*2,2),16);
   result[i*4+k]=Math.round(x+(y-x)*t)
  }
  result[i*4+3]=255
 }
 return new Uint32Array(result.buffer)
}
function numericTexture(v,i,width,height){
 const look=colorRamp(paletteFor(i)),data=new Uint32Array(v.length),max=maxCode(i);
 for(let p=0;p<v.length;p++){
  data[p]=valid3d(v[p],max)?look[i>=5?Math.round(v[p]*2000/max):1000+v[p]]:0xff766d6a
 }
 const tex=gl.createTexture();gl.activeTexture(gl.TEXTURE6);gl.bindTexture(T,tex);
 gl.texImage2D(T,0,gl.RGBA,width,height,0,gl.RGBA,gl.UNSIGNED_BYTE,new Uint8Array(data.buffer));
 filt(i<5);gl.texParameteri(T,gl.TEXTURE_MAG_FILTER,gl.NEAREST);
 if(i>=5)gl.texParameteri(T,gl.TEXTURE_MIN_FILTER,gl.NEAREST);
 return tex
}
async function prepareSat(pair=scenes,signal,observations=products){
 const nextTextures=[[],[]],nextValues=[[],[]];
 try{
  await readZones();
  for(let j=0;j<2;j++){
   const d=pair[j]||[];
   for(let i=0;i<2;i++)if(d[i])nextTextures[j][i]=await picture(d[i].src,6,'otherLayer');
   for(let i=2;i<satIds.length;i++){
    const row=i>=5?observations[satIds[i]][j]:d[i];
    if(!row)continue;
    const {width,height}=row,zone=zoneFor(i);
    const raw=await unzip(row.src);
    const v=nextValues[j][i]=i>=5?new Int32Array(raw.buffer):new Int16Array(raw.buffer);
    if(v.length!==width*height||width!==zone.width||height!==zone.height)throw Error('Malla incorrecta en '+satLabels[i]);
    row.mean=mean3dIndex(v,zoneMasks[i],maxCode(i));
    nextTextures[j][i]=numericTexture(v,i,width,height);
    signal?.throwIfAborted()
   }
  }
  if(gl.getError()!==gl.NO_ERROR)throw Error('Memoria gráfica insuficiente para las nuevas fechas.');
 }catch(error){
  nextTextures.flat().forEach(tex=>gl.deleteTexture(tex));
  render();throw error
 }
 satTextures.flat().forEach(tex=>gl.deleteTexture(tex));
 satTextures=nextTextures;indexValues=nextValues;
 clearChanges();satReady=true
}
function getIndex(x,y,k){
 return recordsFor(k).map((grid,j)=>{
  if(!grid)return 's/d';
  const col=Math.floor((x-x0+2.5)*grid.width/(5*w)),row=Math.floor((y0+2.5-y)*grid.height/(5*h));
  const code=indexValues[j][k][row*grid.width+col];
  return valid3d(code,maxCode(k))?num(code*.001,k>=5?2:3):'s/d'
 })
}
function satLegend(){
 $('legend').hidden=false;
 const isIdx=choice>=2;
 $('satTip').textContent=guideTips[choice][period>=2?1:0];
 $('changeKey').hidden=period!==3;
 if(period===3){showChangeKey();return}
 $('ramp').hidden=!isIdx;$('ticks').hidden=!isIdx;
 $('legtitle').textContent=satLabels[choice];$('photoKey').hidden=!isIdx;
 if(!isIdx)return;
 const records=recordsFor(choice),unit=unitFor(choice),dec=choice>=5?2:3;
 const common=period===2?comparison(choice):null;
 if(period===2){
  $('photoKey').textContent=common?.count?'Media común · '+num(common.a,dec)+' → '+num(common.b,dec)+unit:'Sin cobertura común'
 }else{
  const mean=records[period].mean;
  let text=mean==null?'Cuenca sin datos':'Media de la cuenca · '+num(mean,dec)+unit;
  if(choice>=5&&mean!=null){
   const values=indexValues[period][choice],mask=zoneMasks[choice];
   let min=Infinity,max=-Infinity,total=0,covered=0;
   values.forEach((v,k)=>{
    total+=mask[k];
    if(!mask[k]||!valid3d(v,maxCode(choice)))return;
    covered+=mask[k];min=Math.min(min,v);max=Math.max(max,v)
   });
   text+=' · Mín. '+num(min/1000,dec)+' · Máx. '+num(max/1000,dec)+unit;
   if(covered<total)text+=' · Cobertura '+num(100*covered/total,1)+' %'
  }
  $('photoKey').textContent=text
 }
 const pal=paletteFor(choice),low=pal[0][0],span=pal.at(-1)[0]-low;
 // Expand the low rates while keeping the colours at all H40B breakpoints.
 const ticks=choice===5?[0,1,5,20,60,200]:Array.from({length:5},(_,k)=>low+span*k/4);
 const stops=pal.map(([x,c])=>{
  const j=Math.max(1,ticks.findIndex(t=>t>=x));
  const fraction=(x-ticks[j-1])/(ticks[j]-ticks[j-1]);
  return c+' '+(100*(j-1+fraction)/(ticks.length-1))+'%'
 });
 $('ramp').style.background='linear-gradient(to right,'+stops.join(',')+')';
 $('ticks').replaceChildren(...ticks.map(t=>el3d('span',String(t).replace('.',','))))
}
function refreshSat(){
 document.body.classList.toggle('sat',mode===3);
 $('satBar').hidden=mode!==3;
 $('swipe').hidden=mode!==3||period!==2;
 $('credit').hidden=mode!==1&&mode!==3;
 $('credit').textContent=mode===3?activeCredit():pnoaCredit;
 pressed('satellite',mode===3);
 $('ramp').hidden=false;$('ticks').hidden=false;$('photoKey').hidden=true;$('changeKey').hidden=true;
 if(mode!==3)return;
 for(const i of displayOrder){
  const btn=$(satIds[i]);
  if(btn)pressed(btn.id,choice===i)
 }
 productDates();
 const rows=recordsFor(choice);
 if(!rows[0])period=rows[1]?1:0;
 else if(!rows[1])period=0;
 if(period===3&&(choice<2||!comparison(choice)?.count))period=2;
 ['june','sept','compare'].forEach((id,i)=>{
  $(id).disabled=i===2?!(rows[0]&&rows[1]):!rows[i];pressed(id,period===i)
 });
 $('swipe').hidden=period!==2;
 $('areaBtn').disabled=!hasPair();
 pressed('areaBtn',period===3);
 $('areaBtn').title=hasPair()?'Comparar las áreas de la cuenca en ambas fechas':'Elige dos fechas para el mismo producto';
 $('credit').hidden=choice<0;
 if(choice<0){
  $('ramp').hidden=$('ticks').hidden=true;
  $('legtitle').textContent='Elige una imagen';
  $('satTip').textContent='Selecciona un producto para consultar fechas o cargar archivos de Satélite.';
 }else satLegend();
 render()
}
function placeSwipe(W,top,bottom){
 $('swipe').style.top=top+'px';$('swipe').style.height=Math.max(30,bottom-top)+'px';
 $('swipe').style.left=threshold*100+'%';
 document.querySelector('.date0').hidden=threshold*W<(choice===5?174:94);
 document.querySelector('.date1').hidden=(1-threshold)*W<(choice===5?174:94)
}
function bindSat(W,H,px){
 if(mode!==3)return;
 if(choice<0){gl.uniform1i(modeLoc,0);return}
 gl.activeTexture(gl.TEXTURE6);gl.bindTexture(T,period===3?changeMap(choice):satTextures[period===1?1:0][choice]);
 gl.activeTexture(gl.TEXTURE7);gl.bindTexture(T,satTextures[1][choice]||satTextures[0][choice]);
 gl.uniform1i(layer,6);gl.uniform1i(otherLayer,7);
 gl.uniform1f(uniformDate,(period===2?threshold:1.1)*W*px);
 if(period===2)placeSwipe(W,Math.min($('deck').offsetTop*.35,$('actions').getBoundingClientRect().bottom+18),$('deck').getBoundingClientRect().top-10)
}
$('satellite').onclick=async()=>{
 if(working)return;
 if(mode===3){setMode(0);return}
 if(!satReady){
  working=true;$('loading').hidden=false;$('loading').textContent='Preparando las imágenes de satélite…';
  try{await prepareSat()}catch(e){console.error(e);flowNotice('No se han podido cargar las imágenes.');return}
  finally{working=false;$('loading').hidden=true}
 }
 setMode(3)
};
function chooseLayer(i){
 if(!recordsFor(i).some(Boolean)){openDates(i);return}
 if(choice!==i&&period===3)period=2;
 choice=i;refreshSat();hint()
}
for(const i of displayOrder){
 const btn=$(satIds[i]);
 if(btn)btn.onclick=()=>chooseLayer(i)
}
['june','sept','compare'].forEach((id,i)=>$(id).onclick=()=>{period=i;refreshSat();hint()});
