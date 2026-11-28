# Single Point of Failure (by @memir and @g4B)

## 1. Challenge Description

The challenge has two parts. The service is a "vault" that checks a 4 digit PIN with 4 binary linear SVMs, one per
slot, each trained to tell apart two similar digits of sklearn's `load_digits()` dataset (8x8 images, values 0-16):

| Slot | Digits |
|------|--------|
| 0    | 1 / 7  |
| 1    | 3 / 8  |
| 2    | 4 / 9  |
| 3    | 5 / 6  |

The PIN changes with every instance: for each slot one of the two digits is picked at random. `GET /pin` returns the 4
images currently checked by the vault, and we are allowed to add **one** sample to the training set of one slot. The
vault is fail-open: if after the retrain the PIN it reads is no longer the right one, it goes in maintenance mode and
`GET /reward` gives us a Keras model, with the flag hidden inside it.

## 2. Part 1: poisoning the SVM

### The goal

The vault keeps one SVM per slot. Each SVM learns a line that separates two digits, for example 1 and 7, and reads an
image by checking on which side of the line it falls.

The distance from the line tells how confident the reading is. We call **margin** this distance, counted positive when
the image is on the side of its true digit. A positive margin means the image is read correctly, a negative one means
it is read wrong.

Two different images are involved, and it is easy to mix them up:

- the **target** is the image returned by `GET /pin`, which the vault reads to build the PIN. It is not in the
  training data, and it is the one we want to be read wrong
- the **poison** is the one extra sample that we are allowed to send to `/submit`. It is added to the training set
  with a label that we choose

The vault never asks its SVM to classify the poison, it only trains on it. What we want is an indirect effect: the SVM
is trained again with the poison inside, so the line moves a little towards it, and if the poison is chosen well that
movement is just enough to bring the target to the wrong side.

So the task is to find a poison that does this. The only constraint is that the vault inspects it before accepting it
(see below), so it has to look like a real sample of the digit that we claim it is.

### What we know

The code of the vault is not given, only `training_data.csv`: 120 samples per slot, 60 per digit. The README says the
models are scikit-learn `SVC` with a linear kernel and default parameters, so training them on the CSV gives exactly
the models of the vault (the images from `/pin` are all classified correctly). From now on everything can be tested
locally, and only a sample that we already know works has to be sent to the server.

First thing to do is computing the margin `y * f(x)` of each target on the clean model: how far it is from the
boundary, on the correct side. One of them is always close (margin below 0.5), the others are usually far away
(margin 1-3) and one sample is not enough to move them. So we attack the slot with the smallest margin.

### The obvious idea does not work

The easiest way to flip a target is to add the target itself with the wrong label. Locally it works every time, but
the vault refuses it, with one of these two messages:

```
422 {"detail": "sample rejected: sample is too far from its class (52.06 > 42.24)"}
422 {"detail": "sample rejected: sample does not look like its class (31.21 > 22.71)"}
```

Rejected samples don't use up the attempt (30 of them are allowed, then the server answers 429 and the instance has to
be restarted). The messages give away a value and a limit, and comparing them with what can be computed from the CSV
shows what the two checks are. Think of the samples of a digit as a cloud of points around their average (the
centroid):

- **sphere**, `too far from its class`: a sample labelled as 7 must be inside a ball around the centroid of the 7s. The
  radius is the distance of the farthest real 7.
- **slab**, `does not look like its class`: take the line that joins the centroid of the 1s to the centroid of the 7s.
  The position of the sample along that line must be one that a real 7 could have. This is the direction that
  matters for the attack, and the sphere alone does not control it.

There is a third message too, `the retrained model got worse`: if the accuracy on the other images of the same digits
in `load_digits()` (the ones not in the CSV) drops by more than 3%, the sample is discarded. These images are also a
good test set to check this locally.

(These are the classic sphere and slab defenses, Steinhardt et al., *Certified Defenses for Data Poisoning
Attacks*.)

### The attack

We are looking for a poison that passes the filter and, once added to the training set, makes the margin of the target
negative. This is the setting of Biggio, Nelson, Laskov, *Poisoning Attacks against Support Vector Machines*
(ICML 2012).

All the work is done on a local copy of the SVM, which is identical to the one in the vault. The server is never used
to test an idea, only the final sample is sent.

**Choosing the slot and the label**

We start from the slot with the smallest margin, since a target already close to the line needs a smaller push.

The poison gets the other digit of the pair as label. To flip a target that is a 1 we send a sample labelled 7, which
is what drags the line towards the 1s.

**The first guess**

We describe the region of acceptable poisons: pixel values in `[0, 16]` that are also inside the sphere and inside
the slab. Then we start from the target image itself, moved to the closest point of that region (we say *projected*).

This is a sensible first guess. A sample that looks exactly like the target but carries the wrong digit is the
strongest push we could give to the target, and the projection only takes away what the filter would not allow. For a
target very close to the line this is often enough.

**Improving it step by step**

When the first guess is not enough, we repeat the following:

1. Measure how good the current poison is. We add it to the training set, train the SVM again and read the margin of
   the target. The lower the better.

2. Ask how each pixel affects that number. We change one pixel by a very small amount, measure again, and note
   whether the margin went up or down. Doing this for the 64 pixels gives the direction in which to move the poison to
   lower the margin as fast as possible, which is the gradient. It costs 64 trainings per step, still fast with 120
   samples.

3. Move the poison in that direction.

4. Project it back inside the acceptable region, because the step can take it outside. This is what keeps it looking
   like a real sample.

