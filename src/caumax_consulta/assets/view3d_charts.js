// Common chart actions for the exported, offline scene.
const chartBooks=@@VIEW_CHART_WORKBOOKS@@;
const workbookMime='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet';

function documentArchive(files){
 const encoder=new TextEncoder(),locals=[],directory=[];
 const table=Uint32Array.from({length:256},(_,index)=>{
  let value=index;
  for(let bit=0;bit<8;bit++)value=(value>>>1)^((value&1)?0xedb88320:0);
  return value;
 });
 let offset=0,directorySize=0;
 for(const [name,markup] of Object.entries(files)){
  const filename=encoder.encode(name),data=encoder.encode(markup);
  let checksum=0xffffffff;
  for(const byte of data)checksum=(checksum>>>8)^table[(checksum^byte)&255];
  checksum^=0xffffffff;
  const local=new DataView(new ArrayBuffer(30)),entry=new DataView(new ArrayBuffer(46));
  local.setUint32(0,0x04034b50,true);local.setUint16(4,20,true);
  local.setUint16(12,33,true);local.setUint32(14,checksum,true);
  local.setUint32(18,data.length,true);local.setUint32(22,data.length,true);
  local.setUint16(26,filename.length,true);
  entry.setUint32(0,0x02014b50,true);entry.setUint16(4,20,true);entry.setUint16(6,20,true);
  entry.setUint16(14,33,true);entry.setUint32(16,checksum,true);
  entry.setUint32(20,data.length,true);entry.setUint32(24,data.length,true);
  entry.setUint16(28,filename.length,true);entry.setUint32(42,offset,true);
  locals.push(local.buffer,filename,data);directory.push(entry.buffer,filename);
  offset+=local.byteLength+filename.length+data.length;
  directorySize+=entry.byteLength+filename.length;
 }
 const end=new DataView(new ArrayBuffer(22)),count=Object.keys(files).length;
 end.setUint32(0,0x06054b50,true);
 end.setUint16(8,count,true);end.setUint16(10,count,true);
 end.setUint32(12,directorySize,true);end.setUint32(16,offset,true);
 return new Blob([...locals,...directory,end.buffer],{type:workbookMime});
}

function chartWorkbook(id,rows){
 const files={...chartBooks[id]},sheetPath='xl/worksheets/sheet1.xml',chartPath='xl/charts/chart1.xml';
 const body=rows.map(([x,y],i)=>{
  const n=i+2;
  return `<row r="${n}"><c r="A${n}"><v>${x}</v></c><c r="B${n}"><v>${y}</v></c></row>`;
 }).join('');
 files[sheetPath]=files[sheetPath].replace(/<row r="2">.*?<\/row>/,()=>body);
 files[chartPath]=files[chartPath].replace(/<c:numRef><c:f>Datos!\$([AB])\$2:\$[AB]\$2<\/c:f>.*?<\/c:numRef>/g,(_,column)=>{
  const index=column==='A'?0:1;
  const cache=rows.map((row,i)=>`<c:pt idx="${i}"><c:v>${row[index]}</c:v></c:pt>`).join('');
  return `<c:numRef><c:f>Datos!$${column}$2:$${column}$${rows.length+1}</c:f><c:numCache><c:formatCode>General</c:formatCode><c:ptCount val="${rows.length}"/>${cache}</c:numCache></c:numRef>`;
 });
 return documentArchive(files);
}

function sceneChartImage(paint){
 const image=document.createElement('canvas');
 paint(image,3);
 const ctx=image.getContext('2d');
 ctx.resetTransform();ctx.globalCompositeOperation='destination-over';ctx.fillStyle='#10262f';
 ctx.fillRect(0,0,image.width,image.height);
 return image;
}

function chartPng(paint){
 return new Promise((resolve,reject)=>sceneChartImage(paint).toBlob(
  blob=>blob?resolve(blob):reject(Error('No se pudo crear el PNG.')),'image/png'));
}

