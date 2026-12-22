from collections import Counter
import unittest

from warno_ag.cndf import decode
from warno_ag.game_paths import game_root
from warno_ag.game_resources import ResourceSet
from warno_ag.transaction_script import TAGS, COMPARE, migrate_script
from warno_ag.transaction_debug import locations

SC = 'CampagneStrat_Bruderkrieg'
DATA = game_root() / 'Data/PC'
LEGACY = DATA / f'201602/Scenarios/{SC}_Definition.dat'
CURRENT = DATA / f'212400/217301/Scenarios/{SC}_Assets.dat'


def tags(graph):
    return Counter((obj['class'], obj['properties'][0]['value']['value_hex'])
                   for obj in graph['objects'] if obj['class'] in TAGS)


def conditions(graph):
    def field(obj, name):
        return next((p['value'] for p in obj['properties'] if p['property_name'] == name), {})
    for obj in graph['objects']:
        if obj['class'] == COMPARE:
            var = graph['objects'][field(obj, 'Variable')['object_id']]
            yield field(obj, 'OperatorType').get('value', 0), field(var, 'Value').get('value', 0)


@unittest.skipUnless(LEGACY.exists() and CURRENT.exists(), 'Installed 217301 required')
class ScriptMigrationTests(unittest.TestCase):
    def test_unvoiced_dialogs_receive_stock_silence(self):
        from warno_ag.cndf import encode_objects, rebuild_sections
        archive = ResourceSet.archive(LEGACY)
        doc, graph = decode(archive.read(archive.scenario_path(SC, 'GDScript')))
        def prop(obj, key):
            return next(p['value'] for p in obj['properties'] if p['property_name'] == key)

        db = next(obj for obj in graph['objects'] if obj['class'] == 'TCutsceneDescriptorDatabase')
        sounds = prop(db, 'CutsceneDescriptorList')
        sounds.update(items=[], length=0)
        raw = rebuild_sections(doc, {'OBJE': encode_objects(graph['objects'])})
        _, output = decode(migrate_script(raw))
        objs = output['objects']
        linked = prop(objs[db['id']], 'CutsceneDescriptorList')['items']
        descriptors = [objs[ref['object_id']] for ref in linked]
        keys = {prop(obj, 'Key')['value_hex'] for obj in descriptors}
        self.assertTrue(keys)
        self.assertEqual(len(keys), len(descriptors))
        for obj in objs:
            if obj['class'] != 'TGDDescriptorCutsceneDialog':
                continue
            texts = prop(obj, 'TextComponentsToFill')['items']
            self.assertTrue(any(prop(objs[t['object_id']], 'LocalizedText')['value_hex'] in keys
                                for t in texts))
        for desc in descriptors:
            sound = objs[prop(desc, 'DefaultSoundDescriptor')['object_id']]
            self.assertEqual(prop(sound, 'SoundSettings')['value'], '$/SoundSettings/Dialog_SoundSettings')
            stream = objs[prop(sound, 'TheSoundStream')['object_id']]
            self.assertEqual(prop(stream, 'FileName')['value'], 'GameData:/Assets/Sounds/Solo/silence_5s.ogg')

    def test_native_reference(self):
        old = ResourceSet.archive(LEGACY)
        new = ResourceSet.archive(CURRENT)
        script = migrate_script(old.read(old.scenario_path(SC, 'GDScript')))
        _, migrated = decode(script)
        name = new.scenario_path(SC, 'GDScript')
        _, native = decode(new.read(name))
        locations(new.read(name[:-4] + '.dbg'), len(native['objects']))
        def opening(graph):
            def get(index, key):
                obj = graph['objects'][index]
                return next(p['value'] for p in obj['properties'] if p['property_name'] == key)
            root, = (i for i, v in graph['exports'].items() if v == '$/GDScript/RootDescriptor')
            sequence = get(root, 'EffetMap')['object_id']
            refs = get(sequence, 'SubActions')['items']
            return [(graph['objects'][r['object_id']]['class'],
                     get(r['object_id'], 'RegionName')['value'] if i == 2 else None)
                    for i, r in enumerate(refs)]
        self.assertEqual(opening(native), opening(migrated))
        self.assertEqual(tags(native), tags(migrated))
        self.assertEqual(list(conditions(native)), list(conditions(migrated)))
