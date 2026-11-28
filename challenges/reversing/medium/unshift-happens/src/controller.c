/*
 * OSCO Line Controller - maintenance cycle validator
 *
 * At the end of every production shift the operator enters a maintenance
 * code. The controller loads that code into its internal register file and
 * mutates it step by step while it replays the events of the shift cycle
 * (a "recording"). At the end it checks whether the resulting machine state
 * matches the state that was persisted when the cycle last completed cleanly.
 *
 * The recording (cycle.rec) is shipped with the controller. The operator code
 * is NOT stored anywhere: only the final machine state survives.
 *
 * NOTE (organizers): the success branch deliberately does not contain or print
 * the flag. Recovering the code == recovering the flag. Inverting the cycle is
 * the intended route, but it is not claimed to be the only conceivable one
 * (e.g. the transforms could also be modelled as a constraint system).
 *
 * Exit status: 0 ONLY when the candidate validates the cycle; 1 otherwise
 * (mismatch, wrong length, or no input). This makes the CLI safe to gate on
 * the exit code. Over TCP the exit status is not delivered to the client, so
 * remote checks must inspect the printed message instead.
 */

#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define REC_MAGIC   "UNSH"
#define REC_VERSION 1

/*
 * code_len is an 8-bit field, so the operator code is at most 255 bytes.
 * MAX_STATE is 256 only to give the register buffer a power-of-two capacity;
 * the usable length is MIN_CODE_LEN .. 255. Two-register events (including the
 * composite OP_MIX) need two distinct indices, so a single-byte code is not a
 * valid cycle: the minimum supported length is 2.
 */
#define MAX_STATE     256
#define MIN_CODE_LEN  2

/* recording event opcodes */
enum {
    OP_XOR    = 0x01, /* state[a] ^= b                          */
    OP_ADD    = 0x02, /* state[a]  = (state[a] + b) & 0xff      */
    OP_ROL    = 0x03, /* state[a]  = rol8(state[a], b)   b=1..7 */
    OP_SWAP   = 0x04, /* swap(state[a], state[b])               */
    OP_XORREG = 0x05, /* state[a] ^= state[b]      (a != b)     */
    OP_ADDREG = 0x06, /* state[a]  = (state[a]+state[b]) & 0xff */
    OP_MIX    = 0x07, /* composite two-register mix (a != b), see below */
};

typedef struct {
    uint8_t op;
    uint8_t a;
    uint8_t b;
} event_t;

static uint8_t rol8(uint8_t x, unsigned k)
{
    k &= 7u;
    if (k == 0)
        return x;
    return (uint8_t)((x << k) | (x >> (8 - k)));
}

/* Apply one event to the state in the forward direction. */
static void apply_event(uint8_t *state, uint8_t len, const event_t *ev)
{
    if (ev->a >= len)
        return;

    switch (ev->op) {
    case OP_XOR:
        state[ev->a] ^= ev->b;
        break;
    case OP_ADD:
        state[ev->a] = (uint8_t)(state[ev->a] + ev->b);
        break;
    case OP_ROL:
        state[ev->a] = rol8(state[ev->a], ev->b);
        break;
    case OP_SWAP:
        if (ev->b < len) {
            uint8_t t = state[ev->a];
            state[ev->a] = state[ev->b];
            state[ev->b] = t;
        }
        break;
    case OP_XORREG:
        if (ev->b < len && ev->b != ev->a)
            state[ev->a] ^= state[ev->b];
        break;
    case OP_ADDREG:
        if (ev->b < len && ev->b != ev->a)
            state[ev->a] = (uint8_t)(state[ev->a] + state[ev->b]);
        break;
    case OP_MIX:
        /*
         * Composite step over two distinct registers x=state[a], y=state[b]:
         *     x1 = (x + rol8(y, 1)) & 0xff       ; first register updated
         *     y1 = y ^ rol8(x1, 3)               ; uses the UPDATED x1
         * Both writes are committed. The second write depends on the new x1,
         * not on the old x, so the dependency order matters when inverting:
         *     y  = y1 ^ rol8(x1, 3)
         *     x  = (x1 - rol8(y, 1)) & 0xff
         * It is bijective on the (x, y) pair; the rotations by 1 and 3 are
         * fixed in this routine (they are not encoded in the event).
         */
        if (ev->b < len && ev->b != ev->a) {
            uint8_t x  = state[ev->a];
            uint8_t y  = state[ev->b];
            uint8_t x1 = (uint8_t)(x + rol8(y, 1));
            uint8_t y1 = (uint8_t)(y ^ rol8(x1, 3));
            state[ev->a] = x1;
            state[ev->b] = y1;
        }
        break;
    default:
        /* unknown opcode: ignore, keeps replay deterministic */
        break;
    }
}

