'use strict';
// Independent exact integer arithmetic against raw binary128 interchange words.
const fs = require('node:fs');
const F=1n<<112n,H=1n<<64n,S=1n<<127n,B=16383,EMAX=32767;
const MIN=-(1n<<63n),MAX=1n<<63n,MAXU=H;
const records=[];
function write(fields){ const row=Buffer.alloc(40); fields.forEach((x,i)=>row.writeBigUInt64LE(BigInt.asUintN(64,x),i*8)); records.push(row); }
function raw(exp,frac,sign=false){return (sign?S:0n)|(BigInt(exp)<<112n)|frac;}
function signedBits(x){
  if(!x)return 0n;
  const n=x<0n?-x:x, e=n.toString(2).length-1;
  const m=(n-FloorPow(n))<<(112n-BigInt(e));
  return raw(B+e,m,x<0n);
}
function FloorPow(n){return 1n<<BigInt(n.toString(2).length-1);}
function wide(x,op){const q=signedBits(x);write([BigInt(op),x,0n,q>>64n,q&(H-1n)]);}
function narrow(q,op){
  const e=Number((q>>112n)&32767n),neg=(q&S)!==0n;
  if(e===EMAX){write([BigInt(op),q>>64n,q&(H-1n),0n,0n]);return;}
  // Exact signed rational n/d with an explicit subtraction-free denominator.
  let n=(q&(F-1n))+(e?F:0n),d=1n,p=(e||1)-B-112;
  if(p>=0)n<<=BigInt(p);else d<<=BigInt(-p);
  if(neg)n=-n;
  const lower=op===2?MIN:0n, upper=op===2?MAX:MAXU;
  const ok=n>=lower*d&&n<upper*d;
  write([BigInt(op),q>>64n,q&(H-1n),ok?1n:0n,ok?n/d:0n]);
}
let rand=0x2f7c103b;
function u32(){rand=(Math.imul(rand,1664525)+1013904223)>>>0;return BigInt(rand);}
const u64=()=>(u32()<<32n)|u32();
const u112=()=>((u64()<<64n)|u64())&(F-1n);
const integers=[0n,1n,-1n,MAX-1n,MIN,MAX,MAXU-1n,1n<<48n,1n<<49n];
for(let j=0;j<64;j++){const b=1n<<BigInt(j);integers.push(b-1n,b,b+1n,-b-1n,-b,-b+1n);}
for(let j=0;j<512;j++){const b=u64();integers.push(b,BigInt.asIntN(64,b));}
for(const x of integers){
 if(MIN<=x&&x<MAX)wide(x,0);
 if(0n<=x&&x<MAXU)wide(x,1);
 if(MIN<=x&&x<MAXU){const q=signedBits(x);narrow(q,2);narrow(q,3);}
}
const narrowIntegers=[0n,1n,H-1n,0xaaaaaaaaaaaaaaaan,0x5555555555555555n];
for(const b of [7n,8n,15n,16n,31n,32n,63n]){
 const edge=1n<<b; narrowIntegers.push(edge-1n,edge,edge+1n,-edge-1n,-edge,-edge+1n);
}
for(let i=0;i<512;i++) narrowIntegers.push(u64());
for(const src of narrowIntegers)
 for(const [i,bits] of [8,16,32].entries()){
   const qs=signedBits(BigInt.asIntN(bits,src));
   const qu=signedBits(BigInt.asUintN(bits,src));
   write([BigInt(4+i),src,0n,qs>>64n,qs&(H-1n)]);
   write([BigInt(7+i),src,0n,qu>>64n,qu&(H-1n)]);
 }
const exps=[0,1,B-100,B-2,B-1,B,B+1,B+47,B+48,B+49,B+62,B+63,B+64,32766,32767];
for(const e of exps)for(const f of [0n,1n,F-1n,F-2n,F>>1n])for(const neg of [false,true]){
 const q=raw(e,f,neg);narrow(q,2);narrow(q,3);
}
for(let j=0;j<512;j++){
 const e=exps[Number(u32()%BigInt(exps.length))],q=raw(e,u112(),(u32()&8n)!==0n);
 narrow(q,2);narrow(q,3);
}
fs.writeFileSync(process.argv[2],Buffer.concat(records));
console.log(records.length+' exact integer conversion vectors');
