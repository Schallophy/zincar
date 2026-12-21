int main(void) {
    double x = 1.0;
    void *p = &x;
    return p != 0 ? 0 : 1;
}
