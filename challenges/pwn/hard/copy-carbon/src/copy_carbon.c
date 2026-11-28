/*
 * Copy Carbon - incremental backup service for production-line configs.
 *
 * The service keeps a small "working set" of data blocks (the current dataset)
 * and lets an operator take snapshots of it and roll back to a previous one.
 * To save memory, snapshots share the blocks that have not changed: taking a
 * snapshot only bumps a per-block reference count, and a physical copy is made
 * lazily (copy-on-write) the first time a shared block is edited.
 *
 * A block is freed only when its reference count reaches zero, i.e. when no
 * dataset and no snapshot references it any more.
 *
 * I/O avoids stdio entirely (raw read()/write()) so the heap stays clean.
 * Mitigations (PIE, NX, canary, full RELRO) are set by the build; ASLR by the
 * kernel; a seccomp filter blocks program execution.
 */

#include <seccomp.h>
#include <stddef.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

#define NSLOT       6
#define NVER        16
#define MAX_CONTENT 0x600

typedef struct block {
    long   refcount;    /* +0x00 owners: current dataset + snapshots        */
    long   len;         /* +0x08 bytes currently stored                     */
    char  *content;     /* +0x10 heap buffer holding the block's data       */
    long   cap;         /* +0x18 capacity of the content buffer             */
    char   name[0x28];  /* +0x20 short label                                */
} block_t;              /* sizeof == 0x48                                   */

typedef struct version {
    block_t *snap[NSLOT];
} version_t;

static block_t  *cur[NSLOT];
static version_t *versions[NVER];
static int        nver;

/* -------------------------------------------------------------- raw I/O -- */

static void out(const char *s)
{
    write(1, s, strlen(s));
}

static void outn(const char *s, size_t n)
{
    write(1, s, n);
}

/* read exactly n bytes (best effort) into buf */
static ssize_t read_n(void *buf, size_t n)
{
    size_t got = 0;
    while (got < n) {
        ssize_t r = read(0, (char *)buf + got, n - got);
        if (r <= 0)
            break;
        got += (size_t)r;
    }
    return (ssize_t)got;
}

/* read a line (up to n-1 bytes) terminated by '\n'; NUL-terminate */
static ssize_t read_line(char *buf, size_t n)
{
    size_t i = 0;
    while (i < n - 1) {
        char c;
        ssize_t r = read(0, &c, 1);
        if (r <= 0)
            break;
        if (c == '\n')
            break;
        buf[i++] = c;
    }
    buf[i] = '\0';
    return (ssize_t)i;
}

/* parse up to three space-separated longs from a line; returns count parsed */
static int parse3(const char *line, long *a, long *b, long *c)
{
    long *out_ptr[3] = { a, b, c };
    char *end;
    int n = 0;
    while (n < 3) {
        long v = strtol(line, &end, 10);
        if (end == line)
            break;
        *out_ptr[n] = v;
        n++;
        line = end;
    }
    return n;
}

/* --------------------------------------------------------- block helpers -- */

static block_t *block_new(void)
{
    block_t *b = malloc(sizeof(*b));
    if (!b)
        return NULL;
    memset(b, 0, sizeof(*b));
    b->refcount = 1;
    return b;
}

static void block_free(block_t *b)
{
    if (b->content)
        free(b->content);
    free(b);
}

static void block_unref(block_t *b)
{
    if (!b)
        return;
    if (--b->refcount == 0)
        block_free(b);
}

/* copy-on-write: return a private copy of b (refcount 1) */
static block_t *block_clone(block_t *b)
{
    block_t *c = block_new();
    if (!c)
        return NULL;
    c->len = b->len;
    c->cap = b->cap;
    memcpy(c->name, b->name, sizeof(c->name));
    if (b->content && b->cap > 0) {
        c->content = malloc(b->cap);
        if (c->content)
            memcpy(c->content, b->content, b->cap);
    }
    return c;
}

/* --------------------------------------------------------------- commands */

static int in_range(long i)
{
    return i >= 0 && i < NSLOT;
}

static void cmd_new(long i)
{
    if (!in_range(i)) {
        out("bad slot\n");
        return;
    }
    if (cur[i])
        block_unref(cur[i]);
    cur[i] = block_new();
    out("ok\n");
}

