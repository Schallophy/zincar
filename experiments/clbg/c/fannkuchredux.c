/*
 * fannkuchredux C reference for experiments/clbg.
 *
 * The Computer Language Benchmarks Game
 * https://benchmarksgame-team.pages.debian.net/benchmarksgame/performance/fannkuchredux.html
 *
 * Based on the Benchmarks Game C #5 by Jeremy Zerfas. This copy keeps the
 * same permutation-index order, flip loop and checksum, but uses one block so
 * it is a deterministic single-threaded oracle for the Zincar port.
 */

#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>

int main(int argc, char **argv) {
    const int n = argc > 1 ? atoi(argv[1]) : 12;
    if (n <= 0 || n > 20) {
        fputs("fannkuchredux: N must be in 1..20\n", stderr);
        return 2;
    }

    int64_t factorial[21];
    factorial[0] = 1;
    for (int i = 1; i <= n; ++i) {
        factorial[i] = (int64_t)i * factorial[i - 1];
    }

    int count[21];
    int8_t temp[21], current[21];
    int64_t maximum_flip_count = 0;
    int64_t checksum = 0;

    count[0] = 0;
    for (int i = 0; i < n; ++i) {
        current[i] = (int8_t)i;
        count[i] = 0;
    }

    const int64_t block_size = factorial[n];
    for (int64_t permutation_index = 0; permutation_index < block_size;
         ++permutation_index) {
        if (current[0] > 0) {
            for (int i = 1; i < n; ++i) {
                temp[i] = current[i];
            }

            int64_t flip_count = 1;
            for (int first_value = current[0]; temp[first_value] > 0;
                 ++flip_count) {
                const int8_t new_first_value = temp[first_value];
                temp[first_value] = (int8_t)first_value;

                if (first_value > 2) {
                    int low_index = 1;
                    int high_index = first_value - 1;
                    do {
                        const int8_t t = temp[high_index];
                        temp[high_index] = temp[low_index];
                        temp[low_index] = t;
                    } while (low_index++ + 3 <= high_index-- && low_index < 16);
                }
                first_value = new_first_value;
            }

            if (permutation_index % 2 == 0) {
                checksum += flip_count;
            } else {
                checksum -= flip_count;
            }
            if (flip_count > maximum_flip_count) {
                maximum_flip_count = flip_count;
            }
        }

        if (permutation_index + 1 >= block_size) {
            break;
        }

        int8_t first_value = current[1];
        current[1] = current[0];
        current[0] = first_value;
        for (int i = 1; ++count[i] > i;) {
            count[i++] = 0;
            const int8_t new_first_value = current[0] = current[1];
            for (int j = 0; ++j < i;) {
                current[j] = current[j + 1];
            }
            current[i] = first_value;
            first_value = new_first_value;
        }
    }

    printf("%lld\nPfannkuchen(%d) = %lld\n", (long long)checksum, n,
           (long long)maximum_flip_count);
    return 0;
}
