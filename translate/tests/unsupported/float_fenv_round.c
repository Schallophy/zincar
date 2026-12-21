#pragma STDC FENV_ROUND FE_DOWNWARD
double inc(double x) { return x + 1.0; }
int main(void) { return inc(1.0) > 0.0 ? 0 : 1; }
