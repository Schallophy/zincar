int main(void) {
    _Float16 h = 1.0f16;
    __float128 q = 1.0q;
    return (h > 0.0f16 && q > 0.0q) ? 0 : 1;
}
