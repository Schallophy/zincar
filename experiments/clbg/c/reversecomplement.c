/*
 * reverse-complement C reference for experiments/clbg.
 *
 * The Computer Language Benchmarks Game
 * https://benchmarksgame-team.pages.debian.net/benchmarksgame/performance/revcomp.html
 *
 * Reads FASTA from stdin and writes each record with its sequence replaced by
 * the reverse complement. Header lines are unchanged; line breaks in the
 * sequence are preserved as in the reference implementation.
 */

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static unsigned char comp[256];

static void init_comp(void) {
    const char *from = "ABCDGHKMNRSTUVWY";
    const char *to   = "TVGHCDMKNYSAABWR";
    for (int i = 0; from[i] != 0; i++) {
        comp[(unsigned char)from[i]] = (unsigned char)to[i];
        comp[(unsigned char)(from[i] + 32)] = (unsigned char)to[i];
    }
}

static int process_record(unsigned char *seq, size_t len) {
    size_t front = 0;
    while (front < len && seq[front] != '\n') { front++; }
    if (front >= len) { return 0; }
    front++;
    size_t back = len - 1;
    while (front < len && seq[front] == '\n') { front++; }
    while (front <= back && back < len && seq[back] == '\n') {
        if (back == 0) { break; }
        back--;
    }
    while (front <= back && back < len) {
        unsigned char tc = comp[seq[front]];
        seq[front] = comp[seq[back]];
        seq[back] = tc;
        front++;
        if (front > back) { break; }
        while (front < len && seq[front] == '\n') { front++; }
        if (front > back) { break; }
        if (back == 0) { break; }
        back--;
        while (front <= back && seq[back] == '\n') {
            if (back == 0) { break; }
            back--;
        }
    }
    return fwrite(seq, 1, len, stdout) == len ? 0 : 3;
}

int main(void) {
    init_comp();
    size_t cap = 16384;
    size_t len = 0;
    unsigned char *seq = (unsigned char *)malloc(cap);
    if (seq == 0) { return 3; }
    unsigned char buf[16384];
    size_t n;
    int status = 0;
    while (status == 0 && (n = fread(buf, 1, sizeof(buf), stdin)) > 0) {
        for (size_t i = 0; i < n; i++) {
            unsigned char ch = buf[i];
            if (ch == '>' && len > 0) {
                if (process_record(seq, len) != 0) { status = 3; break; }
                len = 0;
            }
            if (len + 1 > cap) {
                size_t ncap = cap * 2;
                unsigned char *grown = (unsigned char *)realloc(seq, ncap);
                if (grown == 0) { status = 3; break; }
                seq = grown;
                cap = ncap;
            }
            seq[len++] = ch;
        }
    }
    if (status == 0 && len > 0) {
        if (process_record(seq, len) != 0) { status = 3; }
    }
    free(seq);
    return status;
}
