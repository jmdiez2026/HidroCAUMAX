// Satellite indices in portable scenes are signed thousandths. Integer differences
// keep the exact thresholds (e.g. +0.050) in the stable category.
function mean3dIndex(values,mask){
 let sum=0,count=0;
 for(let i=0;i<mask.length;i++)if(mask[i]&&Math.abs(values[i])<=1000){
  sum+=values[i];count++;
 }
 return count?sum/(count*1000):null
}
function compare3dIndex(a,b,mask,pixelArea,limit){
 if(a.length!==mask.length||b.length!==mask.length||!Number.isFinite(pixelArea)||pixelArea<=0||
    !Number.isInteger(limit)||limit<0||limit>2000)throw Error('Malla o tolerancia de comparación incorrecta.');
 const counts=[0,0,0];
 let total=0,count=0,sumA=0,sumB=0;
 for(let i=0;i<mask.length;i++){
  if(!mask[i])continue;
  total++;
  if(Math.abs(a[i])>1000||Math.abs(b[i])>1000)continue;
  count++;sumA+=a[i];sumB+=b[i];
  const d=b[i]-a[i];
  counts[d < -limit?0:d>limit?2:1]++;
 }
 const ha=pixelArea/10000;
 return {total,count,ha:count*ha,missing:(total-count)*ha,coverage:total?100*count/total:0,
   a:count?sumA/(count*1000):null,b:count?sumB/(count*1000):null,
   delta:count?(sumB-sumA)/(count*1000):null,
   groups:counts.map(n=>({cells:n,ha:n*ha,pct:count?100*n/count:null}))}
}
