"""Materialize a validated authored intermediate for the 217301 loader."""
from pathlib import Path
import struct
import zipfile

import zstandard

from .archives import pack_v3
from .campaign_identity import campaign_identity
from .cndf import decode, encode_strings, rebuild_sections
from .game_resources import GameResources, ResourceSet
from .transaction_debug import locations
from .transaction_script import migrate_script
from .strategic_map_contract import DEFAULT_REGION

STOCK = 'CampagneStrat_Bruderkrieg'


def changed_sources(workspace, destination, old, new):
    # Copy only changed NDF sources, never the installed vanilla template.
    copied = []
    with zipfile.ZipFile(workspace / 'base.zip') as archive:
        for folder in ('CommonData', 'GameData'):
            for path in (workspace / folder).rglob('*'):
                if path.suffix.lower() not in ('.ndf', '.webm'):
                    continue
                relative = path.relative_to(workspace).as_posix()
                if relative in archive.NameToInfo and archive.getinfo(relative).file_size == path.stat().st_size:
                    if archive.read(relative) == path.read_bytes():
                        continue
                target = destination / relative
                target.parent.mkdir(exist_ok=True, parents=True)
                target.write_bytes(path.read_bytes().replace(old.encode(), new.encode()))
                copied.append(relative)
    return copied


def _runtime_script(txn, compiled):
    adapter = compiled['adapter']
    dynamic = adapter.get('registration') == 'dynamic' and adapter.get('strategic_map')
    if dynamic:
        from .authored_compaction import release_roots
        from .script_compaction import compact_script
        from .map_registration import campaign_map_items
        doc, original = decode(txn)
        ids = {r['guid'] for r in campaign_map_items(compiled)}
        # Keep the story root and sound database. The legacy compiler also
        # exports unused markers from the template map, invalid on a new map.
        roots = release_roots(original)[:2]
        for obj in original['objects']:
            if obj['class'].startswith('TGDTag'):
                words = {p['property_name']: p['value']['value'] for p in obj['properties']}
                key = struct.pack('>4i', *(words[f'GUID{i}'] for i in range(1, 5))).hex()
                if key in ids:
                    roots.append(obj['id'])
        from .cndf import encode_objects
        # A primary objective may retain the template's circular-zone marker.
        # Its influence condition already targets the campaign's own position.
        for obj in original['objects']:
            if obj['class'] != 'TGDDescriptorGereObjectif':
                continue
            props = {p['property_name']: p for p in obj['properties']}
            if 'Position' not in props or 'Condition' not in props:
                continue
            index = props['Position']['value']['object_id']
            if index not in roots and original['objects'][index]['class'].startswith('TGDTag'):
                test = original['objects'][props['Condition']['value']['object_id']]
                if test['class'] == 'TGDConditionPositionInInfluenceMap':
                    props['Position']['value'] = next(p['value'] for p in test['properties']
                                                      if p['property_name'] == 'Position')
        txn = rebuild_sections(doc, {'OBJE': encode_objects(original['objects'])})
        txn, _ = compact_script(txn, roots)
    region = (adapter.get('strategic_map') or {}).get('battleground_region', DEFAULT_REGION)
    txn = migrate_script(txn, region=region)
    doc, graph = decode(txn)
    if dynamic:
        for obj in graph['objects']:
            if obj['class'].startswith('TGDTag') and obj['properties'][0]['value']['value_hex'] not in ids:
                raise ValueError('Dangling campaign item in active script: ' + str(obj['id']))
    return rebuild_sections(doc, {'STRG': encode_strings([
        s.replace('GameData:/Map/Scenario/', 'GameData:/Scenario/') for s in graph['strings']])})


def scenario_assets(legacy, stock, compiled, native, gen):
    identity = campaign_identity(compiled)
    name = identity['scenario']
    map_name = compiled['adapter']['strategic_map']['map_name']
    assets = {}
    for kind in ('GDScript', 'MapConfiguration', 'ScenarioInfo', 'ScenarioLoader', 'TrophyDef'):
        dest = f'NDF/Scenarios/{name}/{kind}'
        src = f'NDF/Scenarios/{STOCK}/{kind}'
        if kind in ('ScenarioInfo', 'ScenarioLoader'):
            txn = (native / (kind + '.txn')).read_bytes()
            _, generated = decode(txn)
            if name not in generated['strings'] and name not in generated['translations']:
                raise ValueError('Wrong generated scenario ' + kind)
            if kind == 'ScenarioInfo':
                props = {p['property_name']: p['value'] for p in generated['objects'][0]['properties']}
                if props['GUID']['value_hex'] != identity['guid'] or props['RootDatapackName']['value'] != map_name:
                    raise ValueError('Generated scenario GUID or map mismatch')
            elif f'$/ClusterMap/{name}/Load' not in generated['exports'].values():
                raise ValueError('Missing generated Load export')
        else:
            txn = legacy.read(legacy.scenario_path(name, 'Trophy' if kind == 'TrophyDef' else kind))
            if kind == 'GDScript':
                txn = _runtime_script(txn, compiled)
        _, graph = decode(txn)
        count = len(graph['objects'])
        if kind == 'GDScript':
            # Authored graph IDs have no position in Eugen's original NDF.
            # Keep each exported symbol and identify its compiled object index.
            rows = ''.join(f"{graph['exports'].get(i, '').rsplit('/', 1)[-1]};ScenariosData:/{name}/Scripting/AGF.ndf;{i+1};1\n"
                           for i in range(count)).encode('utf-8')
        else:
            rows = b''.join(locations(stock.read(src + '.dbg'), count)).replace(STOCK.encode(), name.encode())
        debug = struct.pack('<I', len(rows)) + zstandard.ZstdCompressor().compress(rows)
        locations(debug, count)
        assets[dest + '.txn'] = txn
        assets[dest + '.dbg'] = debug
        assets[dest + '.txn.tag'] = (native / (kind + '.txn.tag')).read_bytes()
    # Stock 217301 overlays older campaign archives. The active loader
    # still consumes the original Localisation/<scenario> projection.
    for stem in ('TROPHIES', 'Scripting/Dialog', 'Scripting/Localization'):
        for lang in ('DEV', 'FR', 'GER', 'POL', 'RU', 'SC', 'SPA', 'US'):
            rel = f'Localisation/{name}/{stem}-{lang}.dic'
            assets[rel] = (gen / 'Localisation' / rel).read_bytes()
    return pack_v3(assets)


