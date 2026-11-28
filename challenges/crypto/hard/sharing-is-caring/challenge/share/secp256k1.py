"""Small, strict secp256k1 adapter used by all challenge services.

The values and encodings in this module are protocol contracts.  Scalars are
32-byte unsigned big-endian integers and points use compressed SEC1 encoding.
The point arithmetic is kept here because ``cryptography`` intentionally does
not expose public point addition through its high-level API.  Curve membership
and generator-derived public keys are validated with ``cryptography``.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final

from cryptography.hazmat.primitives.asymmetric import ec

FIELD_PRIME: Final[int] = (
    0xFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFEFFFFFC2F
)
GENERATOR_ORDER: Final[int] = (
    0xFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFEBAAEDCE6AF48A03BBFD25E8CD0364141
)
SCALAR_SIZE: Final[int] = 32
POINT_SIZE: Final[int] = 33


@dataclass(frozen=True, slots=True)
class Point:
    """An affine secp256k1 point; ``None`` represents the identity."""

    x: int
    y: int


identity: Final[None] = None
PointLike = Point | None

GENERATOR: Final[Point] = Point(
    0x79BE667EF9DCBBAC55A06295CE870B07029BFCDB2DCE28D959F2815B16F81798,
    0x483ADA7726A3C4655DA4FBFC0E1108A8FD17B448A68554199C47D08FFB10D4B8,
)


def is_identity(point: PointLike) -> bool:
    return point is None


def reduce_scalar(value: int) -> int:
    """Reduce an integer into the scalar field ``Z_p``."""

    if not isinstance(value, int):
        raise TypeError("scalar must be an integer")
    return value % GENERATOR_ORDER


def encode_scalar(value: int) -> bytes:
    """Encode a canonical scalar as exactly 32 big-endian bytes."""

    if not isinstance(value, int) or not 0 <= value < GENERATOR_ORDER:
        raise ValueError("scalar is outside the canonical range")
    return value.to_bytes(SCALAR_SIZE, "big")


def parse_scalar(data: bytes) -> int:
    """Parse a canonical 32-byte scalar."""

    if not isinstance(data, bytes) or len(data) != SCALAR_SIZE:
        raise ValueError("scalar must be exactly 32 bytes")
    value = int.from_bytes(data, "big")
    if value >= GENERATOR_ORDER:
        raise ValueError("scalar is outside the canonical range")
    return value


def _validate_point(point: Point) -> None:
    if not isinstance(point, Point):
        raise TypeError("point must be a Point or the identity")
    if not (0 <= point.x < FIELD_PRIME and 0 <= point.y < FIELD_PRIME):
        raise ValueError("point coordinates are outside the field")
    # Let cryptography perform the curve validation rather than duplicating
    # another curve definition in this package.
    ec.EllipticCurvePublicNumbers(point.x, point.y, ec.SECP256K1()).public_key()


def encode_point(point: PointLike) -> bytes:
    """Encode a non-identity point using canonical compressed SEC1 encoding."""

    if point is None:
        raise ValueError("the identity has no protocol point encoding")
    _validate_point(point)
    prefix = 0x03 if point.y & 1 else 0x02
    return bytes([prefix]) + point.x.to_bytes(32, "big")


def parse_point(data: bytes) -> Point:
    """Parse a compressed SEC1 point and reject non-canonical encodings."""

    if not isinstance(data, bytes) or len(data) != POINT_SIZE:
        raise ValueError("point must be exactly 33 bytes")
    if data[0] not in (2, 3):
        raise ValueError("only compressed SEC1 points are accepted")
    x = int.from_bytes(data[1:], "big")
    if x >= FIELD_PRIME:
        raise ValueError("point x-coordinate is outside the field")
    y_squared = (pow(x, 3, FIELD_PRIME) + 7) % FIELD_PRIME
    y = pow(y_squared, (FIELD_PRIME + 1) // 4, FIELD_PRIME)
    if (y * y) % FIELD_PRIME != y_squared:
        raise ValueError("point is not on secp256k1")
    if (y & 1) != (data[0] & 1):
        y = FIELD_PRIME - y
    point = Point(x, y)
    _validate_point(point)
    return point


def add_points(left: PointLike, right: PointLike) -> PointLike:
    """Add two secp256k1 points."""

    if left is None:
        return right
    if right is None:
        return left
    _validate_point(left)
    _validate_point(right)
    return _add_points_unchecked(left, right)


def _add_points_unchecked(left: Point, right: Point) -> PointLike:
    """Add already-validated finite points without repeating curve checks."""

    if left.x == right.x and (left.y + right.y) % FIELD_PRIME == 0:
        return None
    if left == right:
        if left.y == 0:
            return None
        slope = (3 * left.x * left.x) * pow(2 * left.y, -1, FIELD_PRIME)
    else:
        slope = (right.y - left.y) * pow(right.x - left.x, -1, FIELD_PRIME)
    slope %= FIELD_PRIME
    x = (slope * slope - left.x - right.x) % FIELD_PRIME
    y = (slope * (left.x - x) - left.y) % FIELD_PRIME
    return Point(x, y)


def combine_public_keys(left: Point, right: Point) -> Point:
    """Combine two non-identity public key shares into ``X_A + X_B``."""

    result = add_points(left, right)
    if result is None:
        raise ValueError("combined public key must not be the identity")
    return result


def invert_point(point: PointLike) -> PointLike:
    """Return the additive inverse of a point."""

    if point is None:
        return None
    _validate_point(point)
    return Point(point.x, (-point.y) % FIELD_PRIME)


def multiply_point(point: PointLike, scalar: int) -> PointLike:
    """Multiply a point by an integer using double-and-add."""

    if point is None:
        return None
    _validate_point(point)
    if not isinstance(scalar, int):
        raise TypeError("scalar must be an integer")
    if scalar < 0:
        return multiply_point(invert_point(point), -scalar)
    result: PointLike = None
    addend: Point = point
    while scalar:
        if scalar & 1:
            result = addend if result is None else _add_points_unchecked(result, addend)
        addend_result = _add_points_unchecked(addend, addend)
        if addend_result is None:
            break
        addend = addend_result
        scalar >>= 1
    return result


def derive_public_key(secret: int) -> Point:
    """Derive ``g^secret`` with cryptography's secp256k1 key implementation."""

    if not isinstance(secret, int) or not 1 <= secret < GENERATOR_ORDER:
        raise ValueError("secret must be a nonzero canonical scalar")
    public = ec.derive_private_key(secret, ec.SECP256K1()).public_key().public_numbers()
    point = Point(public.x, public.y)
    _validate_point(point)
    return point
