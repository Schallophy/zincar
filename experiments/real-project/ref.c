// ref.c — the C behavior-reference implementation of zjq.
//
// The behavior contract matches ../zjq.zcr exactly: CLI, error text, error offsets, exit codes,
// empty containers and indentation. The corpus and byte-for-byte comparison are run_compare.zcr's job.
//
// Build: cc -O2 -std=c99 -Wall -Wextra -o ref ref.c

#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>

#define SRC_CAP   262144
#define MAX_DEPTH 256

enum {
    T_NULL = 0, T_FALSE, T_TRUE, T_NUM, T_STR, T_ARR, T_OBJ, T_PAIR
};

enum {
    E_END = 1, E_CHAR, E_LITERAL, E_KEY, E_COLON, E_COMMA_O, E_COMMA_A,
    E_CONTROL, E_ESCAPE, E_UNICODE, E_NUMBER, E_FLOAT, E_TRAILING,
    E_DEPTH, E_OOM
};

typedef struct Node {
    int tag;
    unsigned char *text;
    size_t tlen;
    struct Node *val;
    struct Node *next;
} Node;

typedef struct {
    unsigned char *s;
    size_t n;
    size_t pos;
    int err_kind;
    size_t err_pos;
} Parser;

static const char *err_msg(int k)
{
    switch (k) {
    case E_END:      return "unexpected end of input";
    case E_CHAR:     return "unexpected character";
    case E_LITERAL:  return "invalid literal";
    case E_KEY:      return "expected string key";
    case E_COLON:    return "expected ':'";
    case E_COMMA_O:  return "expected ',' or '}'";
    case E_COMMA_A:  return "expected ',' or ']'";
    case E_CONTROL:  return "control character in string";
    case E_ESCAPE:   return "invalid escape";
    case E_UNICODE:  return "invalid \\u escape";
    case E_NUMBER:   return "invalid number";
    case E_FLOAT:    return "floats are not supported";
    case E_TRAILING: return "trailing data";
    case E_DEPTH:    return "nesting too deep";
    case E_OOM:      return "out of memory";
    default:         return "unknown error";
    }
}

static int is_ws(int c)
{
    return c == 32 || c == 9 || c == 10 || c == 13;
}

static int is_digit(int c)
{
    return c >= 48 && c <= 57;
}

static int hexval(int c)
{
    if (c >= 48 && c <= 57)  return c - 48;
    if (c >= 97 && c <= 102) return c - 87;
    if (c >= 65 && c <= 70)  return c - 55;
    return -1;
}

static Node *fail(Parser *p, int kind, size_t pos)
{
    p->err_kind = kind;
    p->err_pos = pos;
    return NULL;
}

static Node *new_node(Parser *p, int tag)
{
    Node *n = (Node *)calloc(1, sizeof(Node));
    if (!n) {
        return fail(p, E_OOM, p->pos);
    }
    n->tag = tag;
    return n;
}

static void skip_ws(Parser *p)
{
    while (p->pos < p->n && is_ws(p->s[p->pos])) {
        p->pos++;
    }
}

/* Scan to the closing quote and validate escapes, then allocate and decode by the raw length. */
static long long scan_string(Parser *p)
{
    size_t i = p->pos + 1;
    while (i < p->n) {
        int c = p->s[i];
        if (c == 34) {
            return (long long)(i + 1);
        }
        if (c < 32) {
            p->err_kind = E_CONTROL;
            p->err_pos = i;
            return -1;
        }
        if (c == 92) {
            i++;
            if (i >= p->n) {
                p->err_kind = E_END;
                p->err_pos = p->n;
                return -1;
            }
            int e = p->s[i];
            if (e == 34 || e == 92 || e == 47 || e == 98 || e == 102 ||
                e == 110 || e == 114 || e == 116) {
                i++;
            } else if (e == 117) {
                int k;
                for (k = 1; k <= 4; k++) {
                    if (i + (size_t)k >= p->n) {
                        p->err_kind = E_END;
                        p->err_pos = p->n;
                        return -1;
                    }
                    if (hexval(p->s[i + (size_t)k]) < 0) {
                        p->err_kind = E_UNICODE;
                        p->err_pos = i + (size_t)k;
                        return -1;
                    }
                }
                i += 5;
            } else {
                p->err_kind = E_ESCAPE;
                p->err_pos = i;
                return -1;
            }
        } else {
            i++;
        }
    }
    p->err_kind = E_END;
    p->err_pos = p->n;
    return -1;
}

