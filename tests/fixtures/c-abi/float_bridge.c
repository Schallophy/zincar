#include <stdint.h>
#include <string.h>

static uint32_t b32(float x) { uint32_t r; memcpy(&r, &x, sizeof r); return r; }
static uint64_t b64(double x) { uint64_t r; memcpy(&r, &x, sizeof r); return r; }
static float f32(uint32_t x) { float r; memcpy(&r, &x, sizeof r); return r; }
static double f64(uint64_t x) { double r; memcpy(&r, &x, sizeof r); return r; }

extern float z_raw32(float), z_round32(float);
extern double z_round64(double);
extern float z_mix(int64_t,int64_t,int64_t,int64_t,int64_t,int64_t,int64_t,
                   double,float,double,float,double,float,double,float,double,float);

static unsigned calls;
float c_f32(float x) { ++calls; return x; }
double c_f64(double x) { ++calls; return x; }
float c_mix(int64_t a,int64_t b,int64_t c,int64_t d,int64_t e,int64_t f,int64_t g,
            double x,float y,double z,float p,double q,float r,double s,float t,double u,float v) {
    if (a!=1||b!=2||c!=3||d!=4||e!=5||f!=6||g!=-7 ||
        b64(x)!=1||b32(y)!=2||b64(z)!=3||b32(p)!=4||b64(q)!=5||
        b32(r)!=6||b64(s)!=7||b32(t)!=8||b64(u)!=9) return f32(0);
    return v;
}

extern double z_split(double,float,double,float,double,float,double,float,double,
                      int64_t,int64_t,int64_t,int64_t,int64_t,int64_t,int64_t,float,int64_t);

double c_split(double x,float y,double z,float p,double q,float r,double s,float t,double u,
               int64_t a,int64_t b,int64_t c,int64_t d,int64_t e,int64_t f,int64_t g,float v,int64_t h) {
    if (b32(c_mix(a,b,c,d,e,f,g,x,y,z,p,q,r,s,t,f64(9),v)) != 10 || h != -8) return f64(0);
    return u;
}

int main(void) {
    uint32_t cases32[]={0,UINT32_C(0x80000000),1,UINT32_C(0x7f800000),
                        UINT32_C(0xff800000),UINT32_C(0x7fc12345)};
    uint64_t cases64[]={0,UINT64_C(0x8000000000000000),1,UINT64_C(0x7ff0000000000000),
                        UINT64_C(0xfff0000000000000),UINT64_C(0x7ff8000000012345)};
    for (unsigned i=0;i<6;i++) {
        if (b32(z_raw32(f32(cases32[i])))!=cases32[i] ||
            b32(z_round32(f32(cases32[i])))!=cases32[i] ||
            b64(z_round64(f64(cases64[i])))!=cases64[i]) return 1;
    }
    if (calls!=12) return 2;
    if (b32(z_mix(1,2,3,4,5,6,-7,f64(1),f32(2),f64(3),f32(4),f64(5),
                  f32(6),f64(7),f32(8),f64(9),f32(cases32[5])))!=cases32[5]) return 3;
    if (b64(z_split(f64(1),f32(2),f64(3),f32(4),f64(5),f32(6),f64(7),f32(8),f64(cases64[5]),
                    1,2,3,4,5,6,-7,f32(10),-8))!=cases64[5]) return 4;
    return 0;
}
