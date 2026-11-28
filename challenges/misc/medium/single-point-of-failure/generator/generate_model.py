#!/usr/bin/env python3
"""
Builds the reward model for single-point-of-failure.

The flag is rendered on an RGB image and each channel is stored as its PCA
inside the kernel/bias of a Dense layer:

    kernel[:k, :]   components (orthonormal rows)
    kernel[k:, :k]  scores
    kernel[k:, k:]  noise
    bias            column mean

The three layers are hidden among a few hundred decoys. Some decoys are
plain random layers, some are built to look interesting on purpose (see
build_model).

Usage:
    python3 generate_model.py --flag-file ../flag.txt --out ../challenge/assets/model.keras
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

os.environ.setdefault("KERAS_BACKEND", "jax")
import keras  # noqa: E402

HERE = Path(__file__).resolve().parent

IMAGE_H = 128
IMAGE_W = 1024
K = IMAGE_H                     # full rank, the inverse is exact
REAL_SHAPE = (K + IMAGE_H, IMAGE_W)

INPUT_DIM = 96
NUM_PLAIN_DECOYS = 240
MIN_GAP = 6
EDGE_MARGIN = 10
SEED = 20260911

UNIT_CHOICES = [32, 48, 64, 96, 128, 160, 192, 224, 256, 320, 384, 512]
UNIT_WEIGHTS = [10, 12, 14, 12, 10, 8, 7, 6, 6, 4, 3, 2]


def random_initializers(rng: np.random.Generator):
    r = rng.random()
    if r < 0.45:
        kernel_init = keras.initializers.GlorotUniform()
    elif r < 0.85:
        kernel_init = keras.initializers.RandomNormal(stddev=float(rng.uniform(0.02, 1.4)))
    else:
        kernel_init = keras.initializers.Orthogonal(gain=float(rng.choice([1.0, 1.0, rng.uniform(0.5, 1.5)])))

    if rng.random() < 0.35:
        # non negative, like the real biases
        lo = float(rng.uniform(0.0, 0.3))
        hi = float(rng.uniform(lo + 0.05, lo + 0.6))
        bias_init = keras.initializers.RandomUniform(minval=lo, maxval=hi)
    else:
        bias_init = keras.initializers.RandomNormal(stddev=float(rng.uniform(0.02, 0.5)))
    return kernel_init, bias_init


def random_units(rng: np.random.Generator) -> int:
    p = np.array(UNIT_WEIGHTS) / sum(UNIT_WEIGHTS)
    return int(rng.choice(UNIT_CHOICES, p=p))


def draw_text(text: str, h: int, w: int, fill, background) -> Image.Image:
    img = Image.new("RGB", (w, h), background)
    draw = ImageDraw.Draw(img)
    max_w, max_h = int(w * 0.84), int(h * 0.4)
    size = max_h
    while size > 8:
        font = ImageFont.load_default(size=size)
        left, top, right, bottom = draw.textbbox((0, 0), text, font=font)
        if right - left <= max_w and bottom - top <= max_h:
            break
        size -= 2
    else:
        raise RuntimeError(f"text does not fit in a {w}x{h} image")
    left, top, right, bottom = draw.textbbox((0, 0), text, font=font)
    pos = ((w - (right - left)) // 2 - left, (h - (bottom - top)) // 2 - top)
    draw.text(pos, text, font=font, fill=fill)
    return img


def render_flag(flag: str, h: int, w: int) -> np.ndarray:
    rng = np.random.default_rng(7)
    cols = np.linspace(0.0, 1.0, w)
    rows = np.linspace(0.0, 1.0, h)

    # a different gradient per channel
    bg = np.zeros((h, w, 3))
    for c, (c0, c1, mix) in enumerate([(18, 70, 0.75), (24, 130, 0.35), (46, 150, 0.55)]):
        bg[:, :, c] = c0 + (c1 - c0) * (mix * cols[None, :] + (1 - mix) * rows[:, None])

    # faint hex characters all over the background
    layer = Image.new("L", (w, h), 0)
    draw = ImageDraw.Draw(layer)
    for y in range(-4, h, 14):
        x = -int(rng.integers(0, 10))
        while x < w:
            font = ImageFont.load_default(size=int(rng.integers(10, 16)))
            chunk = "".join(rng.choice(list("0123456789abcdef"), size=int(rng.integers(1, 4))))
            draw.text((x, y + int(rng.integers(-2, 3))), chunk, font=font, fill=int(rng.integers(90, 200)))
            x += int(draw.textlength(chunk, font=font)) + int(rng.integers(2, 9))
    bg += (np.asarray(layer) / 255.0)[:, :, None] * np.array([60, 70, 80])

    bg = np.clip(bg + rng.normal(scale=1.5, size=bg.shape), 0, 255).astype(np.uint8)

    text = np.asarray(draw_text(flag, h, w, fill=(255, 255, 255), background=(0, 0, 0)).convert("L")) > 127
    img = bg.copy()
    img[text] = (255, 205, 60)
    return img


def channel_pca(channel: np.ndarray, k: int):
    mean = channel.mean(axis=0)
    u, s, vt = np.linalg.svd(channel - mean, full_matrices=False)
    return vt[:k], u[:, :k] * s[:k], mean


def pack_pca(components, scores, mean, rng):
    h, w = scores.shape[0], components.shape[1]
    k = components.shape[0]
    noise = rng.normal(scale=max(float(scores.std()), 1e-3), size=(h, w - k))
    kernel = np.vstack([components, np.hstack([scores, noise])])
    return kernel.astype(np.float32), mean.astype(np.float32)


def fake_pca(rng):
    """Orthonormal prefix like a real layer, but the rest is just noise."""
    q, _ = np.linalg.qr(rng.normal(size=(IMAGE_W, K)))
    components = q.T
    scores = rng.normal(scale=rng.uniform(0.2, 0.6), size=(IMAGE_H, K))
    mean = np.clip(np.linspace(*rng.uniform(0.05, 0.5, size=2), IMAGE_W) + rng.normal(scale=0.03, size=IMAGE_W), 0, 1)
    return pack_pca(components, scores, mean, rng)


def pattern_kernel(rng):
    """Kernel that shows a clear (meaningless) pattern when looked at as an image."""
    h, w = 96, 768
    yy, xx = np.mgrid[0:h, 0:w]
    cx, cy = rng.uniform(0, w), rng.uniform(0, h)
    rings = np.sin(np.hypot(xx - cx, yy - cy) / rng.uniform(4, 8))
    stripes = np.sin((xx * np.cos(0.6) + yy * np.sin(0.6)) / rng.uniform(6, 12))
    kernel = 0.3 * (rings + stripes) + rng.normal(scale=0.05, size=(h, w))
    bias = rng.normal(scale=0.1, size=w)
    return kernel.astype(np.float32), bias.astype(np.float32)


def periodic_bias(rng):
    """Bias that repeats the same short sequence over and over."""
    units = 64
    kernel = rng.normal(scale=0.15, size=(REAL_SHAPE[0], units))
    period = rng.uniform(0.05, 0.5, size=8)
    bias = np.tile(period, units // len(period))
    return kernel.astype(np.float32), bias.astype(np.float32)


def low_rank(rng, shape):
    r = int(rng.integers(1, 5))
    kernel = rng.normal(size=(shape[0], r)) @ rng.normal(size=(r, shape[1]))
    kernel *= np.sqrt(2.0 / sum(shape)) / kernel.std()
    return kernel.astype(np.float32), rng.normal(scale=0.1, size=shape[1]).astype(np.float32)


def near_identity(rng, n):
    kernel = np.eye(n) * rng.uniform(0.8, 1.2) + rng.normal(scale=0.02, size=(n, n))
    return kernel.astype(np.float32), rng.normal(scale=0.05, size=n).astype(np.float32)


def place(rng, total, count):
    while True:
        pos = sorted(rng.choice(np.arange(EDGE_MARGIN, total - EDGE_MARGIN), size=count, replace=False).tolist())
        if all(b - a >= MIN_GAP for a, b in zip(pos, pos[1:])):
            return pos


def build_model(real_weights, rng):
    # (kind, kernel shape, weights or None)
    special = [("real", REAL_SHAPE, w) for w in real_weights]
    special += [("twin", REAL_SHAPE, None) for _ in range(4)]
    special += [("orthogonal", REAL_SHAPE, None) for _ in range(2)]
    special += [("fake_pca", REAL_SHAPE, fake_pca(rng)) for _ in range(2)]
    special += [("pattern", (96, 768), pattern_kernel(rng))]
    special += [("periodic", (REAL_SHAPE[0], 64), periodic_bias(rng))]
    for _ in range(6):
        shape = (int(rng.choice([128, 256, 512])), int(rng.choice([128, 256, 512])))
        special.append(("low_rank", shape, low_rank(rng, shape)))
    for _ in range(4):
        n = int(rng.choice([64, 128, 256]))
        special.append(("identity", (n, n), near_identity(rng, n)))

    # shuffle everything but keep the real layers in R, G, B order
    order = rng.permutation(len(special))
    real_slots = sorted(i for i, j in enumerate(order) if special[j][0] == "real")
    shuffled = [special[j] for j in order]
    reals = iter(s for s in special if s[0] == "real")
    for i in real_slots:
        shuffled[i] = next(reals)

    total = NUM_PLAIN_DECOYS + len(shuffled)
    positions = place(rng, total, len(shuffled))
    at = dict(zip(positions, shuffled))

    x = inputs = keras.Input(shape=(INPUT_DIM,), name="features")
    to_set = []
    manifest = []
    for pos in range(total):
        if pos in at:
            kind, shape, weights = at[pos]
            units = shape[1]
        else:
            kind, weights = "plain", None
            nxt = at.get(pos + 1)
            units = nxt[1][0] if nxt else random_units(rng)

        kernel_init, bias_init = random_initializers(rng)
        if kind == "orthogonal":
            kernel_init = keras.initializers.Orthogonal()
        elif kind == "twin":
            while isinstance(kernel_init, keras.initializers.Orthogonal):
                kernel_init, bias_init = random_initializers(rng)
        elif weights is not None:
            # the values are set later, declare an initializer that matches them,
            # off by as much as a real random draw would be
            kernel, bias = weights
            stddev = kernel.std() * (1 + rng.normal(scale=1 / np.sqrt(2 * kernel.size)))
            step = (bias.max() - bias.min()) / bias.size
            kernel_init = keras.initializers.RandomNormal(stddev=float(stddev))
            bias_init = keras.initializers.RandomUniform(
                minval=float(bias.min() - rng.exponential(step)), maxval=float(bias.max() + rng.exponential(step))
            )

        layer = keras.layers.Dense(units, activation="tanh", kernel_initializer=kernel_init, bias_initializer=bias_init)
        x = layer(x)
        if weights is not None:
            to_set.append((layer, weights))
        if kind != "plain":
            manifest.append({"position": pos, "kind": kind, "shape": list(at[pos][1])})

    kernel_init, bias_init = random_initializers(rng)
    outputs = keras.layers.Dense(10, activation="softmax", kernel_initializer=kernel_init, bias_initializer=bias_init)(x)
    model = keras.Model(inputs, outputs, name="digit_classifier")

    for layer, (kernel, bias) in to_set:
        assert layer.kernel.shape == kernel.shape, (layer.name, layer.kernel.shape, kernel.shape)
        layer.set_weights([kernel, bias])

    for entry in manifest:
        entry["name"] = model.layers[entry["position"] + 1].name
    return model, manifest


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--flag-file", default=str(HERE.parent / "flag.txt"))
    parser.add_argument("--out", default=str(HERE.parent / "challenge" / "assets" / "model.keras"))
    parser.add_argument("--debug-dir", default=None, help="also write the flag image and the layer map here")
    args = parser.parse_args()

    flag = Path(args.flag_file).read_text(encoding="utf-8").strip()
    if not flag:
        raise SystemExit("empty flag")

    rng = np.random.default_rng(SEED)
    image = render_flag(flag, IMAGE_H, IMAGE_W)
    real_weights = [pack_pca(*channel_pca(image[:, :, c] / 255.0, K), rng) for c in range(3)]

    model, manifest = build_model(real_weights, rng)

    pred = model.predict(np.random.default_rng(0).normal(size=(2, INPUT_DIM)).astype(np.float32), verbose=0)
    assert np.isfinite(pred).all()

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    model.save(out)
    print(f"[+] {out} ({out.stat().st_size / 1e6:.1f} MB, {len(model.layers) - 1} Dense layers)")

    if args.debug_dir:
        debug = Path(args.debug_dir)
        debug.mkdir(parents=True, exist_ok=True)
        Image.fromarray(image).save(debug / "flag.png")
        (debug / "layers.json").write_text(json.dumps(manifest, indent=2))
        print(f"[+] debug files in {debug}")


if __name__ == "__main__":
    main()