static int hex4(Parser *p, size_t at)
{
    int a = hexval(p->s[at]);
    int b = hexval(p->s[at + 1]);
    int c = hexval(p->s[at + 2]);
    int d = hexval(p->s[at + 3]);
    return a * 4096 + b * 256 + c * 16 + d;
}

static size_t put_utf8(unsigned char *a, size_t at, int cp)
{
    if (cp < 128) {
        a[at] = (unsigned char)cp;
        return at + 1;
    }
    if (cp < 2048) {
        a[at] = (unsigned char)(192 + (cp >> 6));
        a[at + 1] = (unsigned char)(128 + (cp & 63));
        return at + 2;
    }
    if (cp < 65536) {
        a[at] = (unsigned char)(224 + (cp >> 12));
        a[at + 1] = (unsigned char)(128 + ((cp >> 6) & 63));
        a[at + 2] = (unsigned char)(128 + (cp & 63));
        return at + 3;
    }
    a[at] = (unsigned char)(240 + (cp >> 18));
    a[at + 1] = (unsigned char)(128 + ((cp >> 12) & 63));
    a[at + 2] = (unsigned char)(128 + ((cp >> 6) & 63));
    a[at + 3] = (unsigned char)(128 + (cp & 63));
    return at + 4;
}

static Node *parse_value(Parser *p, int depth);

static Node *parse_string(Parser *p)
{
    long long endll = scan_string(p);
    if (endll < 0) {
        return NULL;
    }
    size_t end = (size_t)endll;
    size_t raw_start = p->pos + 1;
    size_t raw_len = end - 1 - raw_start;
    unsigned char *buf = (unsigned char *)malloc(raw_len ? raw_len : 1);
    if (!buf) {
        return fail(p, E_OOM, p->pos);
    }
    size_t r = raw_start;
    size_t w = 0;
    while (r < end - 1) {
        int c = p->s[r];
        if (c != 92) {
            buf[w++] = (unsigned char)c;
            r++;
            continue;
        }
        int e = p->s[r + 1];
        if (e == 34) {
            buf[w++] = 34; r += 2;
        } else if (e == 92) {
            buf[w++] = 92; r += 2;
        } else if (e == 47) {
            buf[w++] = 47; r += 2;
        } else if (e == 98) {
            buf[w++] = 8; r += 2;
        } else if (e == 102) {
            buf[w++] = 12; r += 2;
        } else if (e == 110) {
            buf[w++] = 10; r += 2;
        } else if (e == 114) {
            buf[w++] = 13; r += 2;
        } else if (e == 116) {
            buf[w++] = 9; r += 2;
        } else {
            size_t esc_at = r;
            int hi = hex4(p, r + 2);
            r += 6;
            int cp = hi;
            if (hi >= 55296 && hi <= 56319) {
                if (r + 5 >= end || p->s[r] != 92 || p->s[r + 1] != 117) {
                    free(buf);
                    return fail(p, E_UNICODE, esc_at);
                }
                int lo = hex4(p, r + 2);
                if (lo < 56320 || lo > 57343) {
                    free(buf);
                    return fail(p, E_UNICODE, esc_at);
                }
                cp = 65536 + (hi - 55296) * 1024 + (lo - 56320);
                r += 6;
            } else if (hi >= 56320 && hi <= 57343) {
                free(buf);
                return fail(p, E_UNICODE, esc_at);
            }
            w = put_utf8(buf, w, cp);
        }
    }
    Node *n = new_node(p, T_STR);
    if (!n) {
        free(buf);
        return NULL;
    }
    n->text = buf;
    n->tlen = w;
    p->pos = end;
    return n;
}

