from pathlib import Path
import tempfile
import unittest

from warno_ag.archives import pack_v3
from warno_ag.current_campaign import _maps_index


class MapsIndexTests(unittest.TestCase):
    def test_partial_language_overlay_and_payload_integrity(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            old = root / '193438/ZZ_1.dat'
            old.parent.mkdir()
            old.write_bytes(pack_v3({'AllPlatforms/Localisation/US/Localisation/Core/MAPS.dic': b'us',
                                     'AllPlatforms/Localisation/RU/Localisation/Core/MAPS.dic': b'ru'}))
            new = root / '212400/217301/ZZ_2.dat'
            new.parent.mkdir(parents=True)
            new.write_bytes(pack_v3({'Localisation/Localisation/Core/MAPS-US.dic': b'latest'}))
            index = _maps_index(root)
            self.assertEqual(index['US'].read(), b'latest')
            self.assertEqual(index['RU'].read(), b'ru')
            with new.open('r+b') as data:
                data.seek(index['US'].offset)
                data.write(b'x')
            with self.assertRaisesRegex(ValueError, 'checksum'):
                index['US'].read()
