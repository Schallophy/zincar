/*
 * binary-trees C reference for experiments/clbg.
 *
 * The Computer Language Benchmarks Game
 * https://benchmarksgame-team.pages.debian.net/benchmarksgame/performance/binarytrees.html
 *
 * Based on Kevin Carson's C entry: build, check, and delete binary trees.
 */

#include <stdio.h>
#include <stdlib.h>

typedef struct tn {
    struct tn *left;
    struct tn *right;
} treeNode;

static treeNode *NewTreeNode(treeNode *left, treeNode *right) {
    treeNode *new_node = (treeNode *)malloc(sizeof(treeNode));
    if (new_node == 0) { exit(3); }
    new_node->left = left;
    new_node->right = right;
    return new_node;
}

static long ItemCheck(treeNode *tree) {
    if (tree->left == 0) { return 1; }
    return 1 + ItemCheck(tree->left) + ItemCheck(tree->right);
}

static treeNode *BottomUpTree(unsigned depth) {
    if (depth > 0) {
        return NewTreeNode(BottomUpTree(depth - 1), BottomUpTree(depth - 1));
    }
    return NewTreeNode(0, 0);
}

static void DeleteTree(treeNode *tree) {
    if (tree->left != 0) {
        DeleteTree(tree->left);
        DeleteTree(tree->right);
    }
    free(tree);
}

int main(int argc, char **argv) {
    long parsed = argc > 1 ? strtol(argv[1], 0, 10) : 21L;
    if (parsed < 1 || parsed > 21) {
        fputs("binarytrees: N must be in 1..21\n", stderr);
        return 2;
    }
    unsigned N = (unsigned)parsed;
    unsigned minDepth = 4;
    unsigned maxDepth = (minDepth + 2) > N ? minDepth + 2 : N;
    unsigned stretchDepth = maxDepth + 1;

    treeNode *stretchTree = BottomUpTree(stretchDepth);
    printf("stretch tree of depth %u\t check: %ld\n", stretchDepth, ItemCheck(stretchTree));
    DeleteTree(stretchTree);

    treeNode *longLivedTree = BottomUpTree(maxDepth);
    for (unsigned depth = minDepth; depth <= maxDepth; depth += 2) {
        long iterations = 1L << (maxDepth - depth + minDepth);
        long check = 0;
        for (long i = 1; i <= iterations; i++) {
            treeNode *tempTree = BottomUpTree(depth);
            check += ItemCheck(tempTree);
            DeleteTree(tempTree);
        }
        printf("%ld\t trees of depth %u\t check: %ld\n", iterations, depth, check);
    }
    printf("long lived tree of depth %u\t check: %ld\n", maxDepth, ItemCheck(longLivedTree));
    DeleteTree(longLivedTree);
    return 0;
}
