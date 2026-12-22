"""Synthetic archives: no locally installed game needed."""
from pathlib import Path
import tempfile
import unittest

from warno_ag.archives import pack_v3
from warno_ag.game_resources import GameResources


class ScenarioCatalogTests(unittest.TestCase):
    scenario = 'CampagneStrat_Example'

    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        (self.root / 'Maps/PC').mkdir(parents=True)
        self.modern = f'NDF/Scenarios/{self.scenario}/ScenarioInfo.txn'
        self.legacy = f'NDF/Scenarios/ScenarioInfo/{self.scenario}.ndfbin'

    def pack(self, rev, kind, contents):
        folder = self.root / 'Data/PC' / rev / 'Scenarios'
        folder.mkdir(parents=True, exist_ok=True)
        (folder / f'{self.scenario}_{kind}.dat').write_bytes(pack_v3(contents))

    def test_pre_transaction_layout(self):
        self.pack('201602', 'Definition', {self.legacy:b'old'})
        definition = GameResources(self.root).scenario(self.scenario, 'Definition')
        self.assertEqual(definition.scenario_path(self.scenario, 'ScenarioInfo'), self.legacy)

    def test_tropic_storm_standalone(self):
        self.pack('201602', 'Definition', {self.legacy:b'old'})
        self.pack('201602/210942', 'Definition', {self.modern:b'new'})
        self.pack('201602/210942', 'Assets', {'test.dic':b'text'})
        definition = GameResources(self.root).scenario(self.scenario, 'Definition')
        self.assertEqual(definition.scenario_path(self.scenario, 'ScenarioInfo'), self.modern)

    def test_merged_replaces_definition_but_preserves_locale(self):
        self.pack('210942', 'Definition', {self.modern:b'stale'})
        self.pack('212400/217301', 'Assets', {self.modern:b'current', 'test.dic':b'text'})
        game = GameResources(self.root)
        definition = game.scenario(self.scenario, 'Definition')
        self.assertEqual(definition.read(self.modern), b'current')
        self.assertNotIn('test.dic', definition.paths)
        self.assertEqual(game.scenario(self.scenario,'Assets').read('test.dic'), b'text')

    def test_missing_current_transaction_does_not_revive_old_graph(self):
        self.pack('201602', 'Definition', {self.legacy:b'old'})
        self.pack('212400/217301', 'Assets', {'test.dic':b'text'})
        with self.assertRaises(KeyError):
            GameResources(self.root).scenario(self.scenario, 'Definition')
