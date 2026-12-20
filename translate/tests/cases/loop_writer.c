/* Each condition has work to do before it tests the result. */
int main(void) {
    long long i = 3, total = 0;
    while ((i -= 1) > 0) total += i;

    long long checks = 0, step = 0;
    for (; (checks += 1) < 4; ++step) {
        if (step == 1) continue;
        total += 10 + step;
    }

    long long tail = 0;
    do {
        total += 2;
    } while ((tail += 1) < 2);

    long long head = 0, tests = 0;
    do {
        if ((head += 1) < 3) continue;
        total += 100;
    } while ((tests += 1) < 3);

    return !(total == 129 && i == 0 && checks == 4 && step == 3 &&
             tail == 2 && head == 3 && tests == 3);
}
