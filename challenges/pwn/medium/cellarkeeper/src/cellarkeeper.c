/*
 * cellarkeeper — the Alto Adige cellar ledger (WPCTF 2026, pwn/medium)
 *
 * Up to 8 cask records, each with an inline label and a heap tasting note.
 * Archived ("retired") vintages stay browsable and amendable: retire frees
 * the note chunk but the record keeps its pointer. That is the whole bug.
 *
 * Build: see Makefile (house flags minus -z now, ADR-0003). No PIE, not
 * stripped, partial RELRO (writable GOT), and a seccomp filter in main()
 * that refuses to let this process ever execute another program.
 */

#include <errno.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <stddef.h>
#include <string.h>
#include <sys/prctl.h>
#include <sys/syscall.h>
#include <unistd.h>

#include <linux/audit.h>
#include <linux/filter.h>
#include <linux/seccomp.h>

#define NUM_CASKS  8
#define NOTE_SIZE  0x68u   /* every note allocation, regardless of length */

struct cask {
    char     label[40];
    uint64_t note_len;
    char    *note;
    uint64_t _pad;         /* keeps the 64-byte stride, 16-aligned records */
};

static struct cask casks[NUM_CASKS] __attribute__((aligned(16)));
static uint8_t     in_use[NUM_CASKS];

/* No new privileges, then: execve/execveat return EPERM. Everything else
 * — including rt_sigreturn — stays allowed. */
static void lock_the_cellar(void)
{
    static const struct sock_filter filter[] = {
        BPF_STMT(BPF_LD | BPF_W | BPF_ABS, offsetof(struct seccomp_data, arch)),
        BPF_JUMP(BPF_JMP | BPF_JEQ | BPF_K, AUDIT_ARCH_X86_64, 1, 0),
        BPF_STMT(BPF_RET | BPF_K, SECCOMP_RET_ALLOW),
        BPF_STMT(BPF_LD | BPF_W | BPF_ABS, offsetof(struct seccomp_data, nr)),
        BPF_JUMP(BPF_JMP | BPF_JEQ | BPF_K, 59 /* execve */, 0, 1),
        BPF_STMT(BPF_RET | BPF_K, SECCOMP_RET_ERRNO | (EPERM & SECCOMP_RET_DATA)),
        BPF_JUMP(BPF_JMP | BPF_JEQ | BPF_K, 322 /* execveat */, 0, 1),
        BPF_STMT(BPF_RET | BPF_K, SECCOMP_RET_ERRNO | (EPERM & SECCOMP_RET_DATA)),
        BPF_STMT(BPF_RET | BPF_K, SECCOMP_RET_ALLOW),
    };
    const struct sock_fprog prog = {
        .len    = (unsigned short)(sizeof filter / sizeof filter[0]),
        .filter = (struct sock_filter *)filter,
    };
    prctl(PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0);
    syscall(SYS_seccomp, SECCOMP_SET_MODE_FILTER, 0, &prog);
}

/* Hardened numeric input: fgets + strtol. Returns 0 on garbage. */
static int read_long(long *out)
{
    char buf[32];
    if (!fgets(buf, sizeof buf, stdin))
        exit(0);
    char *end;
    errno = 0;
    long v = strtol(buf, &end, 10);
    if (end == buf || errno != 0)
        return 0;
    *out = v;
    return 1;
}

/*
 * Tasting notes are counted raw bytes, never strings: read exactly n bytes
 * with a full read(2) loop so NUL bytes and pointer bytes survive verbatim.
 */
static int read_raw(char *buf, size_t n)
{
    size_t got = 0;
    while (got < n) {
        ssize_t r = read(0, buf + got, n - got);
        if (r < 0) {
            if (errno == EINTR)
                continue;
            return 0;
        }
        if (r == 0)
            return 0; /* EOF */
        got += (size_t)r;
    }
    return 1;
}

