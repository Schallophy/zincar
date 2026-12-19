union U { int i; unsigned u; };
int main(void) { union U v; v.i = 1; return v.u; }
