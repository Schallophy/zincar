'use strict';
const fs = require('node:fs');
const S = 1n<<127n, F = 1n<<112n, low=(1n<<64n)-1n, B=16383;
const rows=[];
function emit(x, tag, width, signed){
  const exp=Number((x>>112n)&32767n);
  let valid=false, value=0n;
  if(exp!==32767){
    let n=(x&(F-1n))+(exp?F:0n), d=1n, shift=(exp||1)-B-112;
    if(shift>=0)n <<= BigInt(shift);
    else d <<= BigInt(-shift);
    if(x&S)n=-n;
    const top=1n<<BigInt(width-Number(signed));
    const bottom=signed?-top:0n;
    valid=bottom*d<=n && n<top*d;
    if(valid)value=n/d;
  }
  const buf=Buffer.alloc(40);
  [BigInt(tag),x>>64n,x&low,BigInt(valid),BigInt.asUintN(64,value)]
    .forEach((v,i)=>buf.writeBigUInt64LE(v,8*i));
  rows.push(buf);
}
const raw=(e,m=0n,negative=false)=>(negative?S:0n)|(BigInt(e)<<112n)|m;
function finiteDyadic(n,divisorBits){
  const abs=n<0n?-n:n;
  if(!abs)return 0n;
  const top=abs.toString(2).length-1;
  return raw(B+top-divisorBits,(abs<<BigInt(112-top))-F,n<0n);
}
let state=0x04f2b9c5;
const rand=()=>BigInt(state=(Math.imul(state,1664525)+1013904223)>>>0);
function checkOracle(tag,width,signed,q,expected){
  emit(q,tag,width,signed);
  const row=rows.pop(), valid=row.readBigUInt64LE(24), actual=row.readBigUInt64LE(32);
  if(expected===null ? valid!==0n : valid!==1n||actual!==BigInt.asUintN(64,expected))
    throw new Error('oracle interval contract mismatch for destination '+tag);
}
for(const [tag,width] of [8,16,32,8,16,32].entries()){
  const signed=tag<3, top=1n<<BigInt(width-Number(signed));
  // Sanity anchors do not depend on interpreting IEEE exponent fields.
  // All test operands below are exact quarters.
  const anchor=(quarters,want)=>checkOracle(tag,width,signed,finiteDyadic(quarters,2),want);
  anchor(4n*top-1n,top-1n); // Fraction above the largest integer but inside the interval.
  anchor(4n*top,null);
  anchor(4n*top+1n,null);
  anchor(-1n,signed?0n:null);
  if(signed){
    anchor(-4n*top,-top);
    anchor(-4n*top-1n,null); // Fraction below signed minimum, reject before truncation.
    anchor(-4n*top+1n,-top+1n);
  }
  checkOracle(tag,width,signed,0n,0n);
  checkOracle(tag,width,signed,S,0n);
  checkOracle(tag,width,signed,S|1n,signed?0n:null);
  const anchors=[-top,-top+1n,-1n,0n,1n,top-2n,top-1n,top,top+1n];
  const test=x=>emit(x,tag,width,signed);
  for(const sign of [0n,S])for(const x of [0n,1n,2n,F-1n,F,F+1n,
    raw(32766,F-1n),raw(32767),raw(32767,1n),raw(32767,F>>1n)])test(x|sign);
  for(const n of anchors){
    for(let delta=-17n;delta<=17n;delta++)test(finiteDyadic(16n*n+delta,4));
    if(n!==0n){
      const bits=finiteDyadic(n,0);
      for(let delta=-4n;delta<=4n;delta++)test(bits+delta);
    }
  }
  const exponents=[0,1,2,B-112,B-1,B,B+1,B+width-2,B+width-1,B+width,B+width+1,32766,32767];
  for(let i=0;i<256;i++){
    const field=exponents[Number(rand()%BigInt(exponents.length))];
    const mantissa=((rand()<<96n)|(rand()<<64n)|(rand()<<32n)|rand())&(F-1n);
    test(raw(field,mantissa,!!(rand()&32n)));
  }
}
fs.writeFileSync(process.argv[2],Buffer.concat(rows));
console.log(rows.length+' exact checked f128 integer-destination vectors');
