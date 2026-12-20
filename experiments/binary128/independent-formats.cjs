'use strict';
const fs=require('node:fs');
const format=(exp,frac)=>({exp:BigInt(exp), frac:BigInt(frac), mask:(1n<<BigInt(exp))-1n,
                          bias:(1n<<BigInt(exp-1))-1n, width:BigInt(exp+frac)});
const quad=format(15,112),f32=format(8,23),f64=format(11,52);
const mask=f=>(1n<<f.frac)-1n, hot=f=>1n<<f.frac, sig=f=>1n<<f.width, U64=(1n<<64n)-1n;
const bits=(f,neg,ef,m)=>(neg?sig(f):0n)|(ef<<f.frac)|m;
function fromBits(f,x){
 const ef=(x>>f.frac)&f.mask, fraction=x&mask(f), neg=(x&sig(f))!==0n;
 const exp=(ef||1n)-f.bias-f.frac;
 return {ef,fraction,neg,exp,n:fraction+(ef?hot(f):0n)};
}
function round(n,delta){
 if(delta>=0n)return n<<delta;
 const d=1n<<(-delta), q=n/d, tail=n%d;
 return q+((tail*2n>d||(tail*2n===d&&(q&1n)))?1n:0n);
}
function finite(out,v){
 if(!v.n)return bits(out,v.neg,0n,0n);
 let exp=BigInt(v.n.toString(2).length-1)+v.exp, min=1n-out.bias, max=out.mask-1n-out.bias;
 if(exp>max)return bits(out,v.neg,out.mask,0n);
 if(exp<min)return bits(out,v.neg,0n,round(v.n,v.exp-min+out.frac));
 let n=round(v.n,v.exp-exp+out.frac);
 if(n===2n*hot(out)){n=hot(out);exp++;}
 if(exp>max)return bits(out,v.neg,out.mask,0n);
 return bits(out,v.neg,exp+out.bias,n-hot(out));
}
function convert(out,input,x){
 const v=fromBits(input,x);
 if(v.ef!==input.mask)return finite(out,v);
 if(!v.fraction)return bits(out,v.neg,out.mask,0n);
 if(out.frac>=input.frac)return bits(out,v.neg,out.mask,v.fraction<<(out.frac-input.frac));
 return bits(out,false,out.mask,hot(out)>>1n);
}
const buf=[];
function record(op,a,b,c,d){const row=Buffer.alloc(40);[op,a,b,c,d].forEach((x,i)=>row.writeBigUInt64LE(x,i*8));buf.push(row);}
function expand(f,x){const q=convert(quad,f,x);record(f===f32?0n:1n,x,0n,q>>64n,q&U64);}
function shrink(f,q){record(f===f32?2n:3n,q>>64n,q&U64,convert(f,quad,q),0n);}
let state=0x77a14542;
function rand(){state=(Math.imul(state,1664525)+1013904223)>>>0;return BigInt(state);}
const u64=()=>(rand()<<32n)|rand();
for(const f of [f32,f64]){
 const edge=[0n,1n,2n,f.bias-1n,f.bias+1n,f.mask-2n,f.mask-1n,f.mask];
 for(const ef of edge)for(const fr of [0n,1n,2n,hot(f)>>1n,mask(f)-1n,mask(f)])for(const s of [false,true]){
  const value=bits(f,s,ef,fr);expand(f,value);
  const q=convert(quad,f,value);shrink(f,q);
  if(((q>>112n)&quad.mask)!==quad.mask&&q!==0n){
   const magnitude=q&(sig(quad)-1n), sign=q&sig(quad);
   for(const d of [-1n,1n]) if(magnitude+d>=0n)shrink(f,sign|(magnitude+d));
  }
 }
 for(let i=0;i<350;i++)expand(f,u64()&((1n<<(f.width+1n))-1n));
 const min=1n-f.bias, max=f.mask-1n-f.bias;
 const exps=[min-f.frac-2n,min-f.frac-1n,min-f.frac,min-2n,min-1n,min,min+1n,-2n,-1n,0n,1n,max-1n,max,max+1n];
 for(const e of exps)for(const s of [false,true]){
  const shift=quad.frac-f.frac+(e<min?min-e:0n);
  const mid=1n<<(shift-1n);
  for(const r of [0n,1n,mid-1n,mid,mid+1n,2n*mid-1n,2n*mid,3n*mid-1n,3n*mid,3n*mid+1n,mask(quad)])
   if(r<hot(quad))shrink(f,bits(quad,s,e+quad.bias,r));
 }
 for(let i=0;i<600;i++){
  const e=exps[Number(rand()%BigInt(exps.length))], q=bits(quad,(rand()&8n)!==0n,e+quad.bias,
                                                          ((u64()<<64n)|u64())&mask(quad));
  shrink(f,q);
 }
 for(const w of [0n,1n,mask(quad),hot(quad)>>1n])for(const s of [false,true]){
  shrink(f,bits(quad,s,0n,w));shrink(f,bits(quad,s,quad.mask,w));
 }
}
fs.writeFileSync(process.argv[2],Buffer.concat(buf));
console.log(buf.length+' exact floating format conversion vectors');
