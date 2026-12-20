'use strict';
// The library uses restoring digit pairs. This oracle uses integer Newton
// iteration and compares the radicand with the square of the exact midpoint.
const fs=require('node:fs');
const F=1n<<112n,S=1n<<127n,M=(1n<<64n)-1n,E=32767n,B=16383n,INF=E<<112n,QN=INF|(F>>1n);
function sqrtInteger(n){
 let x=1n<<BigInt((n.toString(2).length+1)>>1);
 for(;;){
  const y=(x+n/x)>>1n;
  if(y>=x)return x;
  x=y;
 }
}
function unpack(x){return {ef:(x>>112n)&E, f:x&(F-1n), neg:!!(x&S)};}
function exactSqrt(x){
 const v=unpack(x);
 if(v.ef===0n&&v.f===0n)return x;
 if(v.neg||(v.ef===E&&v.f))return QN;
 if(v.ef===E)return x;
 const n=v.f+(v.ef?F:0n), p=(v.ef||1n)-B-112n;
 const e=(BigInt(n.toString(2).length-1)+p)>>1n, square=n<<(p+224n-2n*e);
 let root=sqrtInteger(square);
 const mid=2n*root+1n;
 if(4n*square>mid*mid)root++;
 if(root===2n*F)return (e+B+1n)<<112n;
 return ((e+B)<<112n)|(root-F);
}
function adjacent(x,up){
 const {ef,f,neg}=unpack(x);
 if(ef===E&&f)return QN;
 if(ef===0n&&f===0n)return (up?0n:S)|1n;
 if(x===INF&&up || x===(S|INF)&&!up)return x;
 return x+(up?(neg?-1n:1n):(neg?1n:-1n));
}
const rows=[];
function add(op,inBits,out){
 const row=Buffer.alloc(40);
 [op,inBits>>64n,inBits&M,out>>64n,out&M].forEach((u,i)=>row.writeBigUInt64LE(u,8*i));
 rows.push(row);
}
function check(x){
 add(0n,x,exactSqrt(x));
 add(1n,x,adjacent(x,true));add(2n,x,adjacent(x,false));
 const {ef,f}=unpack(x);
 const kind=ef===0n?(f?1n:0n):ef===E?(f?4n:3n):2n;
 add(3n,x,kind);
}
const testExp=[0n,1n,2n,3n,127n,8191n,16380n,16381n,16382n,16383n,16384n,16385n,32765n,32766n,32767n];
for(const exp of testExp){
 for(const fr of [0n,1n,2n,1n<<64n,(F>>1n)-1n,F>>1n,F-2n,F-1n]){
  const x=(exp<<112n)|fr;check(x);check(S|x);
 }
}
let seed=0x1dcda10a;
function next(){seed=(Math.imul(seed,1664525)+1013904223)>>>0;return BigInt(seed);}
const u64=()=>(next()<<32n)|next();
for(let i=0;i<950;i++){
 const exp=(i%2===0)?testExp[Number(next()%BigInt(testExp.length))]:next()%E;
 const x=(exp<<112n)|(((u64()<<64n)|u64())&(F-1n));
 check(x);
 if(i%3===0)check(S|x);
}
fs.writeFileSync(process.argv[2],Buffer.concat(rows));
console.log(rows.length+' exact binary128 math vectors');
