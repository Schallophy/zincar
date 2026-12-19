int g(int x) { return x + 1; }
int main(void) { int (*fp)(int) = g; return fp(1); }
