int main(void) {
    switch (2) {
    case 1 ... 3: return 0;
    default: return 1;
    }
}
