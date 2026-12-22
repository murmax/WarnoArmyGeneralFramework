"""Audit runtime links of an authored WARNO 217301 campaign on disk."""
import argparse
import json
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from warno_ag.campaign_identity import campaign_identity
from warno_ag.cndf import decode
from warno_ag.game_resources import ResourceSet
from warno_ag.map_registration import campaign_map_items


def check(root, compiled):
    name = campaign_identity(compiled)['scenario']
    source = ResourceSet.archive(root / 'Scenarios' / (name + '_Assets.dat'))
    path = f'NDF/Scenarios/{name}/GDScript.txn'
    raw = source.read(path)
    if raw != (root / 'Gen' / path).read_bytes():
        raise ValueError('Runtime script differs from campaign archive')
    _, graph = decode(raw)
    objects = graph['objects']
    ids = {row['guid'] for row in campaign_map_items(compiled)}

    def fields(i):
        return {p['property_name']: p['value'] for p in objects[i]['properties']}

    db, = (obj for obj in objects if obj['class'] == 'TCutsceneDescriptorDatabase')
    sounds = fields(db['id'])['CutsceneDescriptorList']['items']
    voiced = set()
    for ref in sounds:
        descriptor = fields(ref['object_id'])
        audio = fields(descriptor['DefaultSoundDescriptor']['object_id'])
        if not fields(audio['TheSoundStream']['object_id'])['FileName']['value']:
            raise ValueError('Empty sound stream')
        voiced.add(descriptor['Key']['value_hex'])
    from warno_ag.full_campaign import _trad_data
    maps = [_trad_data(p.read_bytes()) for p in (root / 'Gen/Localisation/Localisation/Core').glob('MAPS-*.dic')]
    if len(maps) != 8:
        raise ValueError('Missing campaign dictionaries')
    from warno_ag.registry_localisation import LANGUAGES
    local = []
    for language in LANGUAGES:
        rel = f'Localisation/{name}/Scripting/Localization-{language}.dic'
        data = source.read(rel)
        if data != (root / 'Gen' / rel).read_bytes():
            raise ValueError(f'Inconsistent scenario language {language}')
        local.append(_trad_data(data))
    count = dialogs = players = 0
    for obj in objects:
        i = obj['id']
        props = fields(i)
        if obj['class'] == 'TGDVariableCamp' and 'PlayerName' in props:
            key = bytes.fromhex(props['PlayerName']['value_hex'])
            if not all(values.get(key) for values in maps + local):
                raise ValueError(f'Unresolved player name {i}')
            players += 1
        if obj['class'].startswith('TGDTag'):
            if props['GameDesignAddonId']['value_hex'] not in ids:
                raise ValueError(f'Unregistered map item {i}')
            count += 1
        if 'TextComponentsToFill' in props:
            refs = props['TextComponentsToFill']['items']
            if not any(fields(r['object_id'])['LocalizedText']['value_hex'] in voiced for r in refs):
                raise ValueError(f'Unbound sound in dialog {i}')
            dialogs += 1
    return dict(scenario=name, objects=len(objects), tags=count, registered=len(ids),
                players=players, dialogs=dialogs, sound_keys=len(voiced))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('candidate', type=Path)
    parser.add_argument('compiled', type=Path)
    args = parser.parse_args()
    print(json.dumps(check(args.candidate, json.loads(args.compiled.read_bytes())), indent=2))