struct recording {
    uint8_t  code_len;
    uint16_t num_events;
    uint8_t  final_state[MAX_STATE];
    event_t *events;
};

/*
 * cycle.rec layout (little-endian):
 *   char     magic[4]      = "UNSH"
 *   uint8_t  version       = 1
 *   uint8_t  code_len      = L        (MIN_CODE_LEN .. 255)
 *   uint16_t num_events    = N
 *   uint8_t  final_state[L]
 *   struct { uint8_t op, a, b; } events[N]
 */
static int load_recording(const char *path, struct recording *rec)
{
    FILE *f = fopen(path, "rb");
    if (!f) {
        fprintf(stderr, "controller: cannot open recording '%s'\n", path);
        return -1;
    }

    char magic[4];
    uint8_t version, code_len;
    uint16_t num_events;

    if (fread(magic, 1, 4, f) != 4 || memcmp(magic, REC_MAGIC, 4) != 0)
        goto bad;
    if (fread(&version, 1, 1, f) != 1 || version != REC_VERSION)
        goto bad;
    if (fread(&code_len, 1, 1, f) != 1 || code_len < MIN_CODE_LEN)
        goto bad;
    if (fread(&num_events, 2, 1, f) != 1)
        goto bad;

    rec->code_len   = code_len;
    rec->num_events = num_events;

    if (fread(rec->final_state, 1, code_len, f) != code_len)
        goto bad;

    rec->events = calloc(num_events ? num_events : 1, sizeof(event_t));
    if (!rec->events)
        goto bad;

    for (uint16_t i = 0; i < num_events; i++) {
        uint8_t raw[3];
        if (fread(raw, 1, 3, f) != 3) {
            free(rec->events);
            goto bad;
        }
        rec->events[i].op = raw[0];
        rec->events[i].a  = raw[1];
        rec->events[i].b  = raw[2];
    }

    fclose(f);
    return 0;

bad:
    fclose(f);
    fprintf(stderr, "controller: malformed recording\n");
    return -1;
}

static void banner(void)
{
    puts("========================================================");
    puts("  OSCO Line Controller  -  Maintenance Cycle Validator");
    puts("  firmware 2.6.1        Admin / Operator use ONLY");
    puts("========================================================");
    puts("A maintenance cycle was recorded before the last fault.");
    puts("Enter the operator code to re-validate the cycle.");
}

int main(int argc, char **argv)
{
    const char *rec_path = (argc > 1) ? argv[1] : "cycle.rec";
    int rc = 1; /* default: not validated */

    setvbuf(stdout, NULL, _IONBF, 0);
    setvbuf(stderr, NULL, _IONBF, 0);

    struct recording rec;
    if (load_recording(rec_path, &rec) != 0)
        return 1;

    banner();
    printf("code length: %u bytes\n", rec.code_len);
    printf("> ");

    /* read one line of candidate code from stdin */
    char line[MAX_STATE + 2];
    if (!fgets(line, sizeof(line), stdin)) {
        puts("no input");
        goto done;
    }
    size_t n = strlen(line);
    while (n > 0 && (line[n - 1] == '\n' || line[n - 1] == '\r'))
        line[--n] = '\0';

    if (n != rec.code_len) {
        printf("CYCLE STATE MISMATCH - expected %u bytes, got %zu\n",
               rec.code_len, n);
        goto done;
    }

    uint8_t state[MAX_STATE];
    memcpy(state, line, rec.code_len);

    /* replay the recorded cycle forward */
    for (uint16_t i = 0; i < rec.num_events; i++)
        apply_event(state, rec.code_len, &rec.events[i]);

    if (memcmp(state, rec.final_state, rec.code_len) == 0) {
        puts("MAINTENANCE CYCLE VALIDATED - controller state restored.");
        rc = 0;
    } else {
        puts("CYCLE STATE MISMATCH - controller refused the code.");
        rc = 1;
    }

done:
    free(rec.events);
    return rc;
}
