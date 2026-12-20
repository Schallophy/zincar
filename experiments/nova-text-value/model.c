/* Standalone model only. The calls named retain/release model compiler insertions,
 * not a proposed user API. Single-threaded; do not export this layout as an ABI. */
#define _POSIX_C_SOURCE 200809L
#include <limits.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

enum { OK = 0, NO_MEMORY = -12, RANGE = -34, BAD_UTF8 = -84 };
typedef enum { IMMUTABLE, COW } Policy;
typedef struct {
    size_t refs, len, cap;
    unsigned char bytes[];
} Storage;
typedef struct { Storage *s; size_t limit; } Text;
typedef struct { const unsigned char *p; size_t len; } View;
typedef struct { size_t allocations, frees, retained, copied, appended; } Counts;
static Counts counts;
static int fail_alloc;
static volatile uint64_t sink;
#define ASSERT(p) do { if (!(p)) { fprintf(stderr, "line %d: %s\n", __LINE__, #p); exit(1); } } while (0)
#define MAX_BYTES (SIZE_MAX - sizeof(Storage))

static Text empty(size_t limit) {
    ASSERT(limit <= MAX_BYTES);
    return (Text){NULL, limit};
}
static View view(const Text *t) {
    return t->s ? (View){t->s->bytes, t->s->len} : (View){NULL, 0};
}
static Text retain_value(Text t) {
    if (t.s) {
        /* Each counted reference requires distinct live owner storage. */
        ASSERT(t.s->refs < SIZE_MAX);
        t.s->refs++;
        counts.retained++;
    }
    return t;
}
static void release(Text *t) {
    if (t->s && --t->s->refs == 0) {
        counts.frees++;
        free(t->s);
    }
    t->s = NULL;
}
static Storage *allocate(size_t cap) {
    if (fail_alloc || cap > MAX_BYTES)
        return NULL;
    Storage *s = malloc(sizeof(*s) + cap);
    if (s) {
        *s = (Storage){.refs = 1, .len = 0, .cap = cap};
        counts.allocations++;
    }
    return s;
}
static int continuation(unsigned char x) { return x >= 0x80 && x <= 0xbf; }
static int valid(View v) {
    for (size_t i = 0; i < v.len;) {
        unsigned char b = v.p[i++];
        if (b < 0x80)
            continue;
        size_t trail;
        if (b >= 0xc2 && b <= 0xdf) trail = 1;
        else if (b >= 0xe0 && b <= 0xef) trail = 2;
        else if (b >= 0xf0 && b <= 0xf4) trail = 3;
        else return 0;
        if (v.len - i < trail) return 0;
        unsigned char second = v.p[i];
        if ((b == 0xe0 && second < 0xa0) || (b == 0xed && second > 0x9f) ||
            (b == 0xf0 && second < 0x90) || (b == 0xf4 && second > 0x8f))
            return 0;
        for (size_t j = 0; j < trail; ++j)
            if (!continuation(v.p[i++])) return 0;
    }
    return 1;
}
/* v must be a valid readable span for this call; callers may instead retain
 * a separate owner for a snapshot. No writable pointer is exported. */
