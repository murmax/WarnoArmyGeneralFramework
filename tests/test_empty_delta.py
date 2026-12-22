import struct
import unittest

from warno_ag.archives import dictionary_v3


class EmptyDeltaTests(unittest.TestCase):
    def test_exact_empty_root_only(self):
        empty = struct.pack('<IIB', 1, 0, 0)
        self.assertEqual(dictionary_v3(empty, 256), [])
        for bad in (empty[:-1], empty + b'\0', struct.pack('<IIB', 1, 9, 0)):
            with self.assertRaises(ValueError):
                dictionary_v3(bad, 256)
