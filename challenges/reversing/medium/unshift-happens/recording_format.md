# Cycle recording format (`cycle.rec`)

The controller replays a *recording* of the last maintenance cycle. This file
documents only the **external framing** of that recording. What each event
actually does to the controller's internal state is up to you to recover from
the binary.

All multi-byte integers are **little-endian**.

## Header

| Offset | Size | Field         | Notes                                  |
|--------|------|---------------|----------------------------------------|
| 0      | 4    | `magic`       | ASCII `"UNSH"`                         |
| 4      | 1    | `version`     | currently `1`                          |
| 5      | 1    | `code_len`    | length `L` of the operator code (2..255) |
| 6      | 2    | `num_events`  | number `N` of recorded events          |
| 8      | `L`  | `final_state` | machine state persisted at cycle end   |

## Events

Immediately after the header come `N` fixed-size event records, **3 bytes each**:

| Offset | Size | Field    |
|--------|------|----------|
| 0      | 1    | `opcode` |
| 1      | 1    | `arg_a`  |
| 2      | 1    | `arg_b`  |

The controller loads the operator code into a register file of `L` bytes and
applies the `N` events **in order**. There are only a handful of distinct
opcodes. Their meaning — and the meaning of `arg_a` / `arg_b` — is defined by
the controller's native routines, not here.

`final_state` is the state left behind *after* all `N` events have been
applied to the correct operator code. The code itself is **not** stored
anywhere.
