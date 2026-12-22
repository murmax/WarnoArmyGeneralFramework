from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from scripts import prepare_game_template as extract
from warno_ag import game_paths


class GameCatalogTests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.game = Path(scratch.name)
        self.archive = self.game / 'Mods/ModData/base.zip'
        self.archive.parent.mkdir(parents=True)
        (self.game / 'WARNO.exe').touch()
        self.artifacts = self.game / 'artifacts'
        self.dest = self.artifacts / 'modgen-template'
        for change in (patch.object(game_paths, 'ROOT', self.game),
                       patch.object(extract, 'ARTIFACTS', self.artifacts),
                       patch.object(extract, 'DESTINATION', self.dest)):
            change.start()
            self.addCleanup(change.stop)

    def source(self, units):
        with zipfile.ZipFile(self.archive, 'w') as archive:
            for name in (*extract.REQUIRED, *units):
                archive.writestr(name, name)

    def test_new_build_keeps_original_paths_and_prefers_tactical_units(self):
        self.source(game_paths.UNIT_SOURCES)
        extract.prepare(self.game)
        self.assertEqual(game_paths.tactical_units().read_text(), game_paths.UNIT_SOURCES[0])

    def test_final_registration_precedes_compilation(self):
        from warno_ag.modgen import _ensure_authored_scenario_localisation
        root = self.game / 'WarnoAGFEditorBuild123'
        folder = root / 'GameData/Localisation'
        registry = folder / root.name / 'LocalisationDicos.ndf'
        registry.parent.mkdir(parents=True)
        registry.write_bytes(b'')
        scenario = 'CampagneStrat_AGF12345678'
        _ensure_authored_scenario_localisation(root, scenario)
        before = registry.read_bytes()
        _ensure_authored_scenario_localisation(root, scenario)
        self.assertEqual(registry.read_bytes(), before)
        self.assertEqual(before.count(scenario.encode()), 3)
        self.assertNotIn(b'RedLine1989', before)
        self.assertEqual(len(list((folder / scenario).rglob('*.csv'))), 3)

    def test_legacy_template(self):
        self.source(game_paths.UNIT_SOURCES[1:])
        extract.prepare(self.game)
        self.dest.rename(self.artifacts / 'modgen-201602-template')
        self.assertEqual(game_paths.tactical_units().name, 'UniteDescriptor.ndf')

    def test_missing_units_does_not_leave_partial_cache(self):
        self.source([])
        with self.assertRaisesRegex(ValueError, 'required ModGen catalogs'):
            extract.prepare(self.game)
        self.assertFalse(self.dest.exists())
