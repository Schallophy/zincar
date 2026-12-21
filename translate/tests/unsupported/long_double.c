long double add_ld(long double x, long double y) { return x + y; }
int main(void) { return add_ld(1.0L, 2.0L) > 0.0L ? 0 : 1; }
