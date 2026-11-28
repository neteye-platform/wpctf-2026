import unittest

from share import WinnerLink, parse_winner_payload, winner_payload


class WinnerPayloadTests(unittest.TestCase):
    def test_payload_is_canonical_and_round_trips(self):
        link = WinnerLink(2026, "team, with spaces/☃")
        payload = winner_payload(link)
        self.assertEqual(payload, '{"winner":"team, with spaces/☃","year":2026}')
        self.assertEqual(parse_winner_payload(payload), link)

    def test_noncanonical_or_wrong_shapes_are_rejected(self):
        self.assertIsNone(parse_winner_payload('{"year":2026,"winner":"team"}'))
        self.assertIsNone(
            parse_winner_payload('{"winner":"team","year":2026,"extra":1}')
        )
        self.assertIsNone(parse_winner_payload('{"winner":1,"year":2026}'))


if __name__ == "__main__":
    unittest.main()
