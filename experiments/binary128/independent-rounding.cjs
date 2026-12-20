'use strict';
const fs=require('node:fs');
const S=1n<<127n, H=1n<<64n, F=1n<<112n, INF=0x7fffn<<112n, BIAS=16383;
const raw=(e,f=0n,negative=false)=>(negative?S:0n)|(BigInt(e)<<112n)|f;
const low=x=>x&(H-1n);
function round(input,mode){
  const sign=input&S, mag=input^sign;
  if(mag>INF)return INF|(F>>1n);
  if(mag===INF)return input;
  const code=Number(mag>>112n), exponent=(code||1)-BIAS-112;
  if(exponent>=0)return input;
  const n=(mag&(F-1n))+(code?F:0n), d=1n<<BigInt(-exponent), r=n%d;
  let q=n/d;
  if((mode===1&&sign&&r)||(mode===2&&!sign&&r)||
     (mode===3&&(2n*r>d||(2n*r===d&&(q&1n)))))q++;
  if(!q)return sign;
  const e=q.toString(2).length-1;
  return raw(e+BIAS,(q<<BigInt(112-e))-F,!!sign);
}
const records=[];
function push(x){
  for(let mode=0;mode<4;mode++){
    const want=round(x,mode), b=Buffer.alloc(40);
    [BigInt(mode),x>>64n,low(x),want>>64n,low(want)].forEach((n,i)=>b.writeBigUInt64LE(n,8*i));
    records.push(b);
  }
}
for(const x of [0n,1n,F-1n,F,INF,INF+1n,INF|(F>>1n)]){ push(x); push(x|S); }
for(let e=-3;e<=114;e++){
  const unit=1n<<BigInt(Math.max(0,112-e)), tie=unit>>1n;
  const fractions=[0n,1n,F-1n,F>>1n,(F>>1n)+1n,(F>>1n)-1n];
  for(const u of [0n,unit,2n*unit,F-unit])for(const p of [-1n,0n,1n])fractions.push(u+tie+p);
  for(const f of fractions)if(f>=0n&&f<F){push(raw(BIAS+e,f));push(raw(BIAS+e,f,true));}
}
let state=0xbb300428;
const rnd=()=>BigInt(state=(Math.imul(state,1664525)+1013904223)>>>0);
for(let i=0;i<500;i++){
  const e=i%2?Number(rnd()%32767n):BIAS+Number(rnd()%158n)-25;
  const f=((rnd()<<96n)|(rnd()<<64n)|(rnd()<<32n)|rnd())&(F-1n);
  push(raw(e,f,(rnd()&32n)!==0n));
}
fs.writeFileSync(process.argv[2],Buffer.concat(records));
console.log(records.length+' exact integral rounding vectors');
