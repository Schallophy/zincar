/* Source identifiers beginning with ztr_ keep their spelling. */
long long ztr_base = 40;

long long ztr_add(long long ztr_left, long long ztr_right) {
    long long ztr_local = ztr_left + ztr_right;
    return ztr_local;
}

int main(void) {
    long long ztr_sum = ztr_add(ztr_base, 2);
    return ztr_sum == 42 ? 0 : 1;
}
