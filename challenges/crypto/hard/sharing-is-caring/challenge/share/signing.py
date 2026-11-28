"""Generic two-party signing and verification primitives.

This module implements the challenge's distributed signing equations without
depending on any service, transport, or storage layer.  The two participants
contribute key shares and nonce shares; the resulting public signature is
verified using only the combined public key.
"""

from __future__ import annotations

from .secp256k1 import (
    GENERATOR,
    GENERATOR_ORDER,
    Point,
    add_points,
    derive_public_key,
    multiply_point,
)
from .serialization import (
    Block,
    Signature,
    challenge_hash,
    serialize_signature,
)


def public_key_share(secret: int) -> Point:
    """Derive one participant's public key share from its secret scalar."""

    return derive_public_key(secret)


def combined_public_key(public_key_a: Point, public_key_b: Point) -> Point:
    """Combine two public key shares into the verification key."""

    combined = add_points(public_key_a, public_key_b)
    if combined is None:
        raise ValueError("combined public key must not be the identity")
    return combined


def nonce_commitment(nonce: int) -> Point:
    """Create a public nonce commitment from a nonzero nonce scalar."""

    if not isinstance(nonce, int) or not 1 <= nonce < GENERATOR_ORDER:
        raise ValueError("nonce must be a nonzero canonical scalar")
    commitment = multiply_point(GENERATOR, nonce)
    if commitment is None:  # Defensive: impossible for a valid nonzero nonce.
        raise ValueError("nonce commitment must not be the identity")
    return commitment


def signing_challenge(
    verification_key: Point, combined_nonce: Point, block: Block
) -> int:
    """Calculate the scalar challenge for a block and combined nonce."""

    return challenge_hash(verification_key, combined_nonce, block)


def partial_response(secret: int, nonce: int, challenge: int) -> int:
    """Calculate one participant's response ``nonce + challenge * secret``."""

    if not isinstance(secret, int) or not 1 <= secret < GENERATOR_ORDER:
        raise ValueError("secret must be a nonzero canonical scalar")
    if not isinstance(nonce, int) or not 1 <= nonce < GENERATOR_ORDER:
        raise ValueError("nonce must be a nonzero canonical scalar")
    if not isinstance(challenge, int) or not 0 <= challenge < GENERATOR_ORDER:
        raise ValueError("challenge must be a canonical scalar")
    return (nonce + challenge * secret) % GENERATOR_ORDER


def combine_responses(challenge: int, response_a: int, response_b: int) -> Signature:
    """Combine two partial responses into a complete signature."""

    if not isinstance(challenge, int) or not 0 <= challenge < GENERATOR_ORDER:
        raise ValueError("challenge must be a canonical scalar")
    if not isinstance(response_a, int) or not 0 <= response_a < GENERATOR_ORDER:
        raise ValueError("response_a must be a canonical scalar")
    if not isinstance(response_b, int) or not 0 <= response_b < GENERATOR_ORDER:
        raise ValueError("response_b must be a canonical scalar")
    return Signature(challenge, (response_a + response_b) % GENERATOR_ORDER)


def verify_signature(
    verification_key: Point, block: Block, signature: Signature
) -> bool:
    """Verify a complete signature against a block and combined public key."""

    try:
        # R = g^z * X^(-c), expressed as additive elliptic-curve operations.
        response_point = multiply_point(GENERATOR, signature.z)
        key_correction = multiply_point(verification_key, -signature.c)
        combined_nonce = add_points(response_point, key_correction)
        if combined_nonce is None:
            return False
        return signing_challenge(verification_key, combined_nonce, block) == signature.c
    except (TypeError, ValueError):
        return False


def serialized_signature_is_valid(
    verification_key: Point, block: Block, signature: Signature
) -> bool:
    """Verify after exercising the canonical signature serializer.

    This small helper gives callers a convenient boundary for tests and
    protocol adapters while keeping serialization separate from verification.
    """

    # Signature is already canonical by construction; serializing here makes
    # accidental non-canonical transport implementations visible to tests.
    serialize_signature(signature)
    return verify_signature(verification_key, block, signature)