static void cmd_set(long i, long size)
{
    if (!in_range(i) || !cur[i]) {
        out("bad slot\n");
        return;
    }
    if (size < 1 || size > MAX_CONTENT) {
        out("bad size\n");
        return;
    }

    block_t *b = cur[i];

    /* copy-on-write: never edit a block that a snapshot still shares */
    if (b->refcount > 1) {
        block_t *c = block_clone(b);
        if (!c) {
            out("oom\n");
            return;
        }
        block_unref(b);   /* drop this dataset's reference to the shared one */
        cur[i] = c;
        b = c;
    }

    if (!b->content) {
        b->content = malloc(size);
        if (!b->content) {
            out("oom\n");
            return;
        }
        b->cap = size;
    }

    long want = size;
    if (want > b->cap)
        want = b->cap;
    out("data:\n");
    ssize_t got = read_n(b->content, (size_t)want);
    b->len = got;
    out("ok\n");
}

static void cmd_show(long i)
{
    if (!in_range(i) || !cur[i]) {
        out("bad slot\n");
        return;
    }
    block_t *b = cur[i];
    if (b->content && b->cap > 0)
        outn(b->content, (size_t)b->cap);
    out("\n");
}

static void cmd_snapshot(void)
{
    if (nver >= NVER) {
        out("too many snapshots\n");
        return;
    }
    version_t *v = malloc(sizeof(*v));
    if (!v) {
        out("oom\n");
        return;
    }
    memset(v, 0, sizeof(*v));
    for (int k = 0; k < NSLOT; k++) {
        v->snap[k] = cur[k];
        if (cur[k])
            cur[k]->refcount++;   /* the snapshot now co-owns the block */
    }
    versions[nver++] = v;
    out("snapshot saved\n");
}

static void cmd_rollback(void)
{
    if (nver <= 0) {
        out("no snapshot\n");
        return;
    }
    version_t *v = versions[--nver];

    /* restore each snapshot block into the current dataset and release the
     * block the dataset used to hold */
    for (int k = 0; k < NSLOT; k++) {
        block_t *old = cur[k];
        cur[k] = v->snap[k];
        block_unref(old);
    }

    /* drop the popped snapshot's references */
    for (int k = 0; k < NSLOT; k++)
        block_unref(v->snap[k]);

    free(v);
    out("rolled back\n");
}

static void cmd_release(long i)
{
    if (!in_range(i)) {
        out("bad slot\n");
        return;
    }
    if (cur[i]) {
        block_unref(cur[i]);
        cur[i] = NULL;
    }
    out("ok\n");
}

/* ------------------------------------------------------------- sandbox --- */

static void install_seccomp(void)
{
    /* Default-allow, but block program execution so the flag can only be
     * read with an open/read/write syscall chain (no shell). */
    scmp_filter_ctx ctx = seccomp_init(SCMP_ACT_ALLOW);
    if (!ctx)
        return;
    seccomp_rule_add(ctx, SCMP_ACT_KILL, SCMP_SYS(execve), 0);
    seccomp_rule_add(ctx, SCMP_ACT_KILL, SCMP_SYS(execveat), 0);
    seccomp_rule_add(ctx, SCMP_ACT_KILL, SCMP_SYS(fork), 0);
    seccomp_rule_add(ctx, SCMP_ACT_KILL, SCMP_SYS(vfork), 0);
    seccomp_rule_add(ctx, SCMP_ACT_KILL, SCMP_SYS(clone), 0);
    seccomp_load(ctx);
    seccomp_release(ctx);
}

/* ---------------------------------------------------------------- main --- */

static void menu(void)
{
    out("\n=== Copy Carbon backup console ===\n"
        "1 <slot>          new empty block\n"
        "2 <slot> <size>   set/edit block content\n"
        "3 <slot>          show block content\n"
        "4                 snapshot current dataset\n"
        "5                 rollback to last snapshot\n"
        "6 <slot>          release block\n"
        "0                 exit\n"
        "> ");
}

int main(void)
{
    char line[64];
    long cmd = 0, arg1 = 0, arg2 = 0;

    install_seccomp();

    for (;;) {
        menu();
        if (read_line(line, sizeof(line)) <= 0)
            break;
        if (parse3(line, &cmd, &arg1, &arg2) < 1)
            continue;

        switch (cmd) {
        case 1: cmd_new(arg1);         break;
        case 2: cmd_set(arg1, arg2);   break;
        case 3: cmd_show(arg1);        break;
        case 4: cmd_snapshot();        break;
        case 5: cmd_rollback();        break;
        case 6: cmd_release(arg1);     break;
        case 0: out("bye\n");          return 0;
        default: out("?\n");           break;
        }
    }
    return 0;
}
