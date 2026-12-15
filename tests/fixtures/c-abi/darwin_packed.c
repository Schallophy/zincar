#include <stdint.h>

extern int8_t z_tiny(int8_t, uint16_t);
extern void z_note(uint32_t);
extern int16_t z_packed(int64_t,int64_t,int64_t,int64_t,int64_t,int64_t,int64_t,int64_t,
                       float,double,float,double,float,double,float,double,
                       int8_t,float,uint8_t,int16_t,double,uint16_t,int32_t,uint64_t);

static uint32_t noted;
void c_note(uint32_t v) { noted = v; }
int8_t c_tiny(int8_t a, uint16_t b) { return (a == -119 && b == 65521) ? -101 : 0; }
int16_t c_packed(int64_t a,int64_t b,int64_t c,int64_t d,int64_t e,int64_t f,int64_t g,int64_t h,
                 float j,double k,float l,double m,float n,double o,float q,double r,
                 int8_t s,float t,uint8_t u,int16_t v,double w,uint16_t x,int32_t y,uint64_t z) {
    if (a!=1||b!=2||c!=3||d!=4||e!=5||f!=6||g!=7||h!=8 ||
        j!=9||k!=10||l!=11||m!=12||n!=13||o!=14||q!=15||r!=16 ||
        s!=-117||t!=19.5f||u!=244||v!=-26009||w!=-23.5||x!=64156||y!=INT32_MIN||z!=UINT64_MAX) return 0;
    return v;
}
int main(void) {
    z_note(UINT32_MAX);
    if (noted != UINT32_MAX || z_tiny(-119,65521) != -101) return 1;
    return z_packed(1,2,3,4,5,6,7,8,9,10,11,12,13,14,15,16,
                    -117,19.5f,244,-26009,-23.5,64156,INT32_MIN,UINT64_MAX) != -26009;
}