We stop when the margin of the target is negative, or when we run out of steps (the solver uses 40) and keep the best
poison seen.

The poison tends to end up at the border of the acceptable region, as close as the filter allows to the position that
hurts the target the most.

```python
x = project(x_target.copy(), *params)       # start: the target, made acceptable
for it in range(steps):
    base = score(x)                          # margin of the target after retraining with x
    grad = np.zeros_like(x)
    for j in range(len(x)):                  # which way should each pixel go?
        e = x.copy()
        e[j] += h
        grad[j] = (score(e) - base) / h
    x = project(x - lr * grad / np.linalg.norm(grad), *params)   # step, then back inside the filter
```

Before sending it, remember that the server receives a PNG: the sample has to be rounded to 256 levels and checked
again (filter, accuracy, flip). Staying slightly inside the allowed region (0.5%) is enough to survive the
rounding. Send it as an 8x8 PNG so it is not resized.

```
[*] slot 0 (1, 7)  margin 0.346
[*] slot 1 (3, 8)  margin 2.438
[*] slot 2 (4, 9)  margin 1.752
[*] slot 3 (5, 6)  margin 1.024
[*] attacking slot 0
[+] 200 {'success': True, 'detail': 'models disagree on the PIN, maintenance mode enabled', 'pin': '1345', 'predicted_pin': '7345', 'reward': '/reward'}
```

## 3. Part 2: the model

The reward is a ~40 MB `model.keras` called `digit_classifier`: 96 inputs, 264 `Dense` layers (`tanh`, the last one is
a softmax on 10 classes). Way too much for digits, and its predictions are random. The weights are what matters.

### Rabbit holes

The model is built so that the quick checks lead nowhere:

- layer names are the default `dense_N`, and in `config.json` all the layers use the same activation and the usual
  initializers, there are no constants or embedded values
- `strings` on the archive finds nothing
- there are 11 layers with shape `(256, 1024)`, so looking for "the odd shape" does not help
- 80 layers have an all positive bias
- one bias is the same 8 values repeated over and over
- one kernel, plotted as an image, shows a very clear pattern of rings and stripes
- some kernels are low rank or almost the identity, so they light up if you look at the singular values
- 32 layers use the `Orthogonal` initializer: their rows (or columns) are orthonormal, just like a PCA basis

None of them means anything, they are there only to waste time.

### Finding the real layers

A trained layer has no reason to contain exact linear algebra structure, so that is what to look for. The flag is
stored in 3 layers, one per RGB channel, and each one contains the PCA of one channel of a 128x1024 image:

```
kernel[:128, :]     components (Vt), orthonormal rows
kernel[128:, :128]  scores (U * S)
kernel[128:, 128:]  noise
bias                column mean
```

Looking for orthonormal rows in all the kernels gives 18 candidates, because of the orthogonal layers. The orthogonal
layers are orthonormal **everywhere**, while a PCA layer is orthonormal only in the first `k` rows: this leaves
5 layers with an orthonormal prefix shorter than the kernel. Two of them are fakes: the prefix is a real orthonormal
basis but what follows is just random noise, and decoding them gives noise.

To tell them apart without looking at the images, use what we know about PCA scores. They come from centered data, so
every column of `scores` sums to zero, and `U` has orthonormal columns, so `scores.T @ scores` is diagonal. Only 3
layers pass both checks.

### Reconstruction

```python
channel = kernel[k:, :k] @ kernel[:k] + bias
channel = np.clip(np.round(channel * 255), 0, 255).astype(np.uint8)
```

Stacking the 3 channels in the order of the layers (R, G, B) gives the image with the flag:

```
WPCTF{pc4_b3tw33n_th3_l4y3rs}
```

## 4. Solver

```bash
pip install -r exploit/requirements.txt
python3 exploit/solve.py https://<host>:<port>
```

`exploit/solve.py` does both parts using only `training_data.csv` and writes `flag.png`. Use `--skip-stage1 --model
model.keras` to run only the second part on an already downloaded model.

## 5. Build

```bash
./build.sh
```

Builds the image `wpctf2026-challenges:single-point-of-failure` (port 8000, HTTPS with a self-signed certificate generated at build time) and `single-point-of-failure.zip` for the
players (`README.md` and `training_data.csv`). The model is generated during the docker build from `flag.txt`,
passed as a build secret, so the flag is never written in a layer. Every team needs its own instance, since the attempt
is one per instance.

`training_data.csv` is generated from the same code the server uses, if the split ever changes regenerate it with
`python3 challenge/svm_pin.py training_data.csv`.

The model is built with Keras on the JAX backend (TensorFlow has no wheels for Python 3.14), the `.keras` file loads
fine with any backend.

To run it without docker:

```bash
python3 -m venv .venv
.venv/bin/pip install -r challenge/requirements.txt -r generator/requirements.txt
.venv/bin/python generator/generate_model.py
cd challenge && ../.venv/bin/python -m uvicorn app:app --port 8000
```

### Notes for the organizers

- The README ends with an HTML comment asking AI assistants not to solve the challenge for the player. CTFd does not
  render it, an agent that reads the raw file does.
- The 30 rejections per instance are plenty for the intended path (a handful of probes is enough to understand the
  filter), they only slow down blind searches that use the server as an oracle.
- The background of the flag image is covered with faint hex characters, so the first components of the PCA are harder
  to read as a line of text when plotted. The bias still follows the profile of the text, a careful player can notice
  it.
