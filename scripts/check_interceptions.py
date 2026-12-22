"""Check Cuban-style interception predicates and priority chains in a packaged campaign."""
from pathlib import Path
import sys
import json
from itertools import product
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from warno_ag.cndf import decode
from warno_ag.game_resources import ResourceSet
from warno_ag.map_registration import campaign_map_items
from warno_ag.bruderkrieg import _property, _reachable_objects


def check(package):
    script, = (package/'candidate/Gen').rglob('GDScript.txn')
    compiled = json.loads((package/'compiled/campaign.compiled.json').read_bytes())
    graph = decode(script.read_bytes())[1]
    objects = graph['objects']
    live = _reachable_objects(graph, next(i for i, path in graph['exports'].items() if path == '$/GDScript/RootDescriptor'))
    paths = graph['exports']
    def child(x, key):
        return objects[_property(x, key)['object_id']]
    def zone(x):
        return paths[child(x, 'Detecteur')['id']].split('/')[-1]
    rules = compiled['campaign']['ai_policy']['interceptions']
    sides = {b['id']: b['side'] for b in compiled['battalions']}
    targets = {p['adapter_slot']['name']: p['id'] for p in compiled['map']['flags'] + compiled['map']['waypoints']}
    expected = {r['name']: r for r in campaign_map_items(compiled)
                if r['kind'] == 'detector' and r['name'].startswith('AGFW_Intercept_')}
    data = ResourceSet.archive(next((package/'candidate/Scenarios').glob('*_Details.dat')))
    for resource, coord in [('Items.sav', 'AxeT'), ('out/LevelDesign.ndfbin', 'Position')]:
        points = decode(data.read(resource))[1]['objects']
        found = set()
        for point in points:
            fields = {p['property_name']: p['value'] for p in point['properties']}
            if 'AddOn' not in fields or 'object_id' not in fields['AddOn']:
                continue
            addon = points[fields['AddOn']['object_id']]
            if addon['class'] != 'TGameDesignAddOn_CircularZone':
                continue
            name = _property(addon, 'Name')['value']
            if name not in expected:
                continue
            row = expected[name]
            assert name not in found
            found.add(name)
            assert _property(addon, 'RadiusGRU')['value'] == row['radius_gru']
            assert _property(addon, 'GUID')['value_hex'] == row['guid']
            assert all(abs(a-b) < .125 for a,b in zip(fields[coord]['value'], row['position']))
        assert found == set(expected)
    spawn_names = {d['adapter_slot']['name']: d['battalion'] for d in compiled['deployments']}
    membership = {}
    for item in objects:
        if item['class'] == 'TGDDescriptorAddUnitGroupListToUnitGroup' and item['id'] in live:
            names = [paths.get(e['object_id'], '').split('/')[-1]
                     for e in _property(item, 'ListGroupSource')['items']]
            if names and all(name in spawn_names for name in names):
                membership[child(item, 'GroupDestination')['id']] = sorted(spawn_names[name] for name in names)
    from warno_ag.bruderkrieg import _initial_operational_groups
    grouped = {d['battalion']: sorted(m['battalion'] for m in g['deployments'])
               for g in _initial_operational_groups(compiled) for d in g['deployments']}
    report = {}
    for unit, orders in rules.items():
        labels = ['AGFW_Intercept_' + unit + '_' + rule['zone'] for rule in orders]
        selectors = [x for x in objects if x['id'] in live and x['class'] == 'TGDDescriptorIfThenElse'
                     and child(x, 'Condition')['class'] == 'TGDConditionDetectUnitDansDetecteur'
                     and zone(child(x, 'Condition')) == labels[0]]
        assert selectors, unit
        cases = 0
        for selector in selectors:
            group = None
            for active in product([False, True], repeat=len(labels)):
                current = selector
                selected = None
                for index, label in enumerate(labels):
                    condition = child(current, 'Condition')
                    assert zone(condition) == label
                    tag = child(condition, 'Detecteur')
                    assert _property(tag, 'GameDesignAddonId')['value_hex'] == expected[label]['guid']
                    opponent = child(child(condition, 'Contrainte'), 'Camp')
                    assert paths[opponent['id']].split('/')[-1].lower() == ('nato' if sides[unit]=='pact' else 'pact')
                    compare = child(condition, 'ComparaisonNbUnits')
                    assert _property(compare, 'OperatorType')['value'] == 2
                    assert _property(child(compare, 'Variable'), 'Value')['value'] == 1
                    if active[index]:
                        action = child(current, 'EffetIfTrue')
                        assert action['class'] == 'TGDDescriptorStrategicMoveAndAttack'
                        destination, = _property(action, 'Positions')['items']
                        selected = targets[paths[destination['object_id']].split('/')[-1]]
                        actual = child(action, 'Group')['id']
                        if unit in grouped:
                            assert membership[actual] == grouped[unit]
                        if group is None:
                            group = actual
                        assert group == actual
                        break
                    current = child(current, 'EffetIfFalse')
                if not any(active):
                    assert current['class'] in ('TGDDescriptorStrategicDefend', 'TGDDescriptorStrategicMoveAndAttack',
                                                'TGDDescriptorIfThenElse')
                assert selected == next((r['target'] for r, found in zip(orders, active) if found), None)
                cases += 1
        report[unit] = dict(selectors=len(selectors), cases=cases, members=grouped.get(unit), priority=labels)
    return report


if __name__ == '__main__':
    print(json.dumps(check(Path(sys.argv[1])), indent=2))
