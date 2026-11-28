#!/usr/bin/env python3
"""Compile the flag into evolving-opcode bytecode and a C embed header.

Reads the flag from flag.txt (or --flag-file) and writes vm/program.h, which
vm/vm.c includes, plus build/program.bin for debugging.

This is organizer tooling; it is never shipped to players.
"""

from __future__ import annotations

import argparse
import random
import re
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from isa import INSN, MAGIC, OP, do_binary, morph, rol, ror, u32

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_FLAG_FILE = ROOT / "flag.txt"
FLAG_LEN = 32


class Assembler:
    def __init__(self, flag: bytes, seed: int):
        self.flag = flag
        self.rng = random.Random(seed)
        self.mapping = list(range(16))
        self.rng.shuffle(self.mapping)
        self.initial_mapping = self.mapping.copy()
        self.registers = [0] * 16
        self.code: list[bytes] = []
        self.checks = 0
        self.morphs = 0

    def emit(self, name: str, a: int = 0, b: int = 0, imm: int = 0) -> None:
        physical_opcode = self.mapping.index(OP[name])
        self.code.append(INSN.pack(physical_opcode, a, b, 0, u32(imm)))
        reg = self.registers
        if name == "LI":
            reg[a] = u32(imm)
        elif name == "READ":
            reg[a] = self.flag[imm]
        elif name == "MOV":
            reg[a] = reg[b]
        elif name in ("XOR", "ADD", "SUB", "MUL", "OR", "AND"):
            reg[a] = do_binary(name, reg[a], reg[b])
        elif name == "ROL":
            reg[a] = rol(reg[a], imm)
        elif name == "ROR":
            reg[a] = ror(reg[a], imm)
        elif name == "SHL":
            reg[a] = u32(reg[a] << (imm & 31))
        elif name == "CHECK":
            reg[15] |= reg[a] ^ u32(imm)
            self.checks += 1
        elif name == "MORPH":
            self.mapping = morph(self.mapping, reg[a] ^ u32(imm))
            self.morphs += 1
        elif name == "JNZ":
            # The assembler traces only the successful execution path. The
            # skipped HALT is separately emitted in the stage control flow.
            pass
        elif name != "HALT":
            raise ValueError(name)

    def li_op(self, op: str, reg: int, value: int, src: int = 7):
        self.emit("LI", src, imm=value)
        self.emit(op, reg, src)

    def morph_constant(self) -> None:
        self.emit("LI", 8, imm=self.rng.getrandbits(32))
        self.emit("LI", 9, imm=self.rng.getrandbits(32))
        self.emit("XOR", 8, 9)
        self.emit("MORPH", 8, imm=self.rng.getrandbits(32))

    def stage(self, stage_no: int) -> None:
        # Pack four bytes in big-endian order into r2. Operations use only
        # bytewise reads, rather than a convenient READ32 instruction.
        self.emit("READ", 0, imm=4 * stage_no)
        for offset in range(1, 4):
            self.emit("ROL", 0, imm=8)
            self.emit("READ", 1, imm=4 * stage_no + offset)
            self.emit("OR", 0, 1)
        self.emit("MOV", 2, 0)

        # Two independent, constant-key opcode remappings *before* the check.
        # A solver can reconstruct these with symbolic flag bytes.
        self.morph_constant()
        self.emit("MOV", 3, 2)
        self.li_op("XOR", 3, self.rng.getrandbits(32))
        self.li_op("MUL", 3, self.rng.getrandbits(32) | 1)
        self.emit("ROL", 3, imm=self.rng.randint(1, 31))
        self.li_op("ADD", 3, self.rng.getrandbits(32))
        self.morph_constant()
        self.li_op("XOR", 3, self.rng.getrandbits(32))
        self.emit("ROR", 3, imm=self.rng.randint(1, 31))
        self.li_op("MUL", 3, self.rng.getrandbits(32) | 1)
        self.li_op("SUB", 3, self.rng.getrandbits(32))
        self.emit("ROL", 3, imm=self.rng.randint(1, 31))
        self.li_op("ADD", 3, self.rng.getrandbits(32))

        # Rolling cross-stage checksum: extra, deliberately independent check.
        self.emit("XOR", 10, 2)
        self.li_op("MUL", 10, self.rng.getrandbits(32) | 1)
        self.emit("ROL", 10, imm=self.rng.randint(1, 31))
        self.li_op("XOR", 10, self.rng.getrandbits(32))

        # CHECK is exact, but the 32-bit transform is bijective. Therefore
        # there is exactly one valid 4-byte input per stage.
        self.emit("CHECK", 3, imm=self.registers[3])
        old_mapping = self.mapping.copy()
        self.emit("JNZ", 15, imm=2)  # on mismatch, jump to HALT below

        # This remapping depends on the *correct input bytes* in r2. To decode
        # the next stage, a solver first has to recover the current four bytes.
        self.emit("MORPH", 2, imm=self.rng.getrandbits(32))
        self.emit("JNZ", 14, imm=1)  # unconditional (r14 == 1) skip trap
        old_halt_opcode = old_mapping.index(OP["HALT"])
        self.code.append(INSN.pack(old_halt_opcode, 0, 0, 0, 0))

    def build(self) -> bytes:
        self.emit("LI", 14, imm=1)
        self.emit("LI", 15, imm=0)
        self.emit("LI", 10, imm=0x6A09E667)
        for stage in range(8):
            self.stage(stage)
        self.emit("CHECK", 10, imm=self.registers[10])
        self.emit("HALT")
        assert self.registers[15] == 0
        assert self.checks == 9 and self.morphs == 24
        image = (
            MAGIC
            + bytes(self.initial_mapping)
            + struct.pack("<I", len(self.code))
            + b"".join(self.code)
        )
        return image


def write_header(image: bytes, output: Path):
    values = [f"0x{v:02x}" for v in image]
    output.parent.mkdir(parents=True, exist_ok=True)
    # Kept as one translation unit; the linker should retain the entire image.
    output.write_text(
        "/* Generated by compiler/build.py; DO NOT EDIT. */\n"
        "#include <stdint.h>\n"
        "static const uint8_t program_image[] = {\n"
        + "\n".join(
            "    " + ", ".join(values[i : i + 16]) + ","
            for i in range(0, len(values), 16)
        )
        + "\n};\n"
        "static const unsigned int program_image_length = sizeof(program_image);\n"
    )


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument(
        "--flag-file",
        type=Path,
        default=DEFAULT_FLAG_FILE,
        help="file holding the WPCTF{...} flag, exactly 32 bytes (default: flag.txt)",
    )
    ap.add_argument("--seed", type=lambda x: int(x, 0), default=0xB17AD35E)
    args = ap.parse_args()
    flag = args.flag_file.read_bytes().rstrip(b"\r\n")
    if not re.fullmatch(rb"WPCTF\{[\x21-\x7e]*\}", flag):
        ap.error("flag must match WPCTF{...} and use printable ASCII only")
    if len(flag) != FLAG_LEN:
        ap.error(f"flag must be exactly {FLAG_LEN} bytes, got {len(flag)}")
    build = ROOT / "build"
    build.mkdir(exist_ok=True)
    image = Assembler(flag, args.seed).build()
    (build / "program.bin").write_bytes(image)
    write_header(image, ROOT / "vm" / "program.h")
    n = struct.unpack_from("<I", image, 24)[0]
    print(f"Generated {n} VM instructions, {len(image)} bytes, 24 MORPH operations")
    print(
        "Generated vm/program.h and build/program.bin; flag is not stored in plaintext."
    )


if __name__ == "__main__":
    main()
