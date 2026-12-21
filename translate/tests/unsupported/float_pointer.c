int main(void) {
    float x = 1.0f;
    float *p = &x;
    return *p > 0.0f ? 0 : 1;
}
