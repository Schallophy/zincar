'use strict';
const fs = require('node:fs');
const F=1n<<112n, H=1n<<64n, S=1n<<127n, EXP=0x7fffn, MASK=F-1n, BIAS=16383;
function words(x) { return [x>>64n,x&(H-1n)]; }
function unpack(x) {
  let exponent=Number((x>>112n)&EXP);
  return {n:(x&MASK)+(exponent?F:0n), pow:(exponent?exponent-BIAS:1-BIAS)-112, negative:!!(x&S)};
}
const shift=(x,k)=>x<<BigInt(k);
function scaled(n,d,p){return p<0?[n,shift(d,-p)]:[shift(n,p),d];}
function floorLog(n,d){
  let k=n.toString(2).length-d.toString(2).length;
  const [a,b]=scaled(n,d,-k);
  return k-(a<b?1:0);
}
function nearest(n,d,scale){
  [n,d]=scaled(n,d,scale);
  let q=n/d, twice=2n*(n%d);
  if(twice>d||(twice===d&&(q&1n))) q++;
  return q;
}
function pack(n,d,pow,negative){
  const sign=negative?S:0n;
  if(!n)return sign;
  let e=floorLog(n,d)+pow;
  if(e>16383)return sign|(EXP<<112n);
  if(e < -16382) return sign|nearest(n,d,pow+16494);
  let m=nearest(n,d,pow+112-e);
  if(m===2n*F){m=F;e++;}
  if(e>16383)return sign|(EXP<<112n);
  return sign|(BigInt(e+BIAS)<<112n)|(m-F);
}

const INF=EXP<<112n, QNAN=INF|(1n<<111n);
const isNaN=x=>(x&~S)>INF, isInf=x=>(x&~S)===INF, isZero=x=>(x&~S)===0n;
function fused(a,b,c){
  if ([a,b,c].some(isNaN)) return QNAN;
  const ps=!!((a^b)&S), cs=!!(c&S);
  if (isInf(a)||isInf(b)) {
    if (isZero(a)||isZero(b)||(isInf(c)&&ps!==cs)) return QNAN;
    return INF|(ps?S:0n);
  }
  if (isInf(c)) return c;
  a=unpack(a); b=unpack(b); c=unpack(c);
  const k=Math.min(a.pow+b.pow,c.pow);
  const p=(ps?-1n:1n)*shift(a.n*b.n,a.pow+b.pow-k);
  const q=(cs?-1n:1n)*shift(c.n,c.pow-k);
  const r=p+q;
  return pack(r<0n?-r:r,1n,k,r<0n||(!p&&!q&&ps&&cs));
}
let state=0x3193cda7;
function random(){ state=(Math.imul(state,1664525)+1013904223)>>>0; return BigInt(state);}
const fraction=()=>((random()<<96n)|(random()<<64n)|(random()<<32n)|random())&MASK;
const raw=(e,f=0n,s=false)=>(s?S:0n)|(BigInt(e)<<112n)|f;
const records=[];
function push(a,b,c){
  const rec=Buffer.alloc(64);
  [...words(a),...words(b),...words(c),...words(fused(a,b,c))].forEach((x,i)=>rec.writeBigUInt64LE(x,8*i));
  records.push(rec);
}
const special=[0n,S,INF,INF|S,INF|1n,QNAN|S,1n,S|MASK,raw(16383),raw(16383,0n,true)];
for(const a of special)for(const b of special)for(const c of special)push(a,b,c);
const one=raw(BIAS), half=raw(BIAS-1), two=raw(BIAS+1), max=raw(32766,MASK), min=raw(1);
const near=[0n,1n,2n,MASK,min,min+1n,half,one-1n,one,one+1n,one+2n,two-1n,two,max-1n,max];
for(const a of near)for(const b of near){
  const x=unpack(a), y=unpack(b);
  const p=pack(x.n*y.n,1n,x.pow+y.pow,false);
  for(const c of [p,p^S,(p===INF?max:p+1n)^S,(p>0n?p-1n:1n)^S])push(a,b,c);
}
push(one+1n,one-1n,one|S); // Rescues an exact low product bit that rounded multiply loses.
push(max,two,max|S);       // Unrounded overflowing product, finite fused result.
push(1n,half,1n);         // Tie at the bottom of the subnormal range.
push(1n,half,S|1n);
const boundaries=[0,1,2,33,16270,16382,16383,16384,16496,32764,32765,32766];
for(let i=0;i<2600;i++){
  const ea=boundaries[Number(random()%BigInt(boundaries.length))];
  const eb=i%2===0?boundaries[Number(random()%BigInt(boundaries.length))]:Number(random()%32767n);
  const center=Math.max(0,Math.min(32766,ea+eb-BIAS));
  const ec=i%3===0?Number(random()%32767n):Math.max(0,Math.min(32766,center+Number(random()%9n)-4));
  const a=raw(ea,fraction(),(random()&32n)!==0n);
  const b=raw(eb,fraction(),(random()&32n)!==0n);
  const c=raw(ec,fraction(),(random()&32n)!==0n);
  push(a,b,c);
  if(i%4===0){
    const x=unpack(a),y=unpack(b);
    const p=pack(x.n*y.n,1n,x.pow+y.pow,x.negative!==y.negative);
    if (!isInf(p)) push(a,b,p^S);
  }
}
fs.writeFileSync(process.argv[2],Buffer.concat(records));
console.log(records.length+' exact single-rounding fma vectors');
