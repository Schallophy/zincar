int main(void) {
    int value = 0;
    *(volatile int *)&value = 42;
    return value != 42;
}
