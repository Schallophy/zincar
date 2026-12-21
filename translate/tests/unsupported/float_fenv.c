#pragma STDC FENV_ACCESS ON
double inc(double x) { return x + 1.0; }
int main(void) { return inc(1.0) > 0.0 ? 0 : 1; }
