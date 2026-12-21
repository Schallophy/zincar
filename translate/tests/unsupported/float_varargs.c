double pick(int n, ...) { return n > 0 ? 1.0 : -1.0; }
int main(void) { return pick(1) > 0.0 ? 0 : 1; }
