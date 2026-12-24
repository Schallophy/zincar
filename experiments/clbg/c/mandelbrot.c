/*
 * mandelbrot C reference for experiments/clbg.
 *
 * The Computer Language Benchmarks Game
 * https://benchmarksgame-team.pages.debian.net/benchmarksgame/performance/mandelbrot.html
 *
 * Contributed to the Benchmarks Game by Greg Buchholz. Writes the binary PBM
 * specified by the benchmark: P4 header, one bit per pixel, rows padded with
 * zero bits to a whole byte.
 */

#include <stdio.h>
#include <stdlib.h>

int main(int argc, char **argv) {
    int w = argc > 1 ? atoi(argv[1]) : 16000;
    int h = w;
    if (w <= 0) {
        fputs("mandelbrot: N must be positive\n", stderr);
        return 2;
    }

    int bit_num = 0;
    unsigned char byte_acc = 0;
    const int iter = 50;
    const double limit = 2.0;

    printf("P4\n%d %d\n", w, h);

    for (int y = 0; y < h; ++y) {
        for (int x = 0; x < w; ++x) {
            double zr = 0.0, zi = 0.0, tr = 0.0, ti = 0.0;
            const double cr = (2.0 * x / w - 1.5);
            const double ci = (2.0 * y / h - 1.0);

            for (int i = 0; i < iter && (tr + ti <= limit * limit); ++i) {
                zi = 2.0 * zr * zi + ci;
                zr = tr - ti + cr;
                tr = zr * zr;
                ti = zi * zi;
            }

            byte_acc <<= 1;
            if (tr + ti <= limit * limit) {
                byte_acc |= 0x01;
            }

            ++bit_num;
            if (bit_num == 8) {
                putchar(byte_acc);
                byte_acc = 0;
                bit_num = 0;
            } else if (x == w - 1) {
                byte_acc <<= (8 - w % 8);
                putchar(byte_acc);
                byte_acc = 0;
                bit_num = 0;
            }
        }
    }
    return 0;
}