/* Prompt for a note length; 1 <= n <= NOTE_SIZE. Returns 0 on bad input. */
static int read_note_len(long *out)
{
    printf("note length: ");
    if (!read_long(out) || *out < 1 || (unsigned long)*out > NOTE_SIZE)
        return 0;
    return 1;
}

static void cmd_add(void)
{
    long slot;
    printf("slot (0-%d): ", NUM_CASKS - 1);
    if (!read_long(&slot) || slot < 0 || slot >= NUM_CASKS) {
        puts("no such slot");
        return;
    }
    int i = (int)slot;
    if (in_use[i]) {
        puts("slot already in use");
        return;
    }

    printf("label: ");
    if (!fgets(casks[i].label, sizeof casks[i].label, stdin))
        exit(0);
    casks[i].label[strcspn(casks[i].label, "\n")] = '\0';

    long n;
    if (!read_note_len(&n)) {
        puts("bad note length");
        return;
    }

    char *p = malloc(NOTE_SIZE);
    if (!p) {
        puts("out of cellar space");
        return;
    }
    casks[i].note     = p;
    casks[i].note_len = (uint64_t)n;
    in_use[i]         = 1;

    printf("tasting note: ");
    if (!read_raw(p, (size_t)n))
        exit(0);
    puts("cask stored");
}

static void cmd_view(void)
{
    long slot;
    printf("slot (0-%d): ", NUM_CASKS - 1);
    if (!read_long(&slot) || slot < 0 || slot >= NUM_CASKS) {
        puts("no such slot");
        return;
    }
    int i = (int)slot;
    if (!casks[i].note) {
        puts("no such cask");
        return;
    }
    printf("%s\n", in_use[i] ? "[active]" : "[archived]");
    printf("label: %s\n", casks[i].label);
    fputs("note: ", stdout);
    write(1, casks[i].note, casks[i].note_len);
    fputc('\n', stdout);
}

static void cmd_edit(void)
{
    long slot;
    printf("slot (0-%d): ", NUM_CASKS - 1);
    if (!read_long(&slot) || slot < 0 || slot >= NUM_CASKS) {
        puts("no such slot");
        return;
    }
    int i = (int)slot;
    if (!casks[i].note) {
        puts("no such cask");
        return;
    }

    long n;
    if (!read_note_len(&n)) {
        puts("bad note length");
        return;
    }
    casks[i].note_len = (uint64_t)n;

    printf("tasting note: ");
    if (!read_raw(casks[i].note, (size_t)n))
        exit(0);
    puts("note amended");
}

static void cmd_retire(void)
{
    long slot;
    printf("slot (0-%d): ", NUM_CASKS - 1);
    if (!read_long(&slot) || slot < 0 || slot >= NUM_CASKS) {
        puts("no such slot");
        return;
    }
    int i = (int)slot;
    if (!in_use[i]) {
        puts("slot is empty");
        return;
    }
    free(casks[i].note);
    in_use[i] = 0; /* archived vintages stay in the ledger */
    puts("cask archived");
}

static void cmd_list(void)
{
    for (int i = 0; i < NUM_CASKS; i++) {
        const char *status = in_use[i] ? "active"
                         : casks[i].note ? "archived"
                                         : "empty";
        printf("%d: %-8s %s\n", i, status, casks[i].label);
    }
}

int main(void)
{
    setvbuf(stdin,  NULL, _IONBF, 0);
    setvbuf(stdout, NULL, _IONBF, 0);

    lock_the_cellar();

    puts("CellarKeeper — every cask accounted for, even the ones you forget.");

    for (;;) {
        printf("1. add cask\n2. view cask\n3. edit note\n"
               "4. retire cask\n5. list ledger\n6. exit\nchoice: ");
        long c;
        if (!read_long(&c))
            break;
        switch (c) {
        case 1: cmd_add();    break;
        case 2: cmd_view();   break;
        case 3: cmd_edit();   break;
        case 4: cmd_retire(); break;
        case 5: cmd_list();   break;
        case 6: exit(0);
        default: puts("no such option"); break;
        }
    }
    return 0;
}
