static int pick(int n) {
    int value = 0;
    switch (n) {
    case 1:
    case 2: value += 10;
    case 3: value += 20; break;
    }
    return value;
}

int main(void) { return pick(2) != 30; }
