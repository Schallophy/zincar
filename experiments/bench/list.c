/* list.c — the C counterpart to list.zcr: the same 200000-node arena and 40 traversals. */
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>

enum { COUNT = 200000, NODE = 16, ARENA = COUNT * NODE };

typedef struct Node {
    int64_t val;
    struct Node *next;
} Node;

typedef struct {
    int64_t sum;
    int64_t max;
    int64_t count;
} Acc;

static Node *build(void *base, int64_t n) {
    Node *head = 0;
    int64_t i = 0;
    while (i < n) {
        Node *p = (Node *)((char *)base + i * NODE);
        p->val = (i * 13 + 7) % 10007;
        p->next = head;
        head = p;
        i = i + 1;
    }
    return head;
}

static void walk(Node *head, Acc *out) {
    out->sum = 0;
    out->max = 0;
    out->count = 0;
    Node *p = head;
    while (p != 0) {
        int64_t v = p->val;
        out->sum = out->sum + v;
        if (v > out->max) out->max = v;
        out->count = out->count + 1;
        p = p->next;
    }
}

int main(void) {
    void *base = malloc(ARENA);
    Node *head = build(base, COUNT);

    Acc *one = (Acc *)malloc(sizeof(Acc));
    walk(head, one);

    Acc *acc = (Acc *)malloc(sizeof(Acc));
    int64_t s = 0;
    int64_t r = 0;
    while (r < 120) {
        walk(head, acc);
        s = s + acc->sum;
        r = r + 1;
    }

    printf("list count=%lld sum=%lld max=%lld reps=%lld\n",
           (long long)one->count, (long long)one->sum,
           (long long)one->max, (long long)s);
    free(base);
    free(one);
    free(acc);
    return 0;
}
