long long plain(long long n) { return n; }

long long written(long long n) {
    long long n_local = 3;
    ++n;
    return n * 10 + n_local;
}

static void bump(long long *p) { *p += 2; }

long long addressed(long long n) {
    bump(&n);
    return n;
}

long long reserved(long long module) { return module; }

static long long copied(long long n, const unsigned char *bytes) {
    __builtin_memcpy(&n, bytes, 8);
    return n;
}

int main(void) {
    unsigned char bytes[8] = {42, 0, 0, 0, 0, 0, 0, 0};
    return !(plain(4) == 4 && written(4) == 53 &&
             addressed(4) == 6 && reserved(2) == 2 && copied(4, bytes) == 42);
}
