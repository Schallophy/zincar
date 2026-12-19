struct B { unsigned a : 3; unsigned b : 5; };
int main(void) { struct B b; b.a = 1; return (int)b.a; }
