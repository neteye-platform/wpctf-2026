/* MorphVM challenge runtime. Only the compiled executable is distributed. */
#include <stdint.h>
#include <stdio.h>
#include <string.h>

#include "program.h"

#define REGS 16u
#define MAX_STEPS 12000u
#define FLAG_LEN 32u
#define IMAGE_OFFSET 28u
#define INSNSIZE 8u

/* The semantic instruction IDs, not physical opcodes. */
enum { HALT, LI, READ, MOV, XOR, ADD, SUB, MUL, ROL, ROR,
       OR, AND, CHECK, MORPH, JNZ, SHL };

typedef struct {
    uint32_t reg[REGS];
    uint8_t map[16];
    const uint8_t *code;
    uint32_t code_count;
    uint32_t pc;
    uint32_t checks;
} VM;

static uint32_t rotl32(uint32_t v, uint32_t n) {
    n &= 31u;
    return (v << n) | (v >> ((32u - n) & 31u));
}

static uint32_t rotr32(uint32_t v, uint32_t n) {
    n &= 31u;
    return (v >> n) | (v << ((32u - n) & 31u));
}

static uint32_t load_le32(const uint8_t *ptr) {
    return (uint32_t)ptr[0] | ((uint32_t)ptr[1] << 8) |
           ((uint32_t)ptr[2] << 16) | ((uint32_t)ptr[3] << 24);
}

static void morph_map(uint8_t map[16], uint32_t key) {
    uint32_t x = key ^ 0x9E3779B9u;
    for (unsigned i = 15; i != 0; i--) {
        x ^= x << 13;
        x ^= x >> 17;
        x ^= x << 5;
        unsigned j = x % (i + 1);
        uint8_t tmp = map[i];
        map[i] = map[j];
        map[j] = tmp;
    }
}

static int run_vm(const uint8_t input[FLAG_LEN]) {
    VM vm = {0};
    if (program_image_length < IMAGE_OFFSET ||
        memcmp(program_image, "MVMBLOB1", 8) != 0) return 0;
    memcpy(vm.map, program_image + 8, 16);
    vm.code_count = load_le32(program_image + 24);
    if (vm.code_count == 0 || vm.code_count > (program_image_length - IMAGE_OFFSET) / INSNSIZE ||
        vm.code_count * INSNSIZE != program_image_length - IMAGE_OFFSET) return 0;
    vm.code = program_image + IMAGE_OFFSET;

    for (uint32_t steps = 0; steps < MAX_STEPS; steps++) {
        if (vm.pc >= vm.code_count) return 0;
        const uint8_t *ins = vm.code + vm.pc * INSNSIZE;
        const uint32_t a = ins[1], b = ins[2];
        const uint32_t imm = load_le32(ins + 4);
        if (ins[0] >= 16 || a >= REGS || b >= REGS) return 0;
        vm.pc++;

        /* This lookup table is mutated by MORPH. */
        switch (vm.map[ins[0]]) {
            case HALT:
                return vm.reg[15] == 0 && vm.checks == 9 && vm.pc == vm.code_count;
            case LI: vm.reg[a] = imm; break;
            case READ:
                if (imm >= FLAG_LEN) return 0;
                vm.reg[a] = input[imm]; break;
            case MOV: vm.reg[a] = vm.reg[b]; break;
            case XOR: vm.reg[a] ^= vm.reg[b]; break;
            case ADD: vm.reg[a] += vm.reg[b]; break;
            case SUB: vm.reg[a] -= vm.reg[b]; break;
            case MUL: vm.reg[a] *= vm.reg[b]; break;
            case ROL: vm.reg[a] = rotl32(vm.reg[a], imm); break;
            case ROR: vm.reg[a] = rotr32(vm.reg[a], imm); break;
            case OR:  vm.reg[a] |= vm.reg[b]; break;
            case AND: vm.reg[a] &= vm.reg[b]; break;
            case CHECK:
                vm.reg[15] |= vm.reg[a] ^ imm;
                vm.checks++;
                break;
            case MORPH:
                morph_map(vm.map, vm.reg[a] ^ imm);
                break;
            case JNZ:
                if (vm.reg[a] != 0) {
                    int32_t offset = (int32_t)imm;
                    int64_t dest = (int64_t)vm.pc + offset;
                    if (dest < 0 || dest >= (int64_t)vm.code_count) return 0;
                    vm.pc = (uint32_t)dest;
                }
                break;
            case SHL: vm.reg[a] <<= imm & 31u; break;
            default: return 0;
        }
    }
    return 0;
}

int main(void) {
    char input[128];
    fputs("MorphVM :: enter flag > ", stdout);
    fflush(stdout);
    if (!fgets(input, sizeof(input), stdin)) return 1;
    input[strcspn(input, "\r\n")] = '\0';
    if (strlen(input) != FLAG_LEN) {
        puts("Rejected.");
        return 1;
    }
    if (run_vm((const uint8_t *)input)) {
        puts("Accepted.");
        return 0;
    }
    puts("Rejected.");
    return 1;
}
