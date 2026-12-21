struct S { double x; };
int main(void) {
    struct S s;
    s.x = 1.0;
    return s.x > 0.0 ? 0 : 1;
}
