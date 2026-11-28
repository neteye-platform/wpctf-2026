# Karnaugh Lock: walkthrough

There are three ways to solve this challenge. This walkthrough follows the Karnaugh map one: draw one map per block, then overlay the maps until every button is fixed. The other two are described below and are just as valid.

**Notation:** `b3'` means NOT b3, `·` is AND, `+` is OR. A K-map cell is written as the block's four buttons in order, e.g. `0110` for a block reading b2, b4, b6, b11 means b2=0, b4=1, b6=1, b11=0.

**Brute force.** The circuit has 2¹⁶ = 65,536 possible combinations, so a script that checks them **efficiently** can find the flag. See the last section.

**By hand.** You can also trace the circuit gate by gate, keeping track of the gate values in your head or on paper. The circuit can be simulated with [Digital](https://github.com/hneemann/Digital), which shows the state of every wire while it runs.

**Karnaugh maps** (this walkthrough). To follow it, read about [De Morgan's laws](https://en.wikipedia.org/wiki/De_Morgan%27s_laws) and [Karnaugh maps](https://en.wikipedia.org/wiki/Karnaugh_map), two foundations of combinational logic.

## 0. What the circuit is

- 16 buttons `b0`…`b15`, each on its own vertical rail.
- 5 framed blocks **F0…F4**. Each is a two-level network of 3–8 small gates and one final gate. A bubble on a gate input is an inverted input; a bubble on the output makes the gate a NAND.
- One more small framed block **F5** on b3 and b13; it needs no K-map (section 0a).
- All block outputs go into one big NAND followed by a NAND with both inputs tied (a NOT), so `UNLOCK = F0 · F1 · … · F5`. The light only turns on when every block outputs 1.
- Follow each gate input back to its rail to find the four buttons a block reads.

| block | buttons | gates | style | what it computes |
|---|---|---|---|---|
| F0 | b5, b1, b8, b4 | 6 | OR → NAND → NAND-as-NOT | product of sums (disguised AND) |
| F1 | b1, b6, b9, b10 | 8 | OR → AND | product of sums |
| F2 | b12, b7, b8, b2 | 4 | AND → OR | sum of products |
| F3 | b15, b0, b5, b8 | 5 | AND → OR | sum of products |
| F4 | b14, b11, b15, b0 | 3 | NAND → NAND | sum of products (De Morgan) |

![The circuit](circuit.svg)

## 0a. The small block F5 (no K-map needed)

F5 reads only b3 and b13. Follow it gate by gate:

1. `NOT b13` gives `b13'`.
2. `NOR(b13', b3)` = `(b13' + b3)'` = `b13 · b3'` (De Morgan).
3. `NAND(x, 1)` = `x'`: a NAND with one input tied to 1 is just a NOT.
4. `XOR(x', 1)` = `x`: XOR with 1 is another NOT, which cancels step 3.

So F5 = `b13 · b3'`, which is 1 only for **b3 = 0, b13 = 1**. The K-maps below are only needed for F0…F4.

## 1. Turn every block into an expression

- **AND → OR**: each AND gate is one product term (plain input = `b`, bubbled input = `b'`). The block is 1 if any term is 1.
- **NAND → NAND** is the same thing: by De Morgan, `NAND(NAND(x), NAND(y), …) = x + y + …`. Read the first-level NANDs as AND terms and the last NAND as an OR.
- **OR → AND**: each OR gate is a clause. The block is 0 if any clause is 0, and a clause is 0 only when all its inputs are 0 (plain inputs 0, bubbled inputs 1).
- **OR → NAND → NAND-as-NOT** is OR → AND with two inversions that cancel.

| block | expression (one term per first-level gate) |
|---|---|
| F0 | (b5 + b4) · (b5' + b1') · (b1 + b8' + b4') · (b8 + b4) · (b5 + b1) · (b1' + b8) |
| F1 | (b6' + b10') · (b1 + b9) · (b6 + b10) · (b6' + b9') · (b1' + b9') · (b1 + b10) · (b1 + b6') · (b9' + b10) |
| F2 | b12·b7·b8·b2' + b12·b8·b2' + b12'·b7'·b8'·b2 + b12·b7'·b8·b2' |
| F3 | b15'·b0·b5·b8' + b15'·b0'·b5'·b8' + b15·b0'·b5·b8 + b0'·b5'·b8' + b15·b0'·b5'·b8' |
| F4 | b14·b11·b15·b0 + b14'·b11·b15'·b0 + b14'·b11'·b15'·b0' |

## 2. Draw a Karnaugh map for each block

Rows are a block's first two buttons and columns its last two, both in Gray order `00 01 11 10` (neighbouring cells differ by one bit, and the edges wrap around). Each first-level gate fills one **red group** in the picture. The gates overlap a lot, and many are redundant (dashed): the union is much smaller than the gate count suggests, and only the map makes that obvious.

- SOP blocks: the red groups are the **1s**, shaded blue.
- POS blocks: the red groups are the **0s**, shaded orange.
- The green dot marks where the answer lands; you only know that at the end.

### F0: b5, b1, b8, b4 (OR → NAND → NAND-as-NOT)

![K-map of F0](solution_img/F0.svg)

| b5 b1 \ b8 b4 | 00 | 01 | 11 | 10 |
|:-:|:-:|:-:|:-:|:-:|
| **00** | 0 | 0 | 0 | 0 |
| **01** | 0 | 0 | **1** | 0 |
| **11** | 0 | 0 | 0 | 0 |
| **10** | 0 | **1** | 0 | **1** |

Gates:

1. `(b5 + b4)`
2. `(b5' + b1')`
3. `(b1 + b8' + b4')`
4. `(b8 + b4)`
5. `(b5 + b1)`
6. `(b1' + b8)`

b5b1b8b4 = 1 in 3 of 16 cells: `0111`, `1001`, `1010`

### F1: b1, b6, b9, b10 (OR → AND)

![K-map of F1](solution_img/F1.svg)

| b1 b6 \ b9 b10 | 00 | 01 | 11 | 10 |
|:-:|:-:|:-:|:-:|:-:|
| **00** | 0 | 0 | **1** | 0 |
| **01** | 0 | 0 | 0 | 0 |
| **11** | **1** | 0 | 0 | 0 |
| **10** | 0 | **1** | 0 | 0 |

Gates:

1. `(b6' + b10')`
2. `(b1 + b9)`
3. `(b6 + b10)`
4. `(b6' + b9')`
5. `(b1' + b9')`
6. `(b1 + b10)` (redundant)
7. `(b1 + b6')` (redundant)
8. `(b9' + b10)` (redundant)

b1b6b9b10 = 1 in 3 of 16 cells: `0011`, `1001`, `1100`

### F2: b12, b7, b8, b2 (AND → OR)

![K-map of F2](solution_img/F2.svg)

| b12 b7 \ b8 b2 | 00 | 01 | 11 | 10 |
|:-:|:-:|:-:|:-:|:-:|
| **00** | 0 | **1** | 0 | 0 |
| **01** | 0 | 0 | 0 | 0 |
| **11** | 0 | 0 | 0 | **1** |
| **10** | 0 | 0 | 0 | **1** |

Gates:

1. `b12·b7·b8·b2'` (redundant)
2. `b12·b8·b2'`
3. `b12'·b7'·b8'·b2`
4. `b12·b7'·b8·b2'` (redundant)

b12b7b8b2 = 1 in 3 of 16 cells: `0001`, `1010`, `1110`

### F3: b15, b0, b5, b8 (AND → OR)

![K-map of F3](solution_img/F3.svg)

| b15 b0 \ b5 b8 | 00 | 01 | 11 | 10 |
|:-:|:-:|:-:|:-:|:-:|
| **00** | **1** | 0 | 0 | 0 |
| **01** | 0 | 0 | 0 | **1** |
| **11** | 0 | 0 | 0 | 0 |
| **10** | **1** | 0 | **1** | 0 |

Gates:

1. `b15'·b0·b5·b8'`
2. `b15'·b0'·b5'·b8'` (redundant)
3. `b15·b0'·b5·b8`
4. `b0'·b5'·b8'`
5. `b15·b0'·b5'·b8'` (redundant)

b15b0b5b8 = 1 in 4 of 16 cells: `0000`, `0110`, `1000`, `1011`

### F4: b14, b11, b15, b0 (NAND → NAND)

![K-map of F4](solution_img/F4.svg)

| b14 b11 \ b15 b0 | 00 | 01 | 11 | 10 |
|:-:|:-:|:-:|:-:|:-:|
| **00** | **1** | 0 | 0 | 0 |
| **01** | 0 | **1** | 0 | 0 |
| **11** | 0 | 0 | **1** | 0 |
| **10** | 0 | 0 | 0 | 0 |

Gates:

1. `b14·b11·b15·b0`
2. `b14'·b11·b15'·b0`
3. `b14'·b11'·b15'·b0'`

b14b11b15b0 = 1 in 3 of 16 cells: `0000`, `0101`, `1111`

No block pins down a single button on its own: in every map, each button takes both values among the cells where the block is 1.

## 3. Overlay the maps until everything is fixed

Keep, for every block, the list of cells where it is 1 and that are still possible. There are two moves:

- **Overlay (prune).** Two blocks that share buttons must agree on them. Look at which values of the shared buttons the other block still allows, and cross out every cell of this block that uses a value outside that list.
- **Fix.** When all remaining cells of a block agree on a button, that button is settled. A settled button rules out cells in every other block that reads it.

### Step 1: overlay F3 with F0

*Known so far: nothing yet.* They share b5, b8.

F0's possible cells only allow (b5, b8) ∈ {`01`, `10`, `11`}. In F3 (b15b0b5b8), the cells `0000`, `1000` use other values, so they are crossed out. F3 is left with `0110`, `1011`.

| F0: still possible (green) | F3: kept (green), crossed out (red) |
|:-:|:-:|
| ![](solution_img/step1_F0.svg) | ![](solution_img/step1_F3.svg) |

### Step 2: fix from F3

*Known so far: nothing yet.*

F3 (b15b0b5b8) has 2 possible cells left: `0110`, `1011`. All of them agree on the buttons below, so those are fixed.

→ **b5=1**

![F3: remaining (green), crossed out earlier (red), ruled out by known buttons (grey)](solution_img/step2_F3.svg)

### Step 3: fix from F0

*Known so far: b5=1.*

F0 (b5b1b8b4) has 2 possible cells left: `1001`, `1010`. All of them agree on the buttons below, so those are fixed.

→ **b1=0**

![F0: remaining (green), crossed out earlier (red), ruled out by known buttons (grey)](solution_img/step3_F0.svg)

### Step 4: fix from F1

*Known so far: b1=0.*

F1 (b1b6b9b10) has 1 possible cell left: `0011`. Only one cell is left, so every button it reads is fixed.

→ **b6=0**, **b9=1**, **b10=1**

![F1: remaining (green), crossed out earlier (red), ruled out by known buttons (grey)](solution_img/step4_F1.svg)

### Step 5: overlay F4 with F3

*Known so far: b5=1.* They share b15, b0.

F3's possible cells only allow (b15, b0) ∈ {`01`, `10`}. In F4 (b14b11b15b0), the cells `0000`, `1111` use other values, so they are crossed out. F4 is left with `0101`.

| F3: still possible (green) | F4: kept (green), crossed out (red) |
|:-:|:-:|
| ![](solution_img/step5_F3.svg) | ![](solution_img/step5_F4.svg) |

### Step 6: fix from F4

*Known so far: nothing yet.*

F4 (b14b11b15b0) has 1 possible cell left: `0101`. Only one cell is left, so every button it reads is fixed.

→ **b14=0**, **b11=1**, **b15=0**, **b0=1**

![F4: remaining (green), crossed out earlier (red), ruled out by known buttons (grey)](solution_img/step6_F4.svg)

### Step 7: fix from F3

*Known so far: b15=0, b0=1, b5=1.*

F3 (b15b0b5b8) has 1 possible cell left: `0110`. Only one cell is left, so every button it reads is fixed.

→ **b8=0**

![F3: remaining (green), crossed out earlier (red), ruled out by known buttons (grey)](solution_img/step7_F3.svg)

### Step 8: fix from F2

*Known so far: b8=0.*

F2 (b12b7b8b2) has 1 possible cell left: `0001`. Only one cell is left, so every button it reads is fixed.

→ **b12=0**, **b7=0**, **b2=1**

![F2: remaining (green), crossed out earlier (red), ruled out by known buttons (grey)](solution_img/step8_F2.svg)

### Step 9: fix from F0

*Known so far: b5=1, b1=0, b8=0.*

F0 (b5b1b8b4) has 1 possible cell left: `1001`. Only one cell is left, so every button it reads is fixed.

→ **b4=1**

![F0: remaining (green), crossed out earlier (red), ruled out by known buttons (grey)](solution_img/step9_F0.svg)

## 4. Answer

Every button is fixed (b3 and b13 from F5, all others from the K-maps). This setting makes all 6 blocks output 1, so UNLOCK lights. No other setting does.

| b0 | b1 | b2 | b3 | b4 | b5 | b6 | b7 | b8 | b9 | b10 | b11 | b12 | b13 | b14 | b15 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| **1** | **0** | **1** | **0** | **1** | **1** | **0** | **0** | **0** | **1** | **1** | **1** | **0** | **1** | **0** | **0** |

Flag bits, b0 to b15: `1010110001110100` (hex `AC74`).

**Flag: `WPCTF{1010110001110100}`**

## Brute-force solution

`exploit.py` doesn't use K-maps. It feeds Digital's test runner all 65,536 settings, each expecting UNLOCK to stay off, and reports the one row where the light turns on.

```sh
DIGITAL_JAR=/path/to/Digital.jar python3 exploit.py lock.dig
```
