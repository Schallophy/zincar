int main(void) {
    int value = 42;
    return *(volatile int *)&value == 42 ? 0 : 1;
}
