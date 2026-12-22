from pathlib import Path
import unittest
import json
import tempfile

import yaml

from warno_ag.cndf import decode
from warno_ag.game_paths import game_root
from warno_ag.game_resources import GameResources, ResourceSet
from warno_ag.strategic_map_contract import StrategicMapContract
from warno_ag.transaction_script import migrate_script


class RegionTests(unittest.TestCase):
    def setUp(self):
        path = Path(__file__).resolve().parents[1] / 'campaigns/kacha/profile.yaml'
        self.config = yaml.safe_load(path.read_text('utf8'))['strategic_map']

    def test_roundtrip(self):
        default = StrategicMapContract.from_config(self.config)
        self.assertEqual(default.battleground_region, 'Europe')
        self.assertEqual(default.as_dict(), self.config)
        for region in ('Europe', 'Caribbean'):
            config = dict(self.config, battleground_region=region)
            contract = StrategicMapContract.from_config(config)
            self.assertEqual(contract.battleground_region, region)
            self.assertEqual(StrategicMapContract.from_config(contract.as_dict()), contract)

    def test_reject_invalid_profile_and_raw_argument(self):
        for bad in ('Cuba', 'caribbean', '', None, 1, [], {}):
            with self.subTest(bad=bad):
                with self.assertRaisesRegex(ValueError, 'battleground_region'):
                    StrategicMapContract.from_config(dict(self.config, battleground_region=bad))
                with self.assertRaisesRegex(ValueError, 'battleground_region'):
                    migrate_script(b'', region=bad)
        del self.config['tactical_policy']
        with self.assertRaisesRegex(ValueError, 'terrain_pool'):
            StrategicMapContract.from_config(dict(self.config, fixed_battleground='Map',
                                                   battleground_region='Caribbean'))

    def test_replay_checks_scenario_and_terrain(self):
        from scripts.check_campaign_links import check_replay

        with tempfile.TemporaryDirectory() as folder:
            replay = Path(folder) / 'test.rpl3'
            report = dict(scenario='test', region='Caribbean')
            header = dict(StrategicMapId='other', Map='SM_PL_3x3_Alquizar_01',
                          Version='217301', ModList='test/1')

            def save():
                replay.write_bytes(b'header' + json.dumps(dict(game=header)).encode() + b'\x00')

            save()
            with self.assertRaisesRegex(ValueError, 'another strategic campaign'):
                check_replay(replay, report, Path(folder))
            header.update(StrategicMapId='test', Map='../invalid')
            save()
            with self.assertRaisesRegex(ValueError, 'Invalid tactical scenario'):
                check_replay(replay, report, Path(folder))

            game = game_root()
            name = 'SM_PL_3x3_Alquizar_01'
            if not any((game / 'Data/PC').rglob(name + '_Assets.dat')):
                self.skipTest('Alquizar tactical assets are not installed')
            header.update(Map=name)
            save()
            result = check_replay(replay, report, game)
            self.assertEqual(result['terrain'], '_3x3_Alquizar')
            self.assertTrue(result['caribbean'])
            with self.assertRaisesRegex(ValueError, 'disagrees'):
                check_replay(replay, dict(report, region='Europe'), game)

    def test_compare_to_installed_campaigns(self):
        game = game_root()
        template = 'CampagneStrat_Bruderkrieg'
        path = game / 'Data/PC/201602/Scenarios' / (template + '_Definition.dat')
        if not path.exists():
            self.skipTest('Legacy template is not installed')
        resources = GameResources(game)
        old = ResourceSet.archive(path)
        raw = old.read(old.scenario_path(template, 'GDScript'))

        def regions(data):
            graph = decode(data)[1]
            return [p['value']['value'] for obj in graph['objects']
                    if obj['class'] == 'TGDDescriptorSetBattlegroundRegion'
                    for p in obj['properties'] if p['property_name'] == 'RegionName']

        self.assertEqual(migrate_script(raw), migrate_script(raw, region='Europe'))
        for region, name in [('Europe', template), ('Caribbean', 'CampagneStrat_Invasion_of_Cuba')]:
            with self.subTest(region=region):
                if name not in resources.campaigns():
                    self.skipTest(name + ' not installed')
                native = resources.scenario(name, 'Definition')
                self.assertEqual(regions(native.read(native.scenario_path(name, 'GDScript'))), [region])
                self.assertEqual(regions(migrate_script(raw, region=region)), [region])
