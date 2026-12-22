from pathlib import Path
import tempfile
import unittest

from warno_ag.modconfig import scenario_config, validate_scenario_config
from warno_ag.reserve_aa import GROUND, GUID, RESERVE, restore_reserve_aa
from warno_ag.game_paths import game_root, tactical_units, template_root


class ModernRuntimeTests(unittest.TestCase):
    def test_properties_only(self):
        source = b'[Properties]\r\nName = Test\r\nID = 0\r\nDeckFormatVersion = 0\r\nModGenVersion = 217301\r\n'
        result = scenario_config(source, 'Campaign', local_mod_id=111)
        self.assertNotIn(b'[Config]', result)
        self.assertIn(b'DeckFormatVersion = 1', result)
        validate_scenario_config(result, 'Campaign', local_mod_id=111)
        with self.assertRaises(ValueError):
            scenario_config(result, 'Campaign', local_mod_id=222)
        with self.assertRaises(ValueError):
            scenario_config(source.replace(b'217301', b'217302'), 'Campaign')

    @unittest.skipUnless((template_root() / 'GameData/Generated/Gameplay/TacticalUnits.ndf').exists(),
                         'Prepared 217301 source template required')
    def test_reserve_unit_is_additive(self):
        with tempfile.TemporaryDirectory() as folder:
            template = tactical_units()
            dst = Path(folder) / template.relative_to(template_root())
            dst.parent.mkdir(parents=True)
            data = template.read_bytes()
            dst.write_bytes(data)
            self.assertFalse(restore_reserve_aa(folder, [{'unit': GROUND}]))
            self.assertTrue(restore_reserve_aa(folder, [{'unit': RESERVE}]))
            self.assertFalse(restore_reserve_aa(folder, [{'unit': RESERVE}]))
            final = dst.read_bytes()
            self.assertTrue(final.startswith(data))
            added = final[len(data):].decode()
            self.assertIn(GUID, added)
            self.assertIn('Capacite_reserviste', added)
            self.assertIn('Resource_CommandPoints, 25)', added)
            self.assertIn('Resource_Tickets, 2)', added)