static int append(Text *dst, View v, Policy p) {
    View old = view(dst);
    if (!valid(v)) return BAD_UTF8;
    if (v.len > dst->limit - old.len) return RANGE;
    if (!v.len) return OK;
    size_t needed = old.len + v.len;
    Storage *s = dst->s;
    if (p == COW && s && s->refs == 1 && needed <= s->cap) {
        memmove(s->bytes + old.len, v.p, v.len);
        s->len = needed;
    } else {
        size_t cap = needed;
        if (p == COW) {
            size_t oldcap = s ? s->cap : 0;
            size_t spare = oldcap < 16 ? 16 : oldcap + (oldcap <= MAX_BYTES / 2 ? oldcap : 0);
            if (spare > dst->limit) spare = dst->limit;
            if (s && s->refs > 1 && needed <= oldcap) spare = oldcap;
            if (spare > cap) cap = spare;
        }
        Storage *fresh = allocate(cap);
        if (!fresh) return NO_MEMORY;
        if (old.len) memcpy(fresh->bytes, old.p, old.len);
        memcpy(fresh->bytes + old.len, v.p, v.len);
        fresh->len = needed;
        counts.copied += old.len;
        release(dst);
        dst->s = fresh;
    }
    counts.appended += v.len;
    return OK;
}
static View bytes(const char *s, size_t n) {
    return (View){(const unsigned char *)s, n};
}
#define BYTES(s) bytes((s), sizeof(s) - 1)
static int equals(const Text *t, View want) {
    View got = view(t);
    return got.len == want.len && (!got.len || memcmp(got.p, want.p, got.len) == 0);
}
static uint64_t read_only(const Text *t) {
    View v = view(t);
    return v.len ? (uint64_t)v.len + v.p[0] + v.p[v.len - 1] : 0;
}
/* Return plus cleanup transfer that the language/compiler would provide. */
static int from_view(Text *out, View v, Policy p) {
    Text local = empty(out->limit);
    int rc = append(&local, v, p);
    if (rc == OK) {
        release(out);
        *out = local;
        local.s = NULL;
    }
    release(&local);
    return rc;
}
static void tests(Policy p) {
    counts = (Counts){0};
    Text a = empty(32), nil = retain_value(a);
    ASSERT(append(&nil, BYTES(""), p) == OK && counts.allocations == 0);
    release(&nil);
    ASSERT(from_view(&a, BYTES("\xe7\x8c\xab\0"), p) == OK);
    Text b = retain_value(a);
    ASSERT(a.s == b.s && counts.allocations == 1 && counts.retained == 1);
    size_t old_alloc = counts.allocations;
    /* Retaining the value and lending it read-only are different paths. */
    ASSERT(read_only(&b) > 0 && counts.allocations == old_alloc &&
           counts.retained == 1 && counts.copied == 0);
    fail_alloc = 1;
    ASSERT(append(&b, BYTES("!"), p) == NO_MEMORY && a.s == b.s);
    ASSERT(equals(&a, BYTES("\xe7\x8c\xab\0")) && equals(&b, BYTES("\xe7\x8c\xab\0")));
    fail_alloc = 0;
    ASSERT(append(&b, BYTES("!"), p) == OK);
    ASSERT(equals(&a, BYTES("\xe7\x8c\xab\0")) && equals(&b, BYTES("\xe7\x8c\xab\0!")));
    ASSERT(a.s != b.s && counts.allocations == old_alloc + 1);
    release(&a);
    ASSERT(equals(&b, BYTES("\xe7\x8c\xab\0!")));
    old_alloc = counts.allocations;
    ASSERT(append(&b, BYTES("x"), p) == OK);
    ASSERT(counts.allocations == old_alloc + (p == IMMUTABLE));
    const View bad[] = {BYTES("\xc0\x80"), BYTES("\xed\xa0\x80"),
                        BYTES("\xf4\x90\x80\x80"), BYTES("\xe2\x82"),
                        BYTES("\x80"), BYTES("\xe0\x80\x80")};
    for (size_t i = 0; i < sizeof(bad) / sizeof(*bad); ++i)
        ASSERT(append(&b, bad[i], p) == BAD_UTF8 && equals(&b, BYTES("\xe7\x8c\xab\0!x")));
    ASSERT(append(&b, BYTES("123456789012345678901234567890123"), p) == RANGE && equals(&b, BYTES("\xe7\x8c\xab\0!x")));
    fail_alloc = 1;
    ASSERT(from_view(&b, BYTES("new"), p) == NO_MEMORY && equals(&b, BYTES("\xe7\x8c\xab\0!x")));
    fail_alloc = 0;
    release(&b);
    Text c = empty(5);
    ASSERT(from_view(&c, BYTES("\xf4\x8f\xbf\xbf"), p) == OK);
    ASSERT(append(&c, BYTES("!"), p) == OK && view(&c).len == 5);
    ASSERT(append(&c, BYTES("."), p) == RANGE && view(&c).len == 5);
    ASSERT(append(&c, BYTES("\xff"), p) == BAD_UTF8 && view(&c).len == 5);
    Text same = retain_value(c);
    release(&c);
    c = same;
    same.s = NULL;
    ASSERT(view(&c).len == 5 && c.s->refs == 1);
    release(&c);
    ASSERT(counts.allocations == counts.frees);
}
static uint64_t ns(void) {
    struct timespec ts;
    ASSERT(clock_gettime(CLOCK_MONOTONIC, &ts) == 0);
    return (uint64_t)ts.tv_sec * 1000000000 + (uint64_t)ts.tv_nsec;
}
static double sample(Policy p, int sharing, View part, int rounds, int fragments) {
    counts = (Counts){0};
    uint64_t start = ns();
    uint64_t checksum = 0;
    for (int i = 0; i < rounds; ++i) {
        Text t = empty(MAX_BYTES);
        for (int n = 0; n < fragments; ++n)
            ASSERT(append(&t, part, p) == OK);
        if (sharing) {
            Text snap = retain_value(t);
            ASSERT(append(&t, BYTES("!"), p) == OK);
            ASSERT(view(&snap).len + 1 == view(&t).len);
            checksum += read_only(&snap);
            release(&snap);
        }
        checksum += read_only(&t);
        release(&t);
    }
    uint64_t elapsed = ns() - start;
    sink = checksum;
    ASSERT(counts.allocations == counts.frees);
    return elapsed / (double)rounds;
}
static int double_order(const void *a, const void *b) {
    const double x = *(const double *)a, y = *(const double *)b;
    return (x > y) - (x < y);
}
static void bench_case(const char *title, int sharing, View part, int rounds, int fragments) {
    double timings[2][7];
    Counts recorded[2];
    uint64_t sums[2];
    for (int round = 0; round < 8; ++round) {
        for (int i = 0; i < 2; ++i) {
            Policy p = (Policy)(i ^ (round & 1));
            double time = sample(p, sharing, part, rounds, fragments);
            if (round) timings[p][round - 1] = time;
            recorded[p] = counts;
            sums[p] = sink;
        }
        ASSERT(sums[0] == sums[1]);
    }
    for (Policy p = IMMUTABLE; p <= COW; p++) {
        qsort(timings[p], 7, sizeof(double), double_order);
        printf("%-15s %-9s %10.1f ns/op  %3zu alloc/op  %6zu prefix bytes recopied/op  %zu retain/op\n",
               title, p == IMMUTABLE ? "immutable" : "COW", timings[p][3],
               recorded[p].allocations / (size_t)rounds, recorded[p].copied / (size_t)rounds,
               recorded[p].retained / (size_t)rounds);
    }
}
int main(int argc, char **argv) {
    tests(IMMUTABLE);
    tests(COW);
    puts("NOVA TEXT PASS: UTF-8, snapshots, capacity, allocation failure, balanced releases");
    if (argc == 2 && strcmp(argv[1], "--bench") == 0) {
        unsigned char medium[1024];
        memset(medium, 'z', sizeof(medium));
        bench_case("tiny UTF-8", 0, BYTES("\xe7\x8c\xab"), 20000, 4);
        bench_case("medium 32 KiB", 0, (View){medium, sizeof(medium)}, 1000, 32);
        bench_case("snapshot 32 KiB", 1, (View){medium, sizeof(medium)}, 1000, 32);
    } else if (argc != 1) {
        fputs("usage: model [--bench]\n", stderr);
        return 2;
    }
    return 0;
}
