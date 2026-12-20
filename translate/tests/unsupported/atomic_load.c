int main(void) {
    _Atomic int value = 42;
    return value == 42 ? 0 : 1;
}
