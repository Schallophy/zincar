#pragma STDC FP_CONTRACT ON
double fma_like(double x, double y, double z) { return x * y + z; }
int main(void) { return fma_like(1.0, 2.0, 3.0) > 0.0 ? 0 : 1; }
