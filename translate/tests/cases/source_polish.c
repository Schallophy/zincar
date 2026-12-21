#include <stdint.h>

#define STEP(dst, ptr, k) do { \
    (dst) = (uint32_t)((dst) + (uint32_t)((ptr)[0]) * (k)); \
    (ptr)++; \
} while (0)

static uint32_t macro_loop(const uint8_t *bytes, int n) {
    uint32_t sum = 0x80000000u;
    int i = 0;
    while (i < n) {
        STEP(sum, bytes, 3u);
        i++;
    }
    return sum;
}

static int once_scope(int x, int *out) {
    *out = 0;
    do {
        int local = x + 2;
        *out += local;
        x = local * 2;
    } while (0);
    int local = 99;
    return x + local;
}

static int once_continue(int x, int *trace) {
    int count = 0;
    do {
        count += 1;
        if (x > 0) continue;
        count += 10;
    } while (0);
    *trace += count;
    return count;
}

static int once_break_outer(int guard, int *trace) {
    int total = 0;
    for (int i = 0; i < 3; i++) {
        do {
            total += 1;
            if (guard) break;
            total += 100;
        } while (0);
        total += 10;
    }
    *trace += total;
    return total;
}

static int once_nested_loop(int n) {
    int total = 0;
    do {
        for (int i = 0; i < n; i++) {
            if (i == 1) continue;
            total += i;
        }
        total += 10;
    } while (0);
    return total;
}

static int once_switch(int v) {
    int r = 0;
    do {
        switch (v) {
            case 1: r = 10; break;
            default: r = 20; break;
        }
        r += 1;
    } while (0);
    return r;
}

static int do_cond_side_effect(int *n) {
    int count = 0;
    do {
        count += 1;
    } while (((*n) += 1, 0));
    return count;
}

static int constant_ifs(int n) {
    int r = 0;
    if (1) { r += 1; }
    if (0) { r += 100; } else if (0) { r += 200; } else { r += 2; }
    if (0) { int skipped = n; r += skipped; }
    if (1) { int kept = 4; r += kept; }
    return r;
}

static int condition_effects(int *n) {
    int r = 0;
    if ((*n += 1)) { r += 1; } else { r += 2; }
    while ((*n -= 1) > 0) { r += 4; }
    return r;
}

static int constant_loops(int n) {
    int x = n;
    while (0) { x += 100; }
    int unreachable = 0;
    for (; 0; unreachable++) { x += 200; }
    int hits = 0;
    while (1) {
        hits++;
        if (hits >= 3) break;
    }
    for (int i = 0; 1; i++) {
        hits += i;
        if (i >= 2) break;
    }
    return x + hits * 10 + unreachable;
}

static int truth_builtins(int x) {
    if (__builtin_expect(!!(x > 0), 1)) {
        return !!(x & 1);
    }
    if (__builtin_expect(!!!(x == -1), 0)) {
        return 2;
    }
    return 0;
}

static int truth_expect_cond(int x) {
    if (__builtin_expect(x, 1)) {
        return 1;
    }
    return 0;
}

static int dead_for_init(int *n) {
    for ((*n) += 1; 0; ) {
        *n += 100;
    }
    int hits = 0;
    for (int i = ((*n) += 1); 0; i++) {
        hits += i;
    }
    return *n + hits;
}

static int empty_blocks(void) {
    { }
    { ; }
    if (1) { }
    while (0) { }
    return 0;
}

int main(void) {
    uint8_t bytes[3] = {2, 3, 4};
    if (macro_loop(bytes, 3) != (uint32_t)(0x80000000u + 2u * 3u + 3u * 3u + 4u * 3u)) return 1;
    int out = 0;
    if (once_scope(5, &out) != 113 || out != 7) return 2;
    int trace = 0;
    if (once_continue(1, &trace) != 1 || trace != 1) return 3;
    trace = 0;
    if (once_continue(0, &trace) != 11 || trace != 11) return 4;
    trace = 0;
    if (once_break_outer(1, &trace) != 33 || trace != 33) return 5;
    trace = 0;
    if (once_break_outer(0, &trace) != 333 || trace != 333) return 6;
    if (once_nested_loop(4) != 15) return 7;
    if (once_switch(1) != 11 || once_switch(2) != 21) return 12;
    int n = 0;
    if (do_cond_side_effect(&n) != 1 || n != 1) return 8;
    if (constant_ifs(9) != 7) return 9;
    n = 0;
    if (condition_effects(&n) != 1 || n != 0) return 10;
    if (constant_loops(5) != 65) return 11;
    n = 0;
    if (dead_for_init(&n) != 2 || n != 2) return 13;
    if (truth_builtins(3) != 1 || truth_builtins(-1) != 0 || truth_builtins(0) != 2) return 14;
    if (truth_expect_cond(0) != 0 || truth_expect_cond(5) != 1) return 15;
    if (empty_blocks() != 0) return 12;
    return 0;
}
