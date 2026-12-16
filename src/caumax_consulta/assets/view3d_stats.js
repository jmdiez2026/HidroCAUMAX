// Satellite indices in portable scenes are signed thousandths. Integer differences
// keep the exact thresholds (e.g. +0.050) in the stable category.
function valid3d(value,max=1000){
 return value>=(max===1000?-1000:0)&&value<=max
}
function mean3dIndex(values,mask,max=1000){
 let sum=0,count=0;
 for(let i=0;i<mask.length;i++)if(mask[i]&&valid3d(values[i],max)){
  sum+=values[i]*mask[i];count+=mask[i];
 }
 return count?sum/(count*1000):null
}
function compare3dIndex(a,b,mask,pixelArea,limit,max=1000){
 if(a.length!==mask.length||b.length!==mask.length||!Number.isFinite(pixelArea)||pixelArea<=0||
    !Number.isInteger(limit)||limit<0||limit>(max===1000?2000:max))throw Error('Malla o tolerancia de comparación incorrecta.');
 const counts=[0,0,0];
 let total=0,count=0,sumA=0,sumB=0;
 for(let i=0;i<mask.length;i++){
  if(!mask[i])continue;
  const weight=mask[i];
  total+=weight;
  if(!valid3d(a[i],max)||!valid3d(b[i],max))continue;
  count+=weight;sumA+=a[i]*weight;sumB+=b[i]*weight;
  const d=b[i]-a[i];
  counts[d < -limit?0:d>limit?2:1]+=weight;
 }
 const ha=pixelArea/10000;
 return {total,count,ha:count*ha,missing:(total-count)*ha,coverage:total?100*count/total:0,
   a:count?sumA/(count*1000):null,b:count?sumB/(count*1000):null,
   delta:count?(sumB-sumA)/(count*1000):null,
   groups:counts.map(n=>({cells:n,ha:n*ha,pct:count?100*n/count:null}))}
}
