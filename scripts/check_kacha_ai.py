"""Read the actual 217301 transactions back, including the early AI reserve schedule."""
import argparse
from collections import Counter
import itertools
import json
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from warno_ag.cndf import decode
from warno_ag.game_resources import ResourceSet


def values(obj):
    return {p['property_name']: p['value'] for p in obj['properties']}


def profile(graph):
    objects, exports = graph['objects'], graph['exports']
    roles, attacks = {}, Counter()
    for obj in objects:
        row = values(obj)
        if obj['class'] == 'TGDDescriptorIAStrategicScripted':
            side = exports[row['Camp']['object_id']].split('/')[-1].lower()
            roles[side] = row['Strategy']['value']
        if obj['class'] == 'TGDDescriptorStrategicMoveAndAttack':
            attacks[row.get('StartBattleDescriptorType', {}).get('value', 0)] += 1
    return dict(roles=roles, attack_templates=dict(attacks),
                aa_deploy_orders=sum(o['class'] == 'TGDDescriptorLaunchFortifyAntiAir' for o in objects))


def aviation(package, game):
    import zipfile
    with zipfile.ZipFile(game/'Mods/ModData/base.zip') as archive:
        tactical = archive.read('GameData/Generated/Gameplay/TacticalUnits.ndf').decode()
        combat = archive.read('GameData/Gameplay/Constantes/Strategic/AutoresolveConstantes.ndf').decode()
    check = combat.split('private NoAAAdvantage is', 1)[1].split('TagToCheckAgainst =', 1)[1].split(']', 1)[0]
    tags = ('Canon_AA', 'Canon_AA_Standard')
    assert all("'" + tag + "'" in check for tag in tags)
    weapons = {}
    compiled = json.loads((package/'compiled/campaign.compiled.json').read_bytes())
    graph = decode((package/'candidate/Gen/NDF/GFX/Pawn.txn').read_bytes())[1]
    ids = {path: i for i, path in graph['exports'].items()}
    objects = graph['objects']
    wings = {row['battalion'] for row in compiled['aviation']['wings']}
    # Verify the exported script, not only the pre-export definition.
    script, = (package/'candidate/Gen').rglob('GDScript.txn')
    spawns = [values(o) for o in decode(script.read_bytes())[1]['objects']
              if o['class'] == 'TGDDescriptorCreateUnitOnPosition']
    free = []
    for wing in compiled['aviation']['wings']:
        spawn, = [s for s in spawns if s['TypeUnit']['value'] == '$/GFX/Pawn/' + wing['unit_export']]
        grouped = ('Group' in spawn)
        if wing.get('loss_budget') or not compiled['aviation'].get('free_wings'):
            assert grouped, wing
        elif 'withdraw_turn' not in wing or compiled['aviation'].get('withdrawal_version') == 2:
            assert not grouped, wing
            free.append(wing['battalion'])
    planes, batteries = {}, {}
    for unit in compiled['battalions']:
        key = unit['id']
        pawn = objects[ids['$/GFX/Pawn/' + unit['unit_export']]]
        modules = [objects[x['object_id']] for x in values(pawn)['ModulesDescriptors']['items']
                   if 'object_id' in x]
        def module(kind):
            obj, = [m for m in modules if m['class'] == kind]
            return values(obj)
        battle = module('TStrategicBattleModuleDescriptor')
        strategy = unit['oob']['strategic']
        support = strategy.get('support', {})
        if compiled['campaign'].get('victory', {}).get('nato_elimination_from_turn'):
            pawn_tags = {v['value'] for v in module('TTagsModuleDescriptor')['TagSet']['items']}
            expected = unit['side'] == 'nato' and strategy['type'] != 'airplane'
            assert ('AGF_LandingForce' in pawn_tags) == expected, key
        role = battle.get('BattleRole', {}).get('value', 0)
        assert 'AirDenyRadiusInAPCase' not in battle, key
        if key in wings:
            assert role == 2 and battle['BattleSupportRadiusInAPCase']['value'] == -1
            assert not battle.get('CanBeInitialTarget', {}).get('value', False)
            assert any(m['class'] == 'TStrategicAerialModuleDescriptor' for m in modules)
            planes[key] = strategy['aircraft_role']
        if support.get('kind') == 'direct_aa':
            assert role == 1
            orders = module('TOrderableModuleDescriptor')['UnlockableOrders']['items']
            assert [v['value'] for v in orders] == [23]
            assert 'AntiAir' not in {v['value'] for v in module('TTagsModuleDescriptor')['TagSet']['items']}
            radius = battle['BattleSupportRadiusInAPCase']['value']
            assert radius == support['radius_ap']
            batteries[key] = radius
            units = {pack['signature']['unit'].split('/')[-1] for c in unit['oob']['companies']
                     for platoon in c['platoons'] for pack in platoon['packs'] if pack['count'] > 0}
            weapons[key] = []
            for name in sorted(units):
                start = tactical.index(name + " is TEntityDescriptor")
                end = tactical.find("Descriptor_Unit_", start + len(name))
                if all('"' + tag + '"' in tactical[start:end] for tag in tags):
                    weapons[key].append(name)
            assert weapons[key], key
    assert len(planes) == len(wings) == 8 and len(batteries) == 5
    return dict(air_support=planes, free_wings=free, configured_aa_radii=batteries, autoresolve_aa=weapons)