static Node *parse_number(Parser *p)
{
    size_t start = p->pos;
    if (p->pos < p->n && p->s[p->pos] == 45) {
        p->pos++;
    }
    if (p->pos >= p->n) {
        return fail(p, E_NUMBER, p->n);
    }
    int c = p->s[p->pos];
    if (c == 48) {
        p->pos++;
        if (p->pos < p->n && is_digit(p->s[p->pos])) {
            return fail(p, E_NUMBER, p->pos);
        }
    } else if (c >= 49 && c <= 57) {
        p->pos++;
        while (p->pos < p->n && is_digit(p->s[p->pos])) {
            p->pos++;
        }
    } else {
        return fail(p, E_NUMBER, p->pos);
    }
    if (p->pos < p->n) {
        int d = p->s[p->pos];
        if (d == 46 || d == 101 || d == 69) {
            return fail(p, E_FLOAT, p->pos);
        }
    }
    Node *n = new_node(p, T_NUM);
    if (!n) {
        return NULL;
    }
    n->text = p->s + start;
    n->tlen = p->pos - start;
    return n;
}

static Node *parse_literal(Parser *p, const char *word, size_t wl, int tag)
{
    size_t i;
    for (i = 0; i < wl; i++) {
        if (p->pos + i >= p->n) {
            return fail(p, E_END, p->n);
        }
        if (p->s[p->pos + i] != (unsigned char)word[i]) {
            return fail(p, E_LITERAL, p->pos + i);
        }
    }
    p->pos += wl;
    return new_node(p, tag);
}

static Node *parse_array(Parser *p, int depth)
{
    p->pos++;
    Node *node = new_node(p, T_ARR);
    if (!node) {
        return NULL;
    }
    skip_ws(p);
    if (p->pos >= p->n) {
        return fail(p, E_END, p->n);
    }
    if (p->s[p->pos] == 93) {
        p->pos++;
        return node;
    }
    Node *last = NULL;
    for (;;) {
        Node *child = parse_value(p, depth + 1);
        if (!child) {
            return NULL;
        }
        if (!last) {
            node->val = child;
        } else {
            last->next = child;
        }
        last = child;
        skip_ws(p);
        if (p->pos >= p->n) {
            return fail(p, E_END, p->n);
        }
        int c = p->s[p->pos];
        if (c == 44) {
            p->pos++;
            continue;
        }
        if (c == 93) {
            p->pos++;
            return node;
        }
        return fail(p, E_COMMA_A, p->pos);
    }
}

static Node *parse_object(Parser *p, int depth)
{
    p->pos++;
    Node *node = new_node(p, T_OBJ);
    if (!node) {
        return NULL;
    }
    skip_ws(p);
    if (p->pos >= p->n) {
        return fail(p, E_END, p->n);
    }
    if (p->s[p->pos] == 125) {
        p->pos++;
        return node;
    }
    Node *last = NULL;
    for (;;) {
        skip_ws(p);
        if (p->pos >= p->n) {
            return fail(p, E_END, p->n);
        }
        if (p->s[p->pos] != 34) {
            return fail(p, E_KEY, p->pos);
        }
        Node *key = parse_string(p);
        if (!key) {
            return NULL;
        }
        skip_ws(p);
        if (p->pos >= p->n) {
            return fail(p, E_END, p->n);
        }
        if (p->s[p->pos] != 58) {
            return fail(p, E_COLON, p->pos);
        }
        p->pos++;
        Node *val = parse_value(p, depth + 1);
        if (!val) {
            return NULL;
        }
        Node *pair = new_node(p, T_PAIR);
        if (!pair) {
            return NULL;
        }
        pair->text = key->text;
        pair->tlen = key->tlen;
        pair->val = val;
        if (!last) {
            node->val = pair;
        } else {
            last->next = pair;
        }
        last = pair;
        skip_ws(p);
        if (p->pos >= p->n) {
            return fail(p, E_END, p->n);
        }
        int c = p->s[p->pos];
        if (c == 44) {
            p->pos++;
            continue;
        }
        if (c == 125) {
            p->pos++;
            return node;
        }
        return fail(p, E_COMMA_O, p->pos);
    }
}

