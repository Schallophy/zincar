/*
 * spectral-norm C reference for experiments/clbg.
 *
 * The Computer Language Benchmarks Game
 * https://benchmarksgame-team.pages.debian.net/benchmarksgame/performance/spectralnorm.html
 *
 * Contributed to the Benchmarks Game by Sebastien Loisel. The power method
 * updates (A^T A) ten times and then one final A^T A before the ratio.
 */

#include <math.h>
#include <stdio.h>
#include <stdlib.h>

static double eval_A(int i, int j) {
    return 1.0 / ((i + j) * (i + j + 1) / 2 + i + 1);
}

static void eval_A_times_u(int n, const double u[], double au[]) {
    for (int i = 0; i < n; ++i) {
        double sum = 0.0;
        for (int j = 0; j < n; ++j) {
            sum += eval_A(i, j) * u[j];
        }
        au[i] = sum;
    }
}

static void eval_At_times_u(int n, const double u[], double au[]) {
    for (int i = 0; i < n; ++i) {
        double sum = 0.0;
        for (int j = 0; j < n; ++j) {
            sum += eval_A(j, i) * u[j];
        }
        au[i] = sum;
    }
}

static void eval_AtA_times_u(int n, const double u[], double atau[],
                             double scratch[]) {
    eval_A_times_u(n, u, scratch);
    eval_At_times_u(n, scratch, atau);
}

int main(int argc, char **argv) {
    int n = argc > 1 ? atoi(argv[1]) : 5500;
    if (n <= 0) {
        fputs("spectralnorm: N must be positive\n", stderr);
        return 2;
    }

    double *u = malloc((size_t)n * sizeof(double));
    double *v = malloc((size_t)n * sizeof(double));
    double *scratch = malloc((size_t)n * sizeof(double));
    if (u == 0 || v == 0 || scratch == 0) {
        fputs("spectralnorm: out of memory\n", stderr);
        return 3;
    }

    for (int i = 0; i < n; ++i) {
        u[i] = 1.0;
    }
    for (int i = 0; i < 10; ++i) {
        eval_AtA_times_u(n, u, v, scratch);
        eval_AtA_times_u(n, v, u, scratch);
    }

    double vBv = 0.0;
    double vv = 0.0;
    for (int i = 0; i < n; ++i) {
        vBv += u[i] * v[i];
        vv += v[i] * v[i];
    }
    printf("%0.9f\n", sqrt(vBv / vv));

    free(scratch);
    free(v);
    free(u);
    return 0;
}
