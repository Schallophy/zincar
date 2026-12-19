#include <stdlib.h>
int main(void) { int *p = (int *)malloc(4); if (!p) return 0; p[0] = 1; int v = p[0]; free(p); return v; }
