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
function calc(op,aa,bb){
  const a=unpack(aa),b=unpack(bb);
  if (op===2) return pack(a.n*b.n,1n,a.pow+b.pow,a.negative!==b.negative);
  if (op===3) return pack(a.n,b.n,a.pow-b.pow,a.negative!==b.negative);
  if (op===1) b.negative=!b.negative;
  const k=Math.min(a.pow,b.pow);
  const p=(a.negative?-1n:1n)*shift(a.n,a.pow-k)+(b.negative?-1n:1n)*shift(b.n,b.pow-k);
  return pack(p<0n?-p:p,1n,k,p<0n||(!p&&a.negative&&b.negative));
}
let state=0x1a2067b8;
function random(){ state=(Math.imul(state,1664525)+1013904223)>>>0; return BigInt(state);}
function randomBits(){return ((random()<<96n)|(random()<<64n)|(random()<<32n)|random())&MASK;}
function raw(e,f,neg=false){return (neg?S:0n)|(BigInt(e)<<112n)|f;}
const exponents=[0,1,2,14,8111,16270,16382,16383,16384,16496,25300,32764,32765,32766];
const thresholds=[raw(0,1n),raw(0,MASK),raw(1,0n),raw(1,1n),raw(16383,0n),raw(16383,1n),raw(16383,2n),raw(16384,0n),raw(32766,MASK),raw(16270,0n)];
const vec=[];
function push(a,b){ for(let op=0;op<4;op++) { const fields=[BigInt(op),...words(a),...words(b),...words(calc(op,a,b))]; const rec=Buffer.alloc(56); fields.forEach((x,i)=>rec.writeBigUInt64LE(x,i*8)); vec.push(rec); }}
for(const a of thresholds)for(const b of thresholds){push(a,b);push(a|S,b);push(a,b|S);push(a|S,b|S);}
for(let i=0;i<500;i++){
  const ea=exponents[Number(random()%BigInt(exponents.length))];
  let eb=exponents[Number(random()%BigInt(exponents.length))];
  if (i%4===0) eb=Math.max(0,Math.min(32766,ea+Number(random()%7n)-3));
  const a=raw(ea,randomBits()||1n,(random()&8n)!==0n);
  const b=raw(eb,randomBits()||1n,(random()&8n)!==0n);
  push(a,b);
}
fs.writeFileSync(process.argv[2],Buffer.concat(vec)); console.log(vec.length+' exact binary128 vectors');
