// Satellite tools share the renderer's current pair. No network activity occurs
// until the user explicitly searches the catalogue or applies an online date.
const guideTips=[
 ['El rojo destaca la vegetación activa. Busca la continuidad de la cubierta y los claros.',
  'La pérdida de rojo puede señalar una tala, cosecha o zona afectada por fuego. Contrasta el NDVI.'],
 ['Reconoce parcelas, agua y suelo desnudo por su aspecto natural.',
  'Busca cambios de cubierta y manchas nuevas. Comprueba en infrarrojo si se ha perdido vegetación.'],
 ['El verde intenso indica mayor verdor. Sirve para seguir la cubierta vegetal y su recuperación.',
  'Un descenso indica pérdida de verdor. Contrasta la época del año, las cosechas y los incendios.'],
 ['El azul suele indicar más agua en la vegetación. Este índice no mide la humedad del suelo.',
  'Un descenso puede indicar desecación de la cubierta. Contrasta la lluvia y el NDVI antes de atribuirlo a sequía.'],
 ['El NBR puede bajar tras un incendio. Compara con una toma anterior y revisa también el color natural.',
  'En B − A, los descensos pueden indicar áreas quemadas. El dNBR habitual usa el signo opuesto.'],
 ['Intensidad instantánea. Para obtener la lluvia acumulada se necesita una serie de observaciones.',
  'Compara la intensidad en cada instante UTC. Una diferencia de tasas no equivale a lluvia acumulada.'],
 ['Saturación de los primeros centímetros de suelo. Los tonos azules indican mayor humedad.',
  'Un aumento indica suelo superficial más húmedo. Contrasta con las lluvias previas y la cobertura.']
];
const guideData=[
 ['Infrarrojo','#ff8394','Localiza vegetación activa en rojo y agua en tonos oscuros. Útil para distinguir claros y cambios tras un incendio.','B08 · B04 · B03'],
 ['Color natural','#cba87c','Reconoce cultivos, cauces, suelo expuesto y núcleos urbanos. Comprueba si una mancha coincide con nubes o sombras.','B04 · B03 · B02'],
 ['NDVI','#96ce61','Sigue el verdor y la recuperación de la cubierta vegetal. Los verdes más intensos indican valores altos. El índice no equivale a un porcentaje de cobertura.','Infrarrojo cercano y rojo'],
 ['NDMI','#5abcf3','Compara el contenido de agua de la vegetación. En cubiertas similares, los tonos ocres suelen indicar menos humedad que los azules.','Infrarrojo cercano y de onda corta'],
 ['Sentinel 2-NBR','#efaa65','Detecta cambios compatibles con áreas quemadas. Compara imágenes antes y después del incendio y revisa las nubes y sombras.','(B08 − B12) / (B08 + B12) · 20 m'],
 ['Meteosat H40B','#72c7f5','Localiza núcleos de precipitación. Cada hora UTC corresponde a una estimación instantánea de la intensidad de lluvia.','H SAF H40B · mm/h · EUMETSAT'],
 ['Sentinel 1-SSM','#65d5bf','Observa la saturación superficial del suelo en porcentaje, de seco a saturado. Los días con datos dependen de la pasada del radar.','Sentinel-1 · Copernicus Land · 1 km']
];
function el3d(tag,text,cls){
 const node=document.createElement(tag);
 if(text!=null)node.textContent=text;
 if(cls)node.className=cls;
 return node
}
function dot3d(color){
 const dot=el3d('span',null,'dot');dot.style.background=color;return dot
}
for(const button of document.querySelectorAll('.satDialog [data-close]')){
 button.onclick=()=>button.closest('dialog').close()
}
for(const i of displayOrder){
 const [name,color,description,bands]=guideData[i];
 const item=el3d('button'),title=el3d('strong',name);title.prepend(dot3d(color));
 item.append(title,el3d('span',description),el3d('small',bands));
 item.onclick=()=>{$('guidePanel').close();chooseLayer(i)};
 $('guideItems').append(item);
 if($(satIds[i]))$(satIds[i]).title=satLabels[i]+' · '+guideTips[i][0]+' '+bands
}
$('guideBtn').onclick=()=>{
 [...$('guideItems').children].forEach((item,index)=>{
  const i=displayOrder[index];
  item.setAttribute('aria-current',String(i===choice));
  item.lastChild.textContent=guideData[i][3]+(recordsFor(i).some(Boolean)?'':i>=5?' · Cargar GeoTIFF':' · Buscar fechas')
 });
 $('guidePanel').showModal()
};
const deckObserver=new ResizeObserver(()=>{
 document.body.style.setProperty('--deckHeight',$('deck').offsetHeight+'px')
});
deckObserver.observe($('deck'));

