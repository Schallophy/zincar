/*
 * k-nucleotide C reference for experiments/clbg.
 *
 * The Computer Language Benchmarks Game
 * https://benchmarksgame-team.pages.debian.net/benchmarksgame/performance/knucleotide.html
 *
 * Reads FASTA from stdin, extracts the sequence following >THREE, and counts
 * 1/2-mer frequencies plus the five requested longer k-mers in one streaming
 * pass. Output order and three-decimal formatting match the reference task.
 */

#include <stdio.h>
#include <string.h>

static int nt_code(int ch) {
    int c = ch & 7;
    if (c == 1) { return 0; }  // A
    if (c == 3) { return 1; }  // C
    if (c == 7) { return 2; }  // G
    if (c == 4) { return 3; }  // T
    return -1;
}

static char base_char(int code) {
    return "ACGT"[code & 3];
}

static void emit_freq(int klen, int key, long count, long total) {
    char code[3];
    if (klen == 1) {
        code[0] = base_char(key);
        code[1] = 0;
    } else {
        code[0] = base_char(key >> 2);
        code[1] = base_char(key);
        code[2] = 0;
    }
    printf("%s %.3f\n", code, 100.0f * (float)count / (float)total);
}

int main(void) {
    long c1[4] = {0, 0, 0, 0};
    long c2[16] = {0};
    long targets[5] = {0, 0, 0, 0, 0};
    const long target_key[5] = {43, 172, 2767, 11337487, 46438350027L};
    const long target_mask[5] = {63, 255, 4095, 16777215, 68719476735L};
    const int target_len[5] = {3, 4, 6, 12, 18};
    static const char *target_name[5] = {
        "GGT", "GGTA", "GGTATT", "GGTATTTTAATT", "GGTATTTTAATTTATAGT"
    };

    int state = 0;       // 0 seek THREE, 1 in THREE sequence, 2 done
    int line_start = 1;
    int in_header = 0;
    int hdr_pos = 0;
    int hdr_ok = 0;
    long base_count = 0;
    long key36 = 0;
    const long mask36 = 68719476735L;
    const char *three = "THREE";

    char buf[16384];
    size_t n;
    while (state != 2 && (n = fread(buf, 1, sizeof(buf), stdin)) > 0) {
        for (size_t i = 0; i < n && state != 2; i++) {
            int ch = (unsigned char)buf[i];
            if (ch == '\n') {
                if (in_header) {
                    if (hdr_ok && hdr_pos >= 5) { state = 1; }
                    in_header = 0;
                }
                line_start = 1;
                continue;
            }
            if (line_start) {
                line_start = 0;
                if (ch == '>') {
                    if (state == 1) { state = 2; break; }
                    in_header = 1;
                    hdr_ok = 1;
                    hdr_pos = 0;
                    continue;
                }
            }
            if (in_header) {
                if (hdr_pos < 5) {
                    if (ch != (unsigned char)three[hdr_pos]) { hdr_ok = 0; }
                    hdr_pos++;
                }
                continue;
            }
            if (state == 1) {
                int code = nt_code(ch);
                if (code >= 0) {
                    c1[code]++;
                    key36 = ((key36 << 2) | code) & mask36;
                    base_count++;
                    if (base_count >= 2) { c2[key36 & 15]++; }
                    for (int t = 0; t < 5; t++) {
                        if (base_count >= target_len[t] &&
                            (key36 & target_mask[t]) == target_key[t]) {
                            targets[t]++;
                        }
                    }
                }
            }
        }
    }

    int keys[16];
    long vals[16];
    for (int i = 0; i < 4; i++) { keys[i] = i; vals[i] = c1[i]; }
    for (int i = 1; i < 4; i++) {
        int k = keys[i]; long v = vals[i]; int j = i - 1;
        while (j >= 0 && (vals[j] < v || (vals[j] == v && keys[j] > k))) {
            keys[j + 1] = keys[j]; vals[j + 1] = vals[j]; j--;
        }
        keys[j + 1] = k; vals[j + 1] = v;
    }
    for (int i = 0; i < 4; i++) { emit_freq(1, keys[i], vals[i], base_count); }
    printf("\n");

    for (int i = 0; i < 16; i++) { keys[i] = i; vals[i] = c2[i]; }
    for (int i = 1; i < 16; i++) {
        int k = keys[i]; long v = vals[i]; int j = i - 1;
        while (j >= 0 && (vals[j] < v || (vals[j] == v && keys[j] > k))) {
            keys[j + 1] = keys[j]; vals[j + 1] = vals[j]; j--;
        }
        keys[j + 1] = k; vals[j + 1] = v;
    }
    for (int i = 0; i < 16; i++) {
        emit_freq(2, keys[i], vals[i], base_count - 1);
    }
    printf("\n");
    for (int t = 0; t < 5; t++) {
        printf("%ld\t%s\n", targets[t], target_name[t]);
    }
    return 0;
}
