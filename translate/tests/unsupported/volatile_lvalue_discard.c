int main(void) {
    int value = 42;
    (void)*(volatile int *)&value;
    return 0;
}