function navigateChart(source,paint){
 const dialog=document.createElement('dialog'),viewport=document.createElement('div'),image=sceneChartImage(paint);
 dialog.style.width='min(920px,94vw)';
 viewport.style.cssText='overflow:auto;max-height:65vh;cursor:grab;touch-action:none';
 image.style.display='block';
 dialog.append(viewport);viewport.append(image);document.body.append(dialog);
 const controls=document.createElement('div');
 controls.className='row';controls.style.marginTop='12px';dialog.append(controls);
 let width,start;
 function resize(next){
  width=Math.max(viewport.clientWidth*.25,Math.min(image.width*2,next));
  image.style.width=width+'px';
 }
 for(const [label,action] of [['−',()=>resize(width/1.25)],['+',()=>resize(width*1.25)],
                             ['Encajar',()=>resize(viewport.clientWidth)],['Cerrar',()=>dialog.close()]]){
  const button=document.createElement('button');button.textContent=label;button.onclick=action;controls.append(button);
 }
 viewport.addEventListener('wheel',e=>{
  e.preventDefault();
  const before=width,point=e.clientX-viewport.getBoundingClientRect().left;
  const position=(viewport.scrollLeft+point)/before;
  resize(before*Math.pow(1.25,-Math.sign(e.deltaY)));
  viewport.scrollLeft=position*width-point;
 },{passive:false});
 viewport.onpointerdown=e=>{
  if(e.button!==0)return;
  viewport.setPointerCapture(e.pointerId);
  start=[e.clientX,e.clientY,viewport.scrollLeft,viewport.scrollTop];
 };
 viewport.onpointermove=e=>{
  if(start&&viewport.hasPointerCapture(e.pointerId)){
   viewport.scrollLeft=start[2]+start[0]-e.clientX;
   viewport.scrollTop=start[3]+start[1]-e.clientY;
  }
 };
 viewport.onlostpointercapture=()=>{start=null};
 dialog.addEventListener('close',()=>{dialog.remove();source.focus()},{once:true});
 dialog.showModal();
 resize(viewport.clientWidth);
}

function installSceneChartMenu(plot,paint,data,name){
 const menu=document.createElement('div');
 menu.setAttribute('role','menu');menu.hidden=true;
 menu.style.cssText='position:fixed;z-index:1000;padding:4px;background:#10262f;'
     +'border:1px solid #688089;border-radius:6px;box-shadow:0 4px 14px #0008';
 (plot.closest('dialog')||document.body).append(menu);
 plot.tabIndex=0;
 function close(){
  if(menu.hidden)return;
  menu.hidden=true;plot.focus();
 }
 const actions=[
  ['Guardar imagen',async()=>save(await chartPng(paint),filePrefix+name+'.png')],
  ['Copiar',()=>{
   if(!navigator.clipboard||!window.ClipboardItem)throw Error('El navegador no permite copiar imágenes.');
   return navigator.clipboard.write([new ClipboardItem({'image/png':chartPng(paint)})]);
  }],
  ['Exportar XLS',()=>save(chartWorkbook(plot.id,data()),filePrefix+name+'.xlsx')],
  ['Zoom/Desplazar',()=>navigateChart(plot,paint)],
 ];
 for(const [label,action] of actions){
  const button=document.createElement('button');
  button.style.cssText='display:block;width:100%;text-align:left;margin:1px 0';
  button.setAttribute('role','menuitem');button.textContent=label;
  button.onclick=async()=>{
   close();
   try{await action()}catch(error){alert(error.message)}
  };
  menu.append(button);
 }
 function show(x,y){
  menu.hidden=false;
  menu.style.left=Math.max(2,Math.min(x,innerWidth-menu.offsetWidth-2))+'px';
  menu.style.top=Math.max(2,Math.min(y,innerHeight-menu.offsetHeight-2))+'px';
  menu.firstElementChild.focus();
 }
 plot.addEventListener('contextmenu',e=>{e.preventDefault();show(e.clientX,e.clientY)});
 plot.addEventListener('keydown',e=>{
  if(e.key==='ContextMenu'||(e.shiftKey&&e.key==='F10')){
   e.preventDefault();
   const r=plot.getBoundingClientRect();
   show(r.left+r.width/2,r.top+r.height/2);
  }
 });
 menu.addEventListener('keydown',e=>{
  if(e.key==='Escape'){e.preventDefault();e.stopPropagation();close()}
 });
 document.addEventListener('pointerdown',e=>{if(!menu.contains(e.target))close()});
 const owner=plot.closest('dialog');
 if(owner)owner.addEventListener('close',()=>{menu.hidden=true});
}

installSceneChartMenu(graph,(target,scale)=>chart(target,scale),
                     ()=>samples.map(row=>[row.d,row.h]),'perfil');
installSceneChartMenu(hy,(target,scale)=>drawHypso(hyPct,target,scale),()=>hypso,'curva_hipsometrica');
