static int next(int *n) {
    *n += 1;
    return *n;
}

int main(void) {
    signed char dense[] = { 2 + 3, -7, 127 };
    unsigned char converted[3] = { 0x101u, 255, 17 };
    _Bool truth[2] = { 0, 9 };
    int partial[4] = { 9, 6 };
    unsigned char designated[6] = { [4] = 0x101u, [1] = 255 };
    _Bool omitted[4] = { [2] = 5 };
    int sparse_large[33] = { [1] = 7, [32] = 11 };
    int count = 6;
    int effect[2] = { next(&count), 9 };
    int sparse_effect[5] = { [2] = next(&count) };
    return !(dense[0] == 5 && dense[1] == -7 && dense[2] == 127 &&
             converted[0] == 1 && converted[1] == 255 && converted[2] == 17 &&
             !truth[0] && truth[1] &&
             partial[0] == 9 && partial[1] == 6 &&
             partial[2] == 0 && partial[3] == 0 &&
             designated[0] == 0 && designated[1] == 255 && designated[2] == 0 &&
             designated[3] == 0 && designated[4] == 1 && designated[5] == 0 &&
             !omitted[0] && !omitted[1] && omitted[2] && !omitted[3] &&
             sparse_large[0] == 0 && sparse_large[1] == 7 && sparse_large[32] == 11 &&
             count == 8 && effect[0] == 7 && effect[1] == 9 &&
             sparse_effect[0] == 0 && sparse_effect[2] == 8 && sparse_effect[4] == 0);
}