def materialize(candidate, game, compiled):
    sc = campaign_identity(compiled)['scenario']
    stock = GameResources(game).scenario(STOCK, 'Definition')
    scenarios = candidate / 'Scenarios'
    original = scenarios / (sc + '_Definition.dat')
    proof = candidate / 'AGF-authored.agf'
    target = scenarios / (sc + '_Assets.dat')
    if target.exists() or proof.exists():
        raise FileExistsError('Refusing to overwrite an existing scenario')
    from .scenario_generation import source_files, default_mod_parent
    import shutil
    files = source_files(compiled)
    folder = default_mod_parent().parent / 'Scenario'
    actual = {k: (folder/k).read_bytes() for k in files}
    if {k: v.replace(b'\r\n', b'\n') for k, v in actual.items()} != files:
        raise ValueError('Scenario source mismatch')
    (scenarios / (sc + '_ScenariosData.dat')).write_bytes(pack_v3(actual))
    details = scenarios / (sc + '_Details.dat')
    geography = {e.path: e.read() for e in ResourceSet.archive(details).entries}
    details.write_bytes(pack_v3({**geography, **actual}))
    native = Path(game) / 'Gen/NDF/Scenarios' / sc
    data = scenario_assets(ResourceSet.archive(original), stock, compiled, native, candidate / 'Gen')
    name = compiled['adapter']['strategic_map']['map_name']
    shutil.copytree(Path(game) / 'Gen/NDF/Maps' / name, candidate / 'Gen/NDF/Maps' / name)
    target.write_bytes(data)
    for entry in ResourceSet.archive(target).entries:
        out = candidate / 'Gen' / entry.path
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(entry.read())
        if entry.path.startswith('Localisation/') and not entry.path.endswith('-DEV.dic'):
            declared = candidate / 'Gen/DeclaredFiles.txt'
            uri = 'ZZ:/' + entry.path
            lines = declared.read_text(encoding='utf8').splitlines()
            if uri not in lines:
                declared.write_text('\n'.join(lines + [uri]) + '\n', encoding='utf8', newline='\n')
    original.rename(proof)
    return validate_transactions(candidate, game, compiled)


def validate_transactions(candidate, game, compiled):
    sc = campaign_identity(compiled)['scenario']
    stock = GameResources(game).scenario(STOCK, 'Definition')
    target = candidate / 'Scenarios' / (sc + '_Assets.dat')
    proof = ResourceSet.archive(candidate / 'AGF-authored.agf')
    from .scenario_generation import source_files
    sources = ResourceSet.archive(candidate / 'Scenarios' / (sc + '_ScenariosData.dat'))
    if {e.path: e.read().replace(b'\r\n', b'\n') for e in sources.entries} != source_files(compiled):
        raise ValueError('Wrong campaign NDF source set')
    native = candidate / 'Gen/NDF/Scenarios' / sc
    if target.read_bytes() != scenario_assets(proof, stock, compiled, native, candidate / 'Gen'):
        raise ValueError('Scenario transactions differ from the authored graph')
    if not (candidate / 'GameData/Generated/Gameplay/Unit/Strategic/Units.ndf').is_file():
        raise ValueError('Missing authored pawn source')
    destination = candidate
    packed = ResourceSet.archive(target)
    counts = {}
    for entry in packed.entries:
        if entry.read() != (candidate / 'Gen' / entry.path).read_bytes():
            raise ValueError('Scenario registration mismatch: ' + entry.path)
        if entry.path.endswith('.txn'):
            _, graph = decode(entry.read())
            count = len(graph['objects'])
            locations(packed.read(entry.path[:-4] + '.dbg'), count)
            decode(packed.read(entry.path + '.tag'))
            counts[entry.path] = count
    from .reserve_aa import RESERVE, verify_reserve_aa
    reserve = any(row['unit'] == RESERVE for row in compiled.get('custom_packs', []))
    if reserve and not (destination / 'Gen/NDF/GFX/Unit.txn').exists():
        raise ValueError('Missing reserve ZU-23-2 transaction')
    for txn in (destination / 'Gen/NDF').rglob('*.txn'):
        _, graph = decode(txn.read_bytes())
        if reserve and txn.name == 'Unit.txn':
            verify_reserve_aa(graph)
        count = len(graph['objects'])
        locations(txn.with_suffix('.dbg').read_bytes(), count)
        counts[txn.relative_to(destination).as_posix()] = count
    return {'object_counts': counts, 'runtime_verified': False}