const zoneMasks=[],changeCache=[],changeTextures=[];
const classNames=['Descenso','Estable','Aumento'],classColors=['#f18a56','#cdcfbf','#3eb89c'];
let limit=Number.isInteger(data3D.changeLimit)&&data3D.changeLimit>=0&&data3D.changeLimit<=2000?
 data3D.changeLimit:50;
async function readZones(){
 for(const i of [2,3]){
  if(zoneMasks[i])continue;
  const zone=data3D.zones[satIds[i]],mask=await unzip(zone.src);
  if(mask.length!==zone.width*zone.height)throw Error('Máscara de la cuenca no válida.');
  zoneMasks[i]=mask
 }
 zoneMasks[4]=zoneMasks[3];
 if(!zoneMasks[5]){
  const zone=zoneFor(5),weights=new Uint32Array((await unzip(zone.src)).buffer);
  if(weights.length!==zone.width*zone.height)throw Error('Malla de superficie no válida.');
  zoneMasks[5]=zoneMasks[6]=weights
 }
}
function areaIndices(){return choice>=5?[choice]:[4,2,3]}
function hasPair(){
 return choice>=0&&areaIndices().some(i=>indexValues[0][i]&&indexValues[1][i])
}
function clearChanges(){
 for(const texture of changeTextures)if(texture)gl.deleteTexture(texture);
 changeTextures.length=0;changeCache.length=0
}
function comparison(i){
 const a=indexValues[0][i],b=indexValues[1][i];
 if(!a||!b||!zoneMasks[i])return null;
 if(!changeCache[i]){
  const gt=data3D.gridInfo.gt,cellArea=Math.abs(gt[1]*gt[5])*(i>=5?1:w*h/a.length);
  changeCache[i]=compare3dIndex(a,b,zoneMasks[i],cellArea,limitFor(i),maxCode(i))
 }
 return changeCache[i]
}
function changeAt(u,t,i){
 const zone=zoneFor(i);
 const col=Math.floor((u-x0+2.5)*zone.width/(5*w)),row=Math.floor((y0+2.5-t)*zone.height/(5*h));
 const k=row*zone.width+col,a=indexValues[0][i][k],b=indexValues[1][i][k];
 return zoneMasks[i][k]&&valid3d(a,maxCode(i))&&valid3d(b,maxCode(i))?num((b-a)/1000,3):'s/d'
}
function changeMap(i){
 if(changeTextures[i])return changeTextures[i];
 const a=indexValues[0][i],b=indexValues[1][i],mask=zoneMasks[i],zone=zoneFor(i),cut=limitFor(i);
 const pixels=new Uint8Array(mask.length*4);
 const outside=[44,62,70],missing=[101,101,121];
 const colors=classColors.map(hex=>[1,3,5].map(k=>parseInt(hex.slice(k,k+2),16)));
 for(let j=0;j<mask.length;j++){
  const d=b[j]-a[j],k=4*j;
  const rgb=!mask[j]?outside:(!valid3d(a[j],maxCode(i))||!valid3d(b[j],maxCode(i)))?missing:
    colors[d < -cut?0:d>cut?2:1];
  pixels[k]=rgb[0];pixels[k+1]=rgb[1];pixels[k+2]=rgb[2];pixels[k+3]=255
 }
 const tex=gl.createTexture();gl.activeTexture(gl.TEXTURE6);gl.bindTexture(T,tex);
 gl.texImage2D(T,0,gl.RGBA,zone.width,zone.height,0,gl.RGBA,gl.UNSIGNED_BYTE,pixels);
 filt(false);
 for(const k of [gl.TEXTURE_MIN_FILTER,gl.TEXTURE_MAG_FILTER])gl.texParameteri(T,k,gl.NEAREST);
 changeTextures[i]=tex;return tex
}
function showChangeKey(){
 const c=comparison(choice);
 $('legtitle').textContent=satIds[choice].toUpperCase()+' · B − A · ±'+num(limitFor(choice)/1000,3)+changeUnit(choice);
 for(const key of ['ramp','ticks','photoKey'])$(key).hidden=true;
 const box=$('changeKey');box.replaceChildren();
 c.groups.forEach((g,i)=>box.append(dot3d(classColors[i]),el3d('span',classNames[i]),el3d('b',num(g.ha)+' ha')));
 if(c.missing>0)box.append(dot3d('#777891'),el3d('span','Sin datos'),el3d('b',num(c.missing)+' ha'));
 $('satTip').textContent=daysFor(choice).map(stamp).join(' → ')
}
function drawChangeLegend(b,ww,hh){
 b.font='13px Segoe UI';b.textAlign='left';
 const left=ww-422;
 [...classNames,'Sin datos'].forEach((name,i)=>{
  b.fillStyle=classColors[i]||'#777891';b.fillRect(left+i*95,hh-75,10,10);
  b.fillStyle='#f0f3f4';b.fillText(name,left+i*95+15,hh-66)
 });
 b.fillText('Tolerancia ±'+num(limitFor(choice)/1000,3)+changeUnit(choice),left,hh-43)
}
function mapChoice(i){
 $('areaPanel').close();choice=i;period=3;refreshSat();hint()
}
function areaCards(){
 const pair=daysFor(choice);
 $('pairLabel').textContent='A · '+stamp(pair[0])+'   →   B · '+stamp(pair[1]);
 $('areaCards').replaceChildren();
 for(const i of areaIndices()){
  const c=comparison(i),block=el3d('section');
  block.append(el3d('h3',satLabels[i]));
  $('areaCards').append(block);
  if(!c||!c.count){
   block.append(el3d('p',!c?'Este índice no está disponible en ambas fechas.':
    !c.total?'Ningún centro de píxel cae dentro de la cuenca.':'Sin píxeles válidos comunes. Prueba otras fechas.'));
   continue
  }
  const metrics=el3d('div',null,'means');
  for(const [label,val] of [['Media A',c.a],['Media B',c.b],['B − A',c.delta]]){
   const item=el3d('span',label);
   item.append(el3d('b',(label==='B − A'&&val>0?'+':'')+num(val,i>=5?2:3)+(label==='B − A'?changeUnit(i):unitFor(i))));metrics.append(item)
  }
  const bar=el3d('div',null,'stack'),table=el3d('table');
  c.groups.forEach((g,n)=>{
   const part=el3d('span');part.style.background=classColors[n];part.style.width=g.pct+'%';bar.append(part);
   const row=table.insertRow();row.insertCell().append(dot3d(classColors[n]),classNames[n]);
   row.insertCell().textContent=num(g.ha)+' ha';row.insertCell().textContent=num(g.pct)+' %'
  });
  const button=el3d('button','Ver cambio de '+satIds[i].toUpperCase()+' en 3D','changeBtn');
  button.onclick=()=>mapChoice(i);
  const coverage=c.count<c.total&&c.coverage>99.99?'>99,99':num(c.coverage);
  block.append(metrics,bar,table,el3d('small','Área común · '+num(c.ha)+' ha ('+coverage+' %)'),
   el3d('small','Sin datos comunes · '+num(c.missing)+' ha'),button)
 }
}
const productLimits={5:1000,6:5000,...data3D.productLimits};
function limitFor(i){return i>=5?productLimits[i]:limit}
function changeUnit(i){return i===6?' p. p.':unitFor(i)}
const opticalMethod=$('areaMethod').textContent,opticalCaution=$('areaCaution').textContent;
function updateLimit(){
 const value=$('limitChange').value.trim().replace(',','.'),t=Number(value);
 const maximum=choice>=5?maxCode(choice)/1000:2;
 const ok=/^(?:\d+(?:\.\d{0,3})?|\.\d{1,3})$/.test(value)&&t<=maximum;
 $('rangeInfo').dataset.error=String(!ok);
 $('limitChange').setAttribute('aria-invalid',String(!ok));
 $('areasCsv').disabled=!ok;
 $('areaCards').hidden=!ok;
 if(!ok){$('rangeInfo').textContent='Admite valores entre 0 y '+maximum+changeUnit(choice)+' con hasta tres decimales.';return}
 const next=Math.round(1000*t);
 if(limitFor(choice)!==next){
  if(choice>=5)productLimits[choice]=next;else limit=next;
  clearChanges();if(period===3){showChangeKey();render()}}
 $('rangeInfo').textContent='Estable si el cambio absoluto es menor o igual que '+num(limitFor(choice)/1000,3)+changeUnit(choice)+'.';
 areaCards()
}
$('areaBtn').onclick=()=>{
 if(!hasPair())return;
 $('areaSource').textContent=(choice>=5?satLabels[choice]:'Sentinel-2')+' · Cuenca';
 $('areaTitle').textContent=choice===5?'Cambio de la intensidad de lluvia':choice===6?'Cambio de humedad superficial':'Cambio de los índices';
 $('areaMethod').textContent=choice<5?opticalMethod:'B − A sobre la superficie válida común de la cuenca. Cada píxel se pondera por la superficie que ocupa en la malla del MDT de 5 m. El detalle del producto sigue siendo el de la imagen original.';
 $('areaCaution').textContent=choice<5?opticalCaution:choice===5?'Las diferencias están en mm/h. Para obtener milímetros acumulados hay que integrar la intensidad en el tiempo.':'Las diferencias entre porcentajes de saturación se expresan en puntos porcentuales (p. p.).';
 $('limitChange').value=num(limitFor(choice)/1000,3);
 updateLimit();$('areaPanel').showModal()
};
$('limitChange').oninput=updateLimit;
$('backSwipe').onclick=()=>{
 $('areaPanel').close();
 if(!recordsFor(choice).every(Boolean))choice=areaIndices().find(i=>comparison(i));
 period=2;refreshSat();hint()
};
$('areasCsv').onclick=()=>{
 const rows=['Índice;Fecha A;Fecha B;Tolerancia;Media A;Media B;Cambio B-A;Superficie común (ha);Cobertura común (%);Sin datos comunes (ha);Descenso (ha);Descenso (%);Estable (ha);Estable (%);Aumento (ha);Aumento (%);Píxeles válidos;Píxeles de cuenca'];
 const days=daysFor(choice);
 if(choice>=5)rows[0]=rows[0].replace('Índice','Producto').replaceAll('Píxeles','Celdas MDT');
 for(const i of areaIndices()){
  const c=comparison(i);if(!c)continue;
  const values=[limitFor(i)/1000,c.a,c.b,c.delta,c.ha,c.coverage,c.missing,...c.groups.flatMap(g=>[g.ha,g.pct])];
  rows.push([satIds[i].toUpperCase()+unitFor(i),...days,...values.map(v=>v==null?'':v.toFixed(6).replace('.',',')),c.count,c.total].join(';'))
 }
 save(new Blob(['\ufeff'+rows.join('\r\n')+'\r\n'],{type:'text/csv;charset=utf-8'}),filePrefix+'areas_'+days.join('_').replaceAll(':','')+'.csv')
};