static Node *parse_value(Parser *p, int depth)
{
    skip_ws(p);
    if (depth > MAX_DEPTH) {
        return fail(p, E_DEPTH, p->pos);
    }
    if (p->pos >= p->n) {
        return fail(p, E_END, p->n);
    }
    int c = p->s[p->pos];
    if (c == 123) return parse_object(p, depth);
    if (c == 91)  return parse_array(p, depth);
    if (c == 34)  return parse_string(p);
    if (c == 116) return parse_literal(p, "true", 4, T_TRUE);
    if (c == 102) return parse_literal(p, "false", 5, T_FALSE);
    if (c == 110) return parse_literal(p, "null", 4, T_NULL);
    if (c == 45 || is_digit(c)) return parse_number(p);
    return fail(p, E_CHAR, p->pos);
}

/* ---------------------------------------------------------------- output */

typedef struct {
    int pretty;
} Writer;

static void w_ch(Writer *w, int c)
{
    (void)w;
    putchar(c);
}

static void w_indent(Writer *w, int depth)
{
    int i;
    for (i = 0; i < depth * 2; i++) {
        w_ch(w, 32);
    }
}

static void w_bytes(Writer *w, const unsigned char *s, size_t n)
{
    size_t i;
    for (i = 0; i < n; i++) {
        w_ch(w, s[i]);
    }
}

static void w_cstr(Writer *w, const char *s)
{
    while (*s) {
        w_ch(w, (unsigned char)*s++);
    }
}

static int hex_digit(int v)
{
    return v < 10 ? 48 + v : 87 + v;
}

static void w_string(Writer *w, const unsigned char *s, size_t n)
{
    size_t i;
    w_ch(w, 34);
    for (i = 0; i < n; i++) {
        int c = s[i];
        if (c == 34) {
            w_ch(w, 92); w_ch(w, 34);
        } else if (c == 92) {
            w_ch(w, 92); w_ch(w, 92);
        } else if (c == 8) {
            w_ch(w, 92); w_ch(w, 98);
        } else if (c == 9) {
            w_ch(w, 92); w_ch(w, 116);
        } else if (c == 10) {
            w_ch(w, 92); w_ch(w, 110);
        } else if (c == 12) {
            w_ch(w, 92); w_ch(w, 102);
        } else if (c == 13) {
            w_ch(w, 92); w_ch(w, 114);
        } else if (c < 32) {
            w_ch(w, 92); w_ch(w, 117); w_ch(w, 48); w_ch(w, 48);
            w_ch(w, hex_digit(c >> 4));
            w_ch(w, hex_digit(c & 15));
        } else {
            w_ch(w, c);
        }
    }
    w_ch(w, 34);
}

