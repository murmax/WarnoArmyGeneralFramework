import struct
import unittest

import zstandard

from warno_ag.transaction_debug import extend_locations, locations


class DebugLocationsTests(unittest.TestCase):
    def setUp(self):
        self.row = b'Name;GameData:/Original.ndf;10;12\n'
        self.raw = struct.pack('<I', len(self.row)) + zstandard.ZstdCompressor().compress(self.row)
        self.old = [{'id': 0, 'class': 'Initial'}]
        self.new = self.old + [{'id': 1, 'class': 'Added'}]

    def test_append_and_preserve(self):
        self.assertEqual(self.raw, extend_locations(self.raw, self.old, self.old, 'a'))
        result = extend_locations(self.raw, self.old, self.new, 'agf.ndjson')
        self.assertEqual(locations(result, 2), [self.row, b';agf.ndjson;2;1\n'])

    def test_wrong_order(self):
        for new in ([], self.new[::-1], self.old + self.old):
            with self.assertRaises(ValueError):
                extend_locations(self.raw, self.old, new, 'a')

    def test_corruption(self):
        for raw in (b'', self.raw[:-1], self.raw + b'x', b'\0'*4 + self.raw[4:]):
            with self.assertRaises(ValueError):
                locations(raw, 1)
        with self.assertRaises(ValueError):
            locations(self.raw, 2)
