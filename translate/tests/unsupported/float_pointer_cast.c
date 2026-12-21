int main(void) {
    unsigned long raw = 0;
    return *(float *)raw > 0.0f ? 0 : 1;
}