static void w_node(Writer *w, Node *n, int depth)
{
    int tag = n->tag;
    if (tag == T_NULL)  { w_cstr(w, "null");  return; }
    if (tag == T_FALSE) { w_cstr(w, "false"); return; }
    if (tag == T_TRUE)  { w_cstr(w, "true");  return; }
    if (tag == T_NUM)   { w_bytes(w, n->text, n->tlen); return; }
    if (tag == T_STR)   { w_string(w, n->text, n->tlen); return; }

    if (tag == T_ARR) {
        Node *child = n->val;
        if (!child) {
            w_cstr(w, "[]");
            return;
        }
        w_ch(w, 91);
        int first = 1;
        while (child) {
            if (!first) {
                if (w->pretty) { w_ch(w, 44); w_ch(w, 10); w_indent(w, depth + 1); }
                else { w_ch(w, 44); }
            } else {
                if (w->pretty) { w_ch(w, 10); w_indent(w, depth + 1); }
                first = 0;
            }
            w_node(w, child, depth + 1);
            child = child->next;
        }
        if (w->pretty) { w_ch(w, 10); w_indent(w, depth); }
        w_ch(w, 93);
        return;
    }

    Node *pair = n->val;
    if (!pair) {
        w_cstr(w, "{}");
        return;
    }
    w_ch(w, 123);
    int f = 1;
    while (pair) {
        if (!f) {
            if (w->pretty) { w_ch(w, 44); w_ch(w, 10); w_indent(w, depth + 1); }
            else { w_ch(w, 44); }
        } else {
            if (w->pretty) { w_ch(w, 10); w_indent(w, depth + 1); }
            f = 0;
        }
        w_string(w, pair->text, pair->tlen);
        if (w->pretty) { w_ch(w, 58); w_ch(w, 32); }
        else { w_ch(w, 58); }
        w_node(w, pair->val, depth + 1);
        pair = pair->next;
    }
    if (w->pretty) { w_ch(w, 10); w_indent(w, depth); }
    w_ch(w, 125);
}

/* ---------------------------------------------------------------- path */

static Node *obj_get(Node *n, const unsigned char *key, size_t klen)
{
    if (n->tag != T_OBJ) {
        return NULL;
    }
    Node *m = n->val;
    while (m) {
        if (m->tlen == klen && memcmp(m->text, key, klen) == 0) {
            return m->val;
        }
        m = m->next;
    }
    return NULL;
}

static Node *arr_get(Node *n, long long idx)
{
    if (n->tag != T_ARR) {
        return NULL;
    }
    long long i = 0;
    Node *c = n->val;
    while (c) {
        if (i == idx) {
            return c;
        }
        i++;
        c = c->next;
    }
    return NULL;
}

/* Return 1 on success, 0 if the path is missing, -1 on a path syntax error. */
static int walk_path(Node *root, const char *path, Node **out)
{
    size_t pos = 0;
    if (path[0] == '.') {
        pos = 1;
    }
    if (path[pos] == 0) {
        *out = root;
        return 1;
    }
    Node *cur = root;
    for (;;) {
        int c = (unsigned char)path[pos];
        if (c == 91) {
            pos++;
            if (!is_digit((unsigned char)path[pos])) {
                return -1;
            }
            long long idx = 0;
            while (is_digit((unsigned char)path[pos])) {
                int d = path[pos] - 48;
                if (idx > 922337203685477580LL ||
                    (idx == 922337203685477580LL && d > 7)) {
                    return -1;
                }
                idx = idx * 10 + d;
                pos++;
            }
            if (path[pos] != 93) {
                return -1;
            }
            pos++;
            cur = arr_get(cur, idx);
            if (!cur) {
                return 0;
            }
        } else {
            size_t start = pos;
            for (;;) {
                int k = (unsigned char)path[pos];
                if (k == 0 || k == 46 || k == 91) {
                    break;
                }
                pos++;
            }
            if (pos == start) {
                return -1;
            }
            cur = obj_get(cur, (const unsigned char *)path + start, pos - start);
            if (!cur) {
                return 0;
            }
        }
        int t = (unsigned char)path[pos];
        if (t == 0) {
            *out = cur;
            return 1;
        }
        if (t == 46) {
            pos++;
            if (path[pos] == 0) {
                return -1;
            }
            continue;
        }
        if (t == 91) {
            continue;
        }
        return -1;
    }
}

/* ---------------------------------------------------------------- input */