// A and B have independent search windows. Never silently substitute dates
// after the user has selected an acquisition or after a failed download.
function shortDate(day){return day.slice(0,10).split('-').reverse().join('/')}
const localScenes=new Map(dates.map((day,i)=>[day,scenes[i]]));
const embeddedDates=new Set(dates);
const dateSlots=['A','B'];
let dateJob=null;
const windows={A:[],B:[]};
function showDateMessage(message,error=false){
 $('dateFeedback').dataset.error=String(error);
 $('dateFeedback').textContent=message
}
function selectedDates(){return dateSlots.map(k=>$('pick'+k).value)}
function updateDateButtons(){
 const [a,b]=selectedDates(),valid=a&&b&&a<b;
 $('applyDates').disabled=!!dateJob||!valid;
 $('saveScene').disabled=!!dateJob||!scenes.length;
 $('saveScene').title='Guardar en HTML las imágenes activas del '+dates.map(shortDate).join(' y del ');
 if(!dateJob&&!valid)showDateMessage(!a||!b?'Consulta el catálogo para encontrar dos imágenes.':
   a===b?'Elige dos imágenes de días distintos.':'La toma A debe ser anterior a B.',true);
 return valid
}
function dateOffset(date,day){
 const n=(catalog3dDay(date)-catalog3dDay(day))/86400000;
 return n?(n>0?'+':'−')+Math.abs(n)+(Math.abs(n)===1?' día':' días'):'fecha exacta'
}
function targetDay(k){
 const value=$('target'+k).value;
 try{catalog3dDay(value);return value}catch(e){return null}
}
function records(k){
 const rows=new Map(windows[k].map(entry=>[entry.date,entry]));
 for(const date of localScenes.keys())if(!rows.has(date))rows.set(date,{date});
 return [...rows.values()].sort((a,b)=>a.date.localeCompare(b.date))
}
function dateChoices(k,preferred,fromSearch=false){
 const select=$('pick'+k),target=targetDay(k);
 const list=records(k);
 select.replaceChildren();$('near'+k).replaceChildren();
 const online=fromSearch&&windows[k].length;
 const near=target?nearest3dDates(online?windows[k]:list,target):{};
 for(const row of list){
  const offset=target?' · '+dateOffset(row.date,target):'';
  const details=(row.cloud!=null?' · '+num(row.cloud,1)+' % nubes':'')+(localScenes.has(row.date)?' · local':'');
  select.add(new Option(shortDate(row.date)+offset+details,row.date))
 }
 select.disabled=!list.length;
 if(!list.length)select.add(new Option('Sin imágenes',''));
 const sameDay=target&&targetDay('A')===targetDay('B');
 const suggested=sameDay?(k==='A'?near.before:near.after):near.nearest;
 if(preferred&&list.some(r=>r.date===preferred))select.value=preferred;
 else if(suggested)select.value=suggested.date;
 else if(near.nearest)select.value=near.nearest.date;
 const text=$('status'+k);
 if(!target)text.textContent='Indica el día que buscas.';
 else if(!list.length)text.textContent='Sin tomas. Amplía la ventana o admite más nubes.';
 else{
  const found=windows[k].length;
  const status=near.exact?'Hay toma exacta.':online?'Sin toma exacta con esos filtros.':'Sin toma exacta guardada.';
  text.textContent=(fromSearch?found+(found===1?' fecha disponible. ':' fechas disponibles. '):'')+status;
  for(const [key,label] of [['before','Anterior'],['exact','Exacta'],['after','Posterior']]){
   const entry=near[key];if(!entry)continue;
   const btn=el3d('button',label+' · '+shortDate(entry.date));
   btn.title=dateOffset(entry.date,target);btn.dataset.day=entry.date;
   btn.onclick=()=>{select.value=entry.date;select.onchange()};
   $('near'+k).append(btn)
  }
 }
 select.onchange=()=>{
  for(const btn of $('near'+k).children)btn.setAttribute('aria-pressed',String(btn.dataset.day===select.value));
  if(!dateJob&&updateDateButtons())describeChoice()
 };
 select.onchange()
}
function describeChoice(){
 const [a,b]=selectedDates();
 const count=[a,b].filter(d=>!localScenes.has(d)).length;
 const mode=count===0?'Ambas imágenes están disponibles sin conexión.':
   count===1?'Se descargará una imagen.':'Se descargarán dos imágenes.';
 showDateMessage(shortDate(a)+' → '+shortDate(b)+' · '+mode)
}
function localOptions(){
 for(const k of dateSlots){windows[k]=[];dateChoices(k,$('pick'+k).value)}
 updateDateButtons()
}
let requestedOptical;
function openDates(i=choice){
 if(dateJob)return;
 if(i>=5){openProduct(i);return}
 requestedOptical=i;
 $('datesTitle').textContent=i>=0?'Fechas · '+guideData[i][0]:'Elegir dos fechas';
 const now=Date.now();
 for(const [i,k] of dateSlots.entries()){
  const input=$('target'+k);
  if(!input.value)input.value=dates[i]||new Date(now-(i?0:60)*86400000).toISOString().slice(0,10)
 }
 for(const [i,k] of dateSlots.entries())dateChoices(k,dates[i],windows[k].length>0);
 if(updateDateButtons())describeChoice();
 $('datesPanel').showModal();$('datesPanel').scrollTop=0
}
$('datesBtn').onclick=()=>openDates();
for(const k of dateSlots)$('target'+k).onchange=()=>{
 windows[k]=[];dateChoices(k);
 if(updateDateButtons())showDateMessage('Pulsa Consultar Sentinel-2 para ver todas las tomas cercanas a las fechas indicadas.')
};
for(const id of ['searchRadius','cloudLimit'])$(id).onchange=localOptions;
function jobStatus(active){
 $('dateFields').disabled=active;$('stopSearch').hidden=!active;$('sceneProgress').hidden=!active;
 $('applyDates').disabled=active;$('saveScene').disabled=active||!scenes.length;
 if(!active){
  const previous=$('dateFeedback').dataset.error==='true'?$('dateFeedback').textContent:null;
  updateDateButtons();if(previous)showDateMessage(previous,true)
 }
}
function abortDates(){
 if(dateJob){dateJob.abort();showDateMessage('Cancelando…')}
}
$('stopSearch').onclick=abortDates;
$('datesPanel').onclose=abortDates;
async function job3d(work){
 if(dateJob)return;
 dateJob=new AbortController();const {signal}=dateJob;
 jobStatus(true);$('sceneProgress').removeAttribute('value');
 let failure;
 try{await work(signal)}
 catch(error){
  failure=signal.aborted?'Operación cancelada. Se conservan las imágenes anteriores.':
    error instanceof TypeError?'No se pudo acceder al servicio. Comprueba la conexión o usa las tomas guardadas.':
    error.message||'No se ha podido completar la consulta.'
 }finally{
  dateJob=null;jobStatus(false);
  if(failure)showDateMessage(failure,true)
 }
}
$('findDates').onclick=()=>job3d(async signal=>{
 const a=targetDay('A'),b=targetDay('B');
 if(!a||!b||a>b)throw Error('Indica dos fechas de interés válidas en orden cronológico.');
 const radius=Number($('searchRadius').value),cloud=Number($('cloudLimit').value);
 const search=day=>search3dDates(data3D.bbox,day,radius,cloud,signal);
 showDateMessage('Buscando tomas de Sentinel-2 alrededor de '+shortDate(a)+'…');
 const listA=await search(a);
 showDateMessage('Buscando tomas de Sentinel-2 alrededor de '+shortDate(b)+'…');
 const listB=a===b?listA:await search(b);
 signal.throwIfAborted();
 windows.A=listA;windows.B=listB;
 for(const k of dateSlots)dateChoices(k,null,true);
 if(!listA.length||!listB.length){
  showDateMessage('Sin tomas del catálogo para '+(!listA.length&&!listB.length?'A y B':!listA.length?'A':'B')+'. Amplía los días o el límite de nubes. Las tomas locales siguen disponibles.',true)
 }else if(a===b&&(!nearest3dDates(listA,a).before||!nearest3dDates(listB,b).after)){
  showDateMessage('Falta una toma anterior o posterior al suceso en el catálogo. Amplía el intervalo y revisa las fechas elegidas.',true)
 }else if(selectedDates()[0]<selectedDates()[1])describeChoice()
});
function updateDateLabels(){
 data3D.years=[...new Set(dates.map(d=>d.slice(0,4)))].join(', ');
 sentinelCredit='Contains modified Copernicus Sentinel data ('+data3D.years+')';

}
$('applyDates').onclick=()=>job3d(async signal=>{
 const selection=selectedDates();
 if(!selection[0]||!selection[1]||selection[0]>=selection[1])throw Error('Selecciona dos fechas distintas en orden cronológico.');
 const pair=[];
 for(const [i,day] of selection.entries()){
  let data=localScenes.get(day);
  if(!data){
   const record=windows[dateSlots[i]].find(r=>r.date===day);
   if(!record)throw Error('Actualiza la búsqueda de fechas.');
   const progress=(pct,msg)=>{
    $('sceneProgress').value=i*50+Math.min(100,Math.max(0,pct))*.49;
    showDateMessage(dateSlots[i]+' · '+shortDate(day)+' · '+msg)
   };
   progress(0,'Descargando la imagen…');
   try{data=await fetch3dScene(record.items,data3D,signal,progress)}
   catch(error){throw Error('Imagen '+dateSlots[i]+' del '+shortDate(day)+'. '+error.message+' Puedes elegir otra toma.')}
   signal.throwIfAborted();
   if(!data?.some(Boolean))throw Error('No hay cobertura útil el '+shortDate(day)+'. Elige otra fecha.');
  }
  pair.push(data)
 }
 signal.throwIfAborted();
 const usable=(requestedOptical>=0?[requestedOptical]:[4,2,3,0,1]).find(i=>pair[0][i]&&pair[1][i]);
 if(usable===undefined&&requestedOptical>=0)throw Error('Falta '+guideData[requestedOptical][0]+' en una de las fechas seleccionadas. Prueba otra toma.');
 if(usable===undefined)throw Error('Las fechas no tienen un producto en común. Elige otra toma.');
 showDateMessage('Preparando la comparación…');
 await prepareSat(pair,signal);
 dates.splice(0,dates.length,...selection);scenes.splice(0,scenes.length,...pair);
 dates.forEach((day,i)=>localScenes.set(day,pair[i]));
 // Bound the in-memory cache; the original offline pair remains accessible.
 for(const day of localScenes.keys()){
  if(localScenes.size<=6)break;
  if(!embeddedDates.has(day)&&!dates.includes(day))localScenes.delete(day)
 }
 updateDateLabels();
 choice=firstChoice=usable;period=2;threshold=.5;
 if(profiling)panel(false);
 setMode(3);hint();
 $('datesPanel').close()
});
function saveCurrent(){
 const marker='id="sceneData">',cut=documentShell.indexOf(marker)+marker.length;
 const json=JSON.stringify({...data3D,changeLimit:limit,productLimits,activeProduct:satIds[choice]}).replaceAll('<','\\u003c').replaceAll('>','\\u003e').replaceAll('&','\\u0026');
 save(new Blob([documentShell.slice(0,cut),json,documentShell.slice(cut)],{type:'text/html;charset=utf-8'}),
      filePrefix+(satIds[choice]||'vista')+'_'+daysFor(choice).join('_').replaceAll(':','')+'.html')
}
$('saveScene').onclick=$('saveProducts').onclick=saveCurrent;

