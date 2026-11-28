import unittest

from cryptography.hazmat.primitives.asymmetric import ec
from share import (
    FIELD_PRIME,
    GENERATOR,
    GENERATOR_ORDER,
    add_points,
    combine_public_keys,
    derive_public_key,
    encode_point,
    encode_scalar,
    invert_point,
    multiply_point,
    parse_point,
    parse_scalar,
    reduce_scalar,
)


class Secp256k1Tests(unittest.TestCase):
    def test_generator_matches_readme_and_curve(self):
        self.assertEqual(
            (GENERATOR.x, GENERATOR.y),
            (
                0x79BE667EF9DCBBAC55A06295CE870B07029BFCDB2DCE28D959F2815B16F81798,
                0x483ADA7726A3C4655DA4FBFC0E1108A8FD17B448A68554199C47D08FFB10D4B8,
            ),
        )
        self.assertEqual(
            (GENERATOR.y * GENERATOR.y - GENERATOR.x**3 - 7) % FIELD_PRIME, 0
        )
        self.assertIsNone(multiply_point(GENERATOR, GENERATOR_ORDER))

    def test_generator_multiplication_agrees_with_cryptography(self):
        for scalar in (1, 2, 7, 0x123456789ABC, GENERATOR_ORDER - 1):
            expected = (
                ec.derive_private_key(scalar, ec.SECP256K1())
                .public_key()
                .public_numbers()
            )
            actual = multiply_point(GENERATOR, scalar)
            self.assertEqual((actual.x, actual.y), (expected.x, expected.y))
            self.assertEqual(actual, derive_public_key(scalar))

    def test_point_encoding_round_trip(self):
        for scalar in (1, 2, 42, GENERATOR_ORDER - 1):
            point = multiply_point(GENERATOR, scalar)
            encoded = encode_point(point)
            self.assertEqual(len(encoded), 33)
            self.assertEqual(parse_point(encoded), point)

    def test_group_operations(self):
        left = multiply_point(GENERATOR, 17)
        right = multiply_point(GENERATOR, 29)
        self.assertEqual(add_points(left, right), add_points(right, left))
        self.assertEqual(combine_public_keys(left, right), add_points(left, right))
        self.assertEqual(add_points(left, invert_point(left)), None)
        self.assertEqual(add_points(left, None), left)
        self.assertEqual(multiply_point(left, 0), None)
        self.assertEqual(multiply_point(left, GENERATOR_ORDER), None)

    def test_scalar_encoding_is_fixed_width_and_strict(self):
        value = 0x1234
        self.assertEqual(parse_scalar(encode_scalar(value)), value)
        self.assertEqual(reduce_scalar(-1), GENERATOR_ORDER - 1)
        for invalid in (
            b"",
            b"\x00" * 31,
            b"\x00" * 33,
            GENERATOR_ORDER.to_bytes(32, "big"),
        ):
            with self.assertRaises(ValueError):
                parse_scalar(invalid)
        with self.assertRaises(ValueError):
            encode_scalar(GENERATOR_ORDER)

    def test_invalid_points_are_rejected(self):
        for data in (
            b"",
            b"\x04" + b"\x00" * 64,
            b"\x02" + FIELD_PRIME.to_bytes(32, "big"),
        ):
            with self.assertRaises(ValueError):
                parse_point(data)
        with self.assertRaises(ValueError):
            encode_point(None)


if __name__ == "__main__":
    unittest.main()
