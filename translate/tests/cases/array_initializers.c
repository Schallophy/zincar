static int next(int *n) {
    *n += 1;
    return *n;
}

int main(void) {
    signed char dense[] = { 2 + 3, -7, 127 };
    unsigned char converted[3] = { 0x101u, 255, 17 };
    _Bool truth[2] = { 0, 9 };
    int partial[4] = { 9, 6 };
    int count = 6;
    int effect[2] = { next(&count), 9 };
    return !(dense[0] == 5 && dense[1] == -7 && dense[2] == 127 &&
             converted[0] == 1 && converted[1] == 255 && converted[2] == 17 &&
             !truth[0] && truth[1] &&
             partial[0] == 9 && partial[1] == 6 &&
             partial[2] == 0 && partial[3] == 0 &&
             count == 7 && effect[0] == 7 && effect[1] == 9);
}
