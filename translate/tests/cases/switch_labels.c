static int pick(int n, int *evaluations) {
    switch ((*evaluations)++, n) {
    case 1:
    case 2: ;
    case 3: return 7;
    default:
    case 4:
    case 6: {
        int fallback = n + 10;
        return fallback;
    }
    case 5: return 8;
    }
    return -1;
}

static int count(void) {
    int result = 0;
    for (int i = 0; i < 4; ++i) {
        switch (i) {
        case 0:
        case 1: continue;
        case 2:
        case 3: result += i; break;
        }
        result += 10;
    }
    return result;
}

int main(void) {
    int evaluations = 0;
    if (pick(1, &evaluations) != 7 || pick(2, &evaluations) != 7 ||
        pick(3, &evaluations) != 7 || pick(4, &evaluations) != 14 ||
        pick(5, &evaluations) != 8 || pick(6, &evaluations) != 16 ||
        pick(9, &evaluations) != 19 || evaluations != 7) {
        return 1;
    }
    return count() != 25;
}