/* Return the byte count; -1 on read failure; cap+1 means it did not fit. */
static long long read_all(FILE *f, unsigned char *buf, size_t cap)
{
    size_t total = 0;
    while (total < cap) {
        size_t k = fread(buf + total, 1, cap - total, f);
        if (k == 0) {
            if (ferror(f)) {
                return -1;
            }
            return (long long)total;
        }
        total += k;
    }
    int c = fgetc(f);
    if (c != EOF) {
        return (long long)cap + 1;
    }
    if (ferror(f)) {
        return -1;
    }
    return (long long)total;
}

static void usage(void)
{
    fprintf(stderr, "usage: zjq [-c] [-p] [-q PATH] [FILE]\n");
}

int main(int argc, char **argv)
{
    int compact = 0;
    const char *path = NULL;
    const char *file = NULL;
    int dashdash = 0;

    int ai;
    for (ai = 1; ai < argc; ai++) {
        const char *a = argv[ai];
        if (!dashdash && a[0] == '-' && a[1] != 0) {
            if (strcmp(a, "-c") == 0) {
                compact = 1;
            } else if (strcmp(a, "-p") == 0) {
                compact = 0;
            } else if (strcmp(a, "-q") == 0) {
                ai++;
                if (ai >= argc) {
                    usage();
                    return 2;
                }
                path = argv[ai];
            } else if (strcmp(a, "--") == 0) {
                dashdash = 1;
            } else if (strcmp(a, "-h") == 0 || strcmp(a, "--help") == 0) {
                printf("usage: zjq [-c] [-p] [-q PATH] [FILE]\n");
                return 0;
            } else {
                usage();
                return 2;
            }
        } else {
            if (file) {
                usage();
                return 2;
            }
            file = a;
        }
    }

    unsigned char *src = (unsigned char *)malloc(SRC_CAP + 1);
    if (!src) {
        fprintf(stderr, "zjq: out of memory\n");
        return 2;
    }
    long long n;
    int from_stdin = 0;
    if (!file || strcmp(file, "-") == 0) {
        from_stdin = 1;
    }
    if (from_stdin) {
        n = read_all(stdin, src, SRC_CAP);
    } else {
        FILE *f = fopen(file, "rb");
        if (!f) {
            n = -1;
        } else {
            n = read_all(f, src, SRC_CAP);
            fclose(f);
        }
    }
    if (n < 0) {
        fprintf(stderr, "zjq: cannot read %s\n", from_stdin ? "stdin" : file);
        return 2;
    }
    if (n > SRC_CAP) {
        fprintf(stderr, "zjq: input too large (max 262144 bytes)\n");
        return 2;
    }

    Parser *p = (Parser *)calloc(1, sizeof(Parser));
    if (!p) {
        fprintf(stderr, "zjq: out of memory\n");
        return 2;
    }
    p->s = src;
    p->n = (size_t)n;
    p->pos = 0;
    p->err_pos = 0;
    p->err_kind = 0;

    Node *root = parse_value(p, 0);
    if (!root) {
        fprintf(stderr, "zjq: parse error at offset %lld: %s\n",
                (long long)p->err_pos, err_msg(p->err_kind));
        return 1;
    }
    skip_ws(p);
    if (p->pos != (size_t)n) {
        fprintf(stderr, "zjq: parse error at offset %lld: trailing data\n",
                (long long)p->pos);
        return 1;
    }

    Node *selected = root;
    if (path) {
        Node *out = NULL;
        int ok = walk_path(root, path, &out);
        if (ok < 0) {
            fprintf(stderr, "zjq: invalid path: %s\n", path);
            return 2;
        }
        if (ok == 0) {
            fprintf(stderr, "zjq: path not found: %s\n", path);
            return 3;
        }
        selected = out;
    }

    Writer w;
    w.pretty = 1 - compact;
    w_node(&w, selected, 0);
    w_ch(&w, 10);
    fflush(stdout);
    return 0;
}