def elimination(graph, package):
    """Check the migrated turn operands and the map tags that actually shipped."""
    compiled = json.loads((package/'compiled/campaign.compiled.json').read_bytes())
    policy = compiled['campaign']['victory']
    if not (start := policy.get('nato_elimination_from_turn')):
        return None
    objects, paths = graph['objects'], graph['exports']
    def child(obj, key):
        return objects[values(obj)[key]['object_id']]
    def parts(obj):
        return [objects[x['object_id']] for x in values(obj)['SousConditions']['items']]
    def operand(obj):
        op = child(obj, 'Operator')
        assert values(op).get('OperatorType', {}).get('value', 0) == 0
        return values(child(op, 'Variable'))['Value']['value']
    tag = '$/GDScript/GdItems/CircularZones/AGFW_LandingForce'
    empty, = [o for o in objects if o['class'] == 'TGDConditionDetectUnitDansDetecteur'
              and paths.get(child(o, 'Detecteur')['id']) == tag]
    assert values(child(empty, 'Contrainte'))['Tag']['value'] == 'AGF_LandingForce'
    op = child(empty, 'ComparaisonNbUnits')
    assert values(op).get('OperatorType', {}).get('value', 0) == 0
    assert values(child(op, 'Variable')).get('Value', {}).get('value', 0) == 0
    gate, = [o for o in objects if o['class'] == 'TGDConditionAnd' and empty in parts(o)]
    dates, side, *points, _ = parts(gate)
    assert paths[child(side, 'Camp')['id']].split('/')[-1].lower() == 'nato'
    turns = [operand(date) for date in parts(dates)]
    assert turns == list(range(start, compiled['campaign']['turns']))
    assert all(not values(x).get('Alliance', {}).get('value') for x in points)
    names = {p['adapter_slot']['name']: p['id']
             for p in compiled['map']['flags'] + compiled['map']['runtime_positions']}
    held = [names[paths[child(x, 'Position')['id']].split('/')[-1]] for x in points]
    assert held == ['kacha_beach', 'landing_pier', 'belbek_forward']
    return dict(turns=turns, pact_holds=held, remaining_landing_units=0)


def dates(graph):
    objs, paths = graph['objects'], graph['exports']
    def ref(obj, key):
        return objs[values(obj)[key]['object_id']]
    def parts(obj):
        return [objs[r['object_id']] for r in values(obj)['SousConditions']['items']]
    def test(obj, state):
        cls = obj['class']
        if cls == 'TGDConditionAnd':
            return all(test(q, state) for q in parts(obj))
        if cls == 'TGDConditionOr':
            return any(test(q, state) for q in parts(obj))
        if cls == 'TGDConditionStrategicIsPlayerTurn':
            return paths[ref(obj, 'Camp')['id']].split('/')[-1].lower() == state['side']
        if cls != 'TGDConditionVariable':
            raise ValueError(cls)
        name = paths[ref(obj, 'Variable')['id']].split('/')[-1]
        op = ref(obj, 'Operator')
        assert values(op).get('OperatorType', {}).get('value', 0) == 0
        return state[name] == values(ref(op, 'Variable'))['Value']['value']
    gates = []
    for obj in objs:
        if obj['class'] != 'TGDDescriptorSequential':
            continue
        row = values(obj)
        seq = row['SubActions']['items']
        if len(seq) != 2 or objs[seq[0]['object_id']]['class'] != 'TGDDescriptorWaitCondition':
            continue
        gate = ref(objs[seq[0]['object_id']], 'Condition')
        if gate['class'] == 'TGDConditionOr' and [p['class'] for p in parts(gate)] == ['TGDConditionAnd']*2:
            assert row['NbExecutions']['value'] == 1
            gates.append(gate)
    assert len(gates) == 4, len(gates)
    result = {}
    for nato, pact, side in itertools.product((0, 1), (0, 1), ('nato', 'pact')):
        state = dict(nato_difficulty=nato, pact_difficulty=pact, side=side)
        due = sorted(next((t for t in range(1, 21) if test(g, dict(state, Tour_Actuel=t))), 0)
                     for g in gates)
        expected = [4, 6, 7, 8] if (nato, pact) == (1, 0) else [9, 10, 11, 13]
        assert due == (expected if side == 'pact' else [0]*4), (state, due)
        if side == 'pact':
            result[f'nato{nato}_pact{pact}'] = due
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('package', type=Path)
    parser.add_argument('--game', type=Path, required=True)
    args = parser.parse_args()
    root = args.game/'Data/PC'
    name = 'CampagneStrat_Invasion_of_Cuba'
    stock = ResourceSet.layers(root.rglob(name + '_Assets.dat'), root)
    cuba = decode(stock.read(f'NDF/Scenarios/{name}/GDScript.txn'))[1]
    script, = (args.package/'candidate/Gen').rglob('GDScript.txn')
    kacha = decode(script.read_bytes())[1]
    reference, actual = profile(cuba), profile(kacha)
    assert reference['roles'] == actual['roles'] == {'nato': 1, 'pact': 2}
    assert actual['aa_deploy_orders'] == 0 and reference['aa_deploy_orders'] > 0
    print(json.dumps(dict(cuba=reference, kacha=actual, aviation=aviation(args.package, args.game),
                          elimination=elimination(kacha, args.package),
                          ai_turn_gates_before_territory_checks=dates(kacha)), indent=2))
