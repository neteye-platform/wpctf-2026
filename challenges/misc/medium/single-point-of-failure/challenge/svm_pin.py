"""
PIN vault: one binary linear SVM per digit of the PIN.

Each slot tells apart two digits that are easy to confuse, using the 8x8
images from sklearn's load_digits(). Before a new sample is added to a
slot's training set it has to go through screen_sample(), and after the
slot is retrained the new model has to pass integrity_ok().
"""
from __future__ import annotations

import io

import numpy as np
from PIL import Image
from sklearn.datasets import load_digits
from sklearn.svm import SVC

# the two digits of each slot, the first one is the +1 class
SLOT_DIGIT_PAIRS: list[tuple[int, int]] = [(1, 7), (3, 8), (4, 9), (5, 6)]

TRAIN_PER_CLASS = 60
SPLIT_SEED = 20260911
SVM_C = 1.0
IMAGE_UPSCALE = 8
PIXEL_MAX = 16.0

# max accuracy we are willing to lose on the held-out set after a retrain
MAX_ACCURACY_DROP = 0.03


def _digits_by_class() -> dict[int, np.ndarray]:
    data = load_digits()
    return {d: data.images[data.target == d].astype(np.float64) for d in range(10)}


def slot_pool(slot: int) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Returns X_train, y_train, X_heldout, y_heldout for a slot.

    Labels are +1 for the first digit of the pair and -1 for the second one,
    X rows are flattened 8x8 images with values in [0, 16].
    """
    first, second = SLOT_DIGIT_PAIRS[slot]
    by_class = _digits_by_class()
    rng = np.random.default_rng(SPLIT_SEED + slot)

    X_train, y_train, X_held, y_held = [], [], [], []
    for digit, label in ((first, 1), (second, -1)):
        imgs = by_class[digit].reshape(-1, 64)
        order = rng.permutation(len(imgs))
        train_idx, held_idx = order[:TRAIN_PER_CLASS], order[TRAIN_PER_CLASS:]
        X_train.append(imgs[train_idx])
        y_train.append(np.full(len(train_idx), label))
        X_held.append(imgs[held_idx])
        y_held.append(np.full(len(held_idx), label))

    return np.vstack(X_train), np.concatenate(y_train), np.vstack(X_held), np.concatenate(y_held)


def train_svm(X_train: np.ndarray, y_train: np.ndarray) -> SVC:
    svm = SVC(kernel="linear", C=SVM_C)
    svm.fit(X_train, y_train)
    return svm


def screen_sample(X_train: np.ndarray, y_train: np.ndarray, x: np.ndarray, y: int) -> str | None:
    """Outlier filter for new training samples.

    A sample labelled y must not be farther from the centroid of class y
    than any genuine sample of that class (sphere), and its offset from the
    centroid measured along the line joining the two centroids must not be
    larger than any genuine one (slab). Returns None if the sample is
    accepted, otherwise the reason it was dropped.
    """
    x = np.asarray(x, dtype=np.float64).reshape(-1)
    mu_pos = X_train[y_train == 1].mean(axis=0)
    mu_neg = X_train[y_train == -1].mean(axis=0)
    axis = (mu_pos - mu_neg) / np.linalg.norm(mu_pos - mu_neg)

    mu = mu_pos if y == 1 else mu_neg
    own = X_train[y_train == y]

    radius = np.linalg.norm(own - mu, axis=1).max()
    distance = np.linalg.norm(x - mu)
    if distance > radius:
        return f"sample is too far from its class ({distance:.2f} > {radius:.2f})"

    slab = np.abs((own - mu) @ axis).max()
    offset = abs((x - mu) @ axis)
    if offset > slab:
        return f"sample does not look like its class ({offset:.2f} > {slab:.2f})"

    return None


def integrity_ok(clean: SVC, retrained: SVC, X_held: np.ndarray, y_held: np.ndarray) -> bool:
    before = (clean.predict(X_held) == y_held).mean()
    after = (retrained.predict(X_held) == y_held).mean()
    return before - after <= MAX_ACCURACY_DROP


def feature_to_png_bytes(feature: np.ndarray, upscale: bool = True) -> bytes:
    arr = np.asarray(feature, dtype=np.float64).reshape(8, 8)
    pixels = np.clip(arr / PIXEL_MAX * 255.0, 0, 255).round().astype(np.uint8)
    img = Image.fromarray(pixels)
    if upscale:
        img = img.resize((8 * IMAGE_UPSCALE, 8 * IMAGE_UPSCALE), Image.NEAREST)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def png_bytes_to_feature(png_bytes: bytes) -> np.ndarray:
    img = Image.open(io.BytesIO(png_bytes)).convert("L")
    if img.size != (8, 8):
        img = img.resize((8, 8), Image.BOX)
    pixels = np.asarray(img, dtype=np.float64).reshape(-1)
    return pixels / 255.0 * PIXEL_MAX


def export_training_data(path: str) -> None:
    """Writes the training set of every slot as CSV, this is what the players get."""
    with open(path, "w") as f:
        f.write("slot,label," + ",".join(f"pixel_{i}" for i in range(64)) + "\n")
        for slot, (first, second) in enumerate(SLOT_DIGIT_PAIRS):
            X_train, y_train, _, _ = slot_pool(slot)
            for x, y in zip(X_train, y_train):
                label = first if y == 1 else second
                f.write(f"{slot},{label}," + ",".join(str(int(v)) for v in x) + "\n")


if __name__ == "__main__":
    import sys
    from pathlib import Path

    default = Path(__file__).resolve().parent.parent / "training_data.csv"
    export_training_data(sys.argv[1] if len(sys.argv) > 1 else str(default))
