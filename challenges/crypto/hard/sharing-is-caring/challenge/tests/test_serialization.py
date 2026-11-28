import unittest

from share import (
    GENERATOR,
    Block,
    Signature,
    block_hash,
    challenge_hash,
    serialize_api_object,
    serialize_block,
    serialize_signature,
)
from share.secp256k1 import multiply_point


class SerializationTests(unittest.TestCase):
    def setUp(self):
        self.genesis = Block(bytes.fromhex("00" * 31 + "01"), "Playing CTF is fun!")
        self.ordinary = Block(block_hash(self.genesis), "WINNING_TEAM")
        self.key = multiply_point(GENERATOR, 7)
        self.nonce = multiply_point(GENERATOR, 11)

    def test_block_vector_is_length_delimited(self):
        expected = (
            b"SIC/BLOCK\x00\x01"
            + b"\x00\x00\x00\x20"
            + bytes.fromhex("00" * 31 + "01")
            + b"\x00\x00\x00\x13"
            + b"Playing CTF is fun!"
        )
        self.assertEqual(serialize_block(self.genesis), expected)
        self.assertEqual(
            block_hash(self.genesis).hex(),
            "1df86ed09ddbd305c7964a0e9e5ede038690bbce9a0c78ab57423251c66ebbc1",
        )

    def test_ordinary_block_vector(self):
        self.assertEqual(
            block_hash(self.ordinary).hex(),
            "277000c691a78404c017bb1c3d69240ed5c5a4a82d13dc4bbe206030ea9e6e04",
        )

    def test_challenge_vector(self):
        self.assertEqual(
            challenge_hash(self.key, self.nonce, self.ordinary),
            int("9b6b93404ab2cc618a49e5a0c6a5a1cc2ce0ac43604913167a6e08335bffdae7", 16),
        )

    def test_signature_is_fixed_width(self):
        signature = Signature(0x1234, 0x5678)
        self.assertEqual(
            serialize_signature(signature),
            b"SIC/SIGNATURE\x00\x01"
            + (0x1234).to_bytes(32, "big")
            + (0x5678).to_bytes(32, "big"),
        )

    def test_api_key_order_does_not_change_encoding(self):
        first = serialize_api_object({"z": 3, "a": "value", "nested": {"b": 2, "a": 1}})
        second = serialize_api_object(
            {"nested": {"a": 1, "b": 2}, "a": "value", "z": 3}
        )
        self.assertEqual(first, second)

    def test_payload_is_utf8_and_not_delimiter_based(self):
        values = ["a|b", "a\x00b", "  team  ", "12345", "équipe 🐍"]
        hashes = {block_hash(Block(b"x" * 32, value)) for value in values}
        self.assertEqual(len(values), len(hashes))
        self.assertEqual(Block(b"x" * 32, "équipe 🐍").payload, "équipe 🐍")

    def test_numeric_looking_payload_remains_a_string(self):
        block = Block(b"x" * 32, "00123")
        self.assertIn(b"00123", serialize_block(block))
        self.assertNotIn(b"{", serialize_block(block))

    def test_invalid_fields_are_rejected(self):
        with self.assertRaises(ValueError):
            Block(b"short", "team")
        with self.assertRaises(TypeError):
            Block(b"x" * 32, 123)
        with self.assertRaises(ValueError):
            Signature(-1, 0)
        with self.assertRaises(TypeError):
            serialize_api_object({"bytes": b"not JSON"})
        self.assertIn(str(1 << 80).encode(), serialize_api_object({"large": 1 << 80}))


if __name__ == "__main__":
    unittest.main()