function openProduct(i){
 const files=$('productFiles'),load=$('loadProducts'),status=$('productStatus'),panel=$('productPanel');
 $('productTitle').textContent=satLabels[i];
 $('productHelp').textContent=guideTips[i][0];
 $('productSource').textContent=i===5?
  'En QGIS, descarga Meteosat H40B desde Satélite → Meteorología. Conserva la hora UTC de cada observación.':
  'En QGIS, descarga Humedad superficial del suelo (SSM) desde Satélite → Forestal con tu cuenta de Copernicus, o procesa allí el GeoTIFF original. El HTML no necesita credenciales.';
 const slots=$('productSlots'),rows=recordsFor(i);
 slots.replaceChildren();
 if(!rows.length)slots.append(el3d('p','Sin tomas de este producto guardadas en la vista.'));
 rows.forEach((row,j)=>{
  const button=el3d('button',(j?'B · ':'A · ')+stamp(row.date));
  button.onclick=()=>{panel.close();period=j;chooseLayer(i)};
  slots.append(button)
 });
 if(rows.length===2){
  const button=el3d('button','Comparar');
  button.onclick=()=>{panel.close();period=2;chooseLayer(i)};
  slots.append(button)
 }
 $('saveProducts').disabled=!rows.length;
 files.value='';files.disabled=false;load.disabled=true;status.textContent='';
 files.onchange=()=>{
  const n=files.files.length;
  load.disabled=!n||n>2;status.dataset.error=String(n>2);
  status.textContent=n>2?'Selecciona como máximo dos tomas.':''
 };
 load.onclick=async()=>{
  if(working||load.disabled)return;
  working=true;files.disabled=load.disabled=true;
  $('saveProducts').disabled=true;slots.inert=true;
  const controller=new AbortController();
  panel.onclose=()=>controller.abort();
  status.dataset.error='false';status.textContent='Comprobando los GeoTIFF…';
  try{
   const key=satIds[i],zone=zoneFor(i),observations=[];
   for(const file of files.files){
    const {date,values}=await import3dProduct(file,key,data3D.gridInfo,zone);
    controller.signal.throwIfAborted();
    if(observations.some(o=>o.date===date))throw Error('Elige dos instantes distintos.');
    const numbers=Int32Array.from(values,v=>Number.isFinite(v)?Math.round(v*1000):-32768);
    if(!numbers.some((v,k)=>zoneMasks[i][k]&&valid3d(v,maxCode(i))))throw Error('Sin datos válidos dentro de la cuenca para '+stamp(date)+'.');
    const stream=new Blob([numbers]).stream().pipeThrough(new CompressionStream('deflate'));
    const bytes=new Uint8Array(await new Response(stream).arrayBuffer());
    let src='';
    for(let k=0;k<bytes.length;k+=24576)src+=btoa(String.fromCharCode(...bytes.subarray(k,k+24576)));
    observations.push({date,width:zone.width,height:zone.height,src})
   }
   observations.sort((a,b)=>a.date.localeCompare(b.date));
   controller.signal.throwIfAborted();
   await prepareSat(scenes,controller.signal,{...products,[key]:observations});
   products[key]=observations;
   choice=firstChoice=i;period=observations.length===2?2:0;threshold=.5;
   panel.close();setMode(3);hint()
  }catch(error){
   status.dataset.error='true';status.textContent=error.message||'No se pudieron leer las imágenes.'
  }finally{
   working=false;files.disabled=load.disabled=false;slots.inert=false;
   $('saveProducts').disabled=!recordsFor(i).length
  }
 };
 slots.inert=false;panel.showModal()
}
