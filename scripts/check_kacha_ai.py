"""Read the actual 217301 transactions back, including the early AI reserve schedule."""
import argparse
from collections import Counter
import itertools
import json
import re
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


def aviation(package):
    source = package/'candidate/GameData/Generated/Gameplay/Unit/Strategic/Units.ndf'
    radii, planes = [], 0
    for block in source.read_text(encoding="utf-8").split("export Descriptor_Unit_AGF_")[1:]:
        if "FortifyAntiAir" in block or "AirDenyRadiusInAPCase" in block:
            assert "EOrderType/FortifyAntiAir" in block and "Role/AuxiliarySupport" in block
            radius = float(re.search(r"AirDenyRadiusInAPCase = ([0-9.]+)", block)[1])
            assert radius > 0
            radii.append(radius)
        if "Role/AirSupport" in block:
            assert "BattleSupportRadiusInAPCase = -1.0" in block
            assert "CanBeInitialTarget = False" in block
            planes += 1
    assert planes == 8 and len(radii) == 5, (planes, radii)
    return dict(air_support=planes, ground_aa_radii=sorted(radii))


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
    assert actual['aa_deploy_orders'] > 0
    print(json.dumps(dict(cuba=reference, kacha=actual, aviation=aviation(args.package),
                          ai_turn_gates_before_territory_checks=dates(kacha)), indent=2))
