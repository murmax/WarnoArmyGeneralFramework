"""Audit runtime links of an authored WARNO 217301 campaign on disk."""
import argparse
import json
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from warno_ag.campaign_identity import campaign_identity
from warno_ag.cndf import decode
from warno_ag.game_resources import GameResources, ResourceSet
from warno_ag.game_paths import game_root
from warno_ag.strategic_map_contract import DEFAULT_REGION, NAME, validate_battleground_region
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

    region = validate_battleground_region(
        compiled['adapter']['strategic_map'].get('battleground_region', DEFAULT_REGION))
    root_id, = (key for key, path in graph['exports'].items() if path == '$/GDScript/RootDescriptor')
    sequence = fields(root_id)['EffetMap']['object_id']
    actions = [item['object_id'] for item in fields(sequence)['SubActions']['items']]
    regions = [fields(i)['RegionName']['value'] for i in actions
               if objects[i]['class'] == 'TGDDescriptorSetBattlegroundRegion']
    if regions != [region]:
        raise ValueError(f'Expected one opening region {region}, found {regions}')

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
    return dict(scenario=name, region=region, objects=len(objects), tags=count, registered=len(ids),
                players=players, dialogs=dialogs, sound_keys=len(voiced))


def check_replay(path, report, game):
    """Resolve the actual tactical terrain from a WARNO 217301 battle replay."""
    with path.open('rb') as stream:
        header = stream.read(1024 * 1024)
    start = header.index(b'{"game"')
    match = json.JSONDecoder().raw_decode(header[start:].decode('utf8', 'replace'))[0]['game']
    if match.get('StrategicMapId') != report['scenario']:
        raise ValueError('Replay belongs to another strategic campaign')
    name = match['Map']
    if not NAME.fullmatch(name):
        raise ValueError('Invalid tactical scenario name')
    root = game / 'Data/PC'
    archive = ResourceSet.layers(root.rglob(name + '_Assets.dat'), root)
    info = decode(archive.read(f'NDF/Scenarios/{name}/ScenarioInfo.txn'))[1]
    props = {p['property_name']: p['value'].get('value') for p in info['objects'][0]['properties']}
    if props.get('Category') != 'Strategic_Battleground' or props.get('Name') != name:
        raise ValueError('Unexpected tactical scenario')
    terrain = props['RootDatapackName']
    assets = GameResources(game).map(terrain, 'Definition')
    graph = decode(assets.read(f'NDF/Maps/{terrain}/MapConstante.txn'))[1]
    caribbean = any(p['value'].get('value') == 'Caribbean' for obj in graph['objects']
                    if obj['class'] == 'TEugBString' for p in obj['properties'])
    if caribbean != (report['region'] == 'Caribbean'):
        raise ValueError(f"Replay terrain {terrain} disagrees with region {report['region']}")
    return dict(version=match['Version'], mods=match['ModList'], battle=name,
                terrain=terrain, caribbean=caribbean)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('candidate', type=Path)
    parser.add_argument('compiled', type=Path)
    parser.add_argument('--replay', type=Path)
    parser.add_argument('--game', type=Path)
    args = parser.parse_args()
    report = check(args.candidate, json.loads(args.compiled.read_bytes()))
    if args.replay:
        report['replay'] = check_replay(args.replay, report, args.game or game_root())
    print(json.dumps(report, indent=2))
