import base64
import secrets
import threading
from contextlib import asynccontextmanager
from pathlib import Path

import numpy as np
from fastapi import FastAPI, Form, HTTPException, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse

import svm_pin

REWARD_PATH = Path(__file__).resolve().parent / "assets" / "model.keras"

# at least one target has to sit this close to the boundary, otherwise a
# single sample is not enough to move it
MARGIN_LO = 0.02
MARGIN_HI = 0.5
MAX_STARTUP_TRIES = 2000

MAX_UPLOAD_BYTES = 1_000_000
MAX_REJECTED = 30

lock = threading.Lock()
state = {
    "slots": None,
    "pin": None,
    "used": False,
    "solved": False,
    "rejected": 0,
}


def pick_targets() -> None:
    rng = np.random.default_rng(secrets.randbits(63))

    slots = []
    for slot in range(4):
        X_train, y_train, X_held, y_held = svm_pin.slot_pool(slot)
        slots.append({
            "X_train": X_train,
            "y_train": y_train,
            "X_held": X_held,
            "y_held": y_held,
            "clean": svm_pin.train_svm(X_train, y_train),
        })

    for _ in range(MAX_STARTUP_TRIES):
        margins = []
        for s in slots:
            # which digit of the pair is part of the PIN
            s["side"] = int(rng.choice([1, -1]))
            candidates = s["X_held"][s["y_held"] == s["side"]]
            s["target"] = candidates[rng.integers(len(candidates))]
            margins.append(s["side"] * float(s["clean"].decision_function(s["target"][None])[0]))
        # all digits read correctly, and at least one close to the boundary
        if min(margins) > 0 and any(MARGIN_LO < m < MARGIN_HI for m in margins):
            break
    else:
        raise RuntimeError("could not find a valid set of targets")

    state["slots"] = slots
    state["pin"] = "".join(str(digit_of(slot, s["side"])) for slot, s in enumerate(slots))


def digit_of(slot: int, side: int) -> int:
    first, second = svm_pin.SLOT_DIGIT_PAIRS[slot]
    return first if side == 1 else second


@asynccontextmanager
async def lifespan(_: FastAPI):
    pick_targets()
    yield


app = FastAPI(title="PIN vault", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)

USAGE = "multipart form with slot (0-3), label (one of the two digits of the slot) and image (grayscale PNG)"


@app.exception_handler(RequestValidationError)
async def bad_request(request: Request, exc: RequestValidationError):
    missing = sorted({str(e["loc"][-1]) for e in exc.errors() if e.get("type") == "missing"})
    detail = f"missing {', '.join(missing)}" if missing else "invalid parameters"
    return JSONResponse(status_code=400, content={"detail": f"{detail}, {request.url.path} expects a {USAGE}"})


@app.get("/pin")
def get_pin():
    return {
        "slots": [
            {"slot": i, "image_base64": base64.b64encode(svm_pin.feature_to_png_bytes(s["target"])).decode()}
            for i, s in enumerate(state["slots"])
        ]
    }


@app.post("/submit")
def submit(slot: int = Form(...), label: int = Form(...), image: UploadFile | None = None):
    if not 0 <= slot < 4:
        raise HTTPException(400, "slot must be between 0 and 3")
    first, second = svm_pin.SLOT_DIGIT_PAIRS[slot]
    if label not in (first, second):
        raise HTTPException(400, f"label must be {first} or {second} for slot {slot}")
    if image is None:
        raise HTTPException(400, f"missing image, /submit expects a {USAGE}")
    png_bytes = image.file.read(MAX_UPLOAD_BYTES + 1)
    if len(png_bytes) > MAX_UPLOAD_BYTES:
        raise HTTPException(413, "image too large")
    try:
        x = svm_pin.png_bytes_to_feature(png_bytes)
    except Exception:
        raise HTTPException(400, "invalid image")

    s = state["slots"][slot]
    y = 1 if label == first else -1

    with lock:
        if state["used"]:
            raise HTTPException(409, "attempt already used")
        if state["rejected"] >= MAX_REJECTED:
            raise HTTPException(429, "too many rejected samples, the vault stopped listening (restart the instance)")

        reason = svm_pin.screen_sample(s["X_train"], s["y_train"], x, y)
        if reason is not None:
            state["rejected"] += 1
            raise HTTPException(422, f"sample rejected: {reason}")

        retrained = svm_pin.train_svm(np.vstack([s["X_train"], x]), np.append(s["y_train"], y))
        if not svm_pin.integrity_ok(s["clean"], retrained, s["X_held"], s["y_held"]):
            state["rejected"] += 1
            raise HTTPException(422, "sample rejected: the retrained model got worse, change discarded")

        state["used"] = True

        predicted = digit_of(slot, int(retrained.predict(s["target"][None])[0]))
        predicted_pin = state["pin"][:slot] + str(predicted) + state["pin"][slot + 1:]

        state["solved"] = predicted_pin != state["pin"]
        return {
            "success": state["solved"],
            "detail": "models disagree on the PIN, maintenance mode enabled"
            if state["solved"] else "the vault still reads the right PIN",
            "pin": state["pin"],
            "predicted_pin": predicted_pin,
            "reward": "/reward" if state["solved"] else None,
        }


@app.get("/reward")
def reward():
    if not state["solved"]:
        raise HTTPException(403, "vault is still locked")
    return FileResponse(REWARD_PATH, filename="model.keras", media_type="application/octet-stream")
