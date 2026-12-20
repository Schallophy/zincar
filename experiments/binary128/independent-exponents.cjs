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

function scale(raw,n){
  if(isNaN(raw))return QNAN;
  if(isInf(raw)||isZero(raw))return raw;
  const x=unpack(raw), adjusted=BigInt(x.pow)+n;
  if(adjusted>20000n)return (raw&S)|INF;
  if(adjusted< -20000n)return raw&S;
  return pack(x.n,1n,Number(adjusted),x.negative);
}
function fraction(raw){
  if(isNaN(raw))return [QNAN,0];
  if(isInf(raw)||isZero(raw))return [raw,0];
  const x=unpack(raw);
  const shift=x.n.toString(2).length;
  const exponent=x.pow+shift;
  return [pack(x.n,1n,-shift,x.negative),exponent];
}
const raw=(e,f=0n,s=false)=>(s?S:0n)|(BigInt(e)<<112n)|f;
const records=[];
function push(x,n) {
  const [f,e]=fraction(x), b=Buffer.alloc(72);
  [...words(x),BigInt.asUintN(64,n),...words(scale(x,n)),...words(f),
   BigInt.asUintN(64,BigInt(e)),(isInf(x)||isNaN(x))?0n:1n]
   .forEach((v,i)=>b.writeBigUInt64LE(v,8*i));
  records.push(b);
}
const extreme=[-(1n<<63n),-(1n<<63n)+1n,-65536n,-32767n,-16495n,-16494n,-114n,-113n,-112n,-1n,0n,1n,112n,113n,16494n,32767n,65536n,(1n<<63n)-1n];
const values=[0n,1n,2n,3n,MASK-1n,MASK,F,F+1n,F+2n,2n*F-1n,2n*F,
    raw(BIAS-1),raw(BIAS),raw(BIAS,1n),raw(32766),raw(32766,MASK),
    INF,INF+1n,QNAN|1n];
for(const v of values)for(const s of [0n,S])for(const n of extreme)push(v|s,n);
for(let i=0;i<=112;i++){
  push(1n<<BigInt(i),0n); push(S|(1n<<BigInt(i)),0n);
  for(const d of [-2n,-1n,0n,1n,2n]){
    push((1n<<BigInt(i))|1n,-BigInt(i+1)+d);
    push((1n<<BigInt(i))|1n,112n-BigInt(i)+d);
  }
}
let state=0xe327cea9;
const rnd=()=>BigInt(state=(Math.imul(state,1664525)+1013904223)>>>0);
for(let i=0;i<1000;i++){
  const exp=i%4===0?0:Number(rnd()%32767n);
  const f=((rnd()<<96n)|(rnd()<<64n)|(rnd()<<32n)|rnd())&MASK;
  const x=raw(exp,f,(rnd()&32n)!==0n);
  const [,p]=fraction(x);
  const limits=[16385,16384,16383,-16495,-16494,-16493,-16383,-16382,-16381];
  for(const l of limits)push(x,BigInt(l-p)+BigInt(Number(rnd()%5n)-2));
}
fs.writeFileSync(process.argv[2],Buffer.concat(records));
console.log(records.length+' exact scaling/decomposition vectors');
