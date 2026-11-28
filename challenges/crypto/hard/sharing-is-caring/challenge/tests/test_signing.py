import unittest

from share import (
    GENERATOR_ORDER,
    Block,
    Signature,
    add_points,
    combine_responses,
    combined_public_key,
    nonce_commitment,
    parse_signature,
    partial_response,
    public_key_share,
    serialize_signature,
    serialized_signature_is_valid,
    signing_challenge,
    verify_signature,
)


class SigningTests(unittest.TestCase):
    def setUp(self):
        self.block = Block(b"p" * 32, "team")
        self.secret_a = 0x12345
        self.secret_b = 0xABCDE
        self.nonce_a = 0x23456
        self.nonce_b = 0xBCDEF
        self.public_a = public_key_share(self.secret_a)
        self.public_b = public_key_share(self.secret_b)
        self.verification_key = combined_public_key(self.public_a, self.public_b)
        self.commitment = add_points(
            nonce_commitment(self.nonce_a), nonce_commitment(self.nonce_b)
        )

    def test_honest_two_party_signature_verifies(self):
        challenge = signing_challenge(
            self.verification_key, self.commitment, self.block
        )
        response_a = partial_response(self.secret_a, self.nonce_a, challenge)
        response_b = partial_response(self.secret_b, self.nonce_b, challenge)
        signature = combine_responses(challenge, response_a, response_b)
        self.assertTrue(verify_signature(self.verification_key, self.block, signature))
        self.assertTrue(
            serialized_signature_is_valid(self.verification_key, self.block, signature)
        )

    def test_signature_survives_serialization_round_trip(self):
        challenge = signing_challenge(
            self.verification_key, self.commitment, self.block
        )
        signature = combine_responses(
            challenge,
            partial_response(self.secret_a, self.nonce_a, challenge),
            partial_response(self.secret_b, self.nonce_b, challenge),
        )
        self.assertEqual(parse_signature(serialize_signature(signature)), signature)

    def test_changes_are_rejected(self):
        challenge = signing_challenge(
            self.verification_key, self.commitment, self.block
        )
        signature = combine_responses(
            challenge,
            partial_response(self.secret_a, self.nonce_a, challenge),
            partial_response(self.secret_b, self.nonce_b, challenge),
        )
        self.assertFalse(
            verify_signature(
                self.verification_key, Block(b"p" * 32, "other"), signature
            )
        )
        self.assertFalse(
            verify_signature(
                self.verification_key,
                self.block,
                Signature(challenge, (signature.z + 1) % GENERATOR_ORDER),
            )
        )

    def test_challenge_is_a_scalar(self):
        challenge = signing_challenge(
            self.verification_key, self.commitment, self.block
        )
        self.assertGreaterEqual(challenge, 0)
        self.assertLess(challenge, GENERATOR_ORDER)

    def test_invalid_inputs_are_rejected(self):
        with self.assertRaises(ValueError):
            nonce_commitment(0)
        with self.assertRaises(ValueError):
            partial_response(self.secret_a, self.nonce_a, GENERATOR_ORDER)
        with self.assertRaises(ValueError):
            combine_responses(0, -1, 0)
        with self.assertRaises(ValueError):
            parse_signature(b"bad")


if __name__ == "__main__":
    unittest.main()
