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
    # Reinforcement members enter via CreateUnitOnPosition, never the initial
    # collectors. Check the actual destination group for every spawn alternative.
    # Event choices (including the SEAL landing) have individual groups.
    production = {b['unit_export']: [b['id']] for b in compiled['battalions']
                  if b['oob']['strategic']['battle_role'] != 'air_support'}
    for entry in compiled.get('production', {}).get('groups', []):
        for unit, export in zip(entry['battalions'], entry['unit_exports']):
            production[export] = [unit] if entry.get('member_ai') else sorted(entry['battalions'])
    for item in objects:
        if item['id'] not in live or item['class'] != 'TGDDescriptorCreateUnitOnPosition':
            continue
        name = _property(item, 'TypeUnit')['value'].rsplit('/', 1)[-1]
        if name in production:
            members = production[name]
            group = child(item, 'Group')['id']
            assert membership.setdefault(group, members) == members
            for member in members:
                grouped[member] = members
    # Resolve late arrivals against the actual destination handles in the cooked graph.
    links = compiled['campaign']['ai_policy'].get('attach_to', {})
    joined = {}
    air_links = {}
    air_names = {w['unit_export']: w['battalion'] for w in compiled['aviation']['wings']}
    air_groups = {}
    for item in objects:
        if item['id'] not in live or item['class'] != 'TGDDescriptorCreateUnitOnPosition':
            continue
        name = _property(item, 'TypeUnit')['value'].rsplit('/', 1)[-1]
        if name in air_names and any(p['property_name']=='Group' for p in item['properties']):
            air_groups[child(item, 'Group')['id']] = air_names[name]
    for item in objects:
        if item['class'] != 'TGDDescriptorAddUnitGroupListToUnitGroup' or item['id'] not in live:
            continue
        dest = child(item, 'GroupDestination')['id']
        entries = _property(item, 'ListGroupSource')['items']
        for entry in entries:
            src = entry['object_id']
            if src in air_groups:
                assert len(entries) == 2 and src == entries[1]['object_id']
                attached, = membership[entries[0]['object_id']]
                assert attached not in air_links
                air_links[attached] = air_groups[src]
            if src not in membership:
                continue
            follower, = membership[src]
            leader, = membership[dest]
            assert follower not in joined and follower != leader
            joined[follower] = leader
    assert joined == links, (joined, links)
    assert air_links == compiled['aviation'].get('mission_support', {})
    policy = compiled['campaign']['ai_policy']
    restricted = set(policy.get('regimental_attacks', []))
    proved = set()
    for mission in objects:
        if mission['id'] not in live or mission['class'] not in (
                'TGDDescriptorStrategicMoveAndAttack', 'TGDDescriptorStrategicDefend'):
            continue
        members = membership[child(mission, 'Group')['id']]
        side = sides[members[0]]
        closed = not policy.get('cooperate_by_side', {}).get(side, policy['cooperate'])
        if mission['class'] == 'TGDDescriptorStrategicMoveAndAttack':
            leaders = restricted.intersection(members)
            closed |= bool(leaders)
            proved.update(leaders)
        actual = next((p['value']['value'] for p in mission['properties']
                       if p['property_name']=='UseOnlyUnitInMissionToAttack'), False)
        assert actual == closed, (members, actual, closed)
    assert proved == restricted

    def parts(condition):
        if condition['class'] == 'TGDConditionAnd':
            return [objects[ref['object_id']] for ref in _property(condition, 'SousConditions')['items']]
        return [condition]

    def ownership(predicate, point, side):
        assert predicate['class'] == 'TGDConditionPositionInInfluenceMap'
        assert targets[paths[child(predicate, 'Position')['id']].split('/')[-1]] == point
        assert next((p['value']['value'] for p in predicate['properties']
                     if p['property_name'] == 'Alliance'), 0) == int(side == 'nato')

    # A retained waypoint must never take the place of *current* control
    # when releasing a regiment from city defence.
    for unit, phases in compiled['campaign']['ai_policy'].get('phase_orders', {}).items():
        for phase in phases:
            required = phase.get('require_control')
            if not required:
                continue
            count = 0
            for item in objects:
                if item['id'] not in live or item['class'] != 'TGDDescriptorIfThenElse':
                    continue
                predicates = parts(child(item, 'Condition'))
                if len(predicates) != len(required) or any(
                        p['class'] != 'TGDConditionPositionInInfluenceMap' for p in predicates):
                    continue
                action = child(item, 'EffetIfTrue')
                while action['class'] == 'TGDDescriptorIfThenElse':
                    action = child(action, 'EffetIfTrue')
                defending = phase['type'] == 'defend'
                if action['class'] != ('TGDDescriptorStrategicDefend' if defending else 'TGDDescriptorStrategicMoveAndAttack'):
                    continue
                group = child(action, 'Group')['id']
                if unit not in membership.get(group, []):
                    continue
                for pred, point in zip(predicates, required):
                    ownership(pred, point, sides[unit])
                last = _property(action, 'Position') if defending else _property(action, 'Positions')['items'][-1]
                assert targets[paths[last['object_id']].split('/')[-1]] == phase['target']
                fallback = child(item, 'EffetIfFalse')
                while fallback['class'] == 'TGDDescriptorIfThenElse':
                    fallback = child(fallback, 'EffetIfTrue')
                assert child(fallback, 'Group')['id'] == group
                end = (_property(fallback, 'Position') if fallback['class'] == 'TGDDescriptorStrategicDefend'
                       else _property(fallback, 'Positions')['items'][-1])
                fallback_target = {
                    'sov_kacha_territorial': 'kacha_crossroads',
                    'sov_880': 'kacha_crossroads',
                    'sov_888': 'kacha_crossroads',
                    'usmc_3_8': 'bakhchysarai',
                    'sov_91_1': 'sevastopol_north',
                    'sov_520_1': 'sevastopol_north',
                }[unit]
                assert targets[paths[end['object_id']].split('/')[-1]] == fallback_target
                count += 1
            assert count == compiled['campaign']['turns'] - phase['from_turn'] + 1, (unit, count)

    def validate_loss(held, lost, point, side):
        ownership(lost, point, 'pact' if side == 'nato' else 'nato')
        assert held['class'] == 'TGDConditionVariable'
        flag = child(held, 'Variable')
        assert _property(flag, 'Value')['value'] == 0
        op = child(held, 'Operator')
        assert next((p['value']['value'] for p in op['properties']
                     if p['property_name']=='OperatorType'), 0) == 0
        assert _property(child(op, 'Variable'), 'Value')['value'] == 1
        writer, = [o for o in objects if o['id'] in live and o['class'] == 'TGDDescriptorModifieVariableInteger'
                   and child(o, 'Variable1')['id'] == flag['id']]
        assert _property(writer, 'Value')['value'] == 1
        seq, = [o for o in objects if o['id'] in live and o['class'] == 'TGDDescriptorSequential'
                and any(x['object_id'] == writer['id'] for x in _property(o, 'SubActions')['items'])]
        wait, set_flag = _property(seq, 'SubActions')['items']
        assert set_flag['object_id'] == writer['id']
        ownership(child(objects[wait['object_id']], 'Condition'), point, side)

    report = {}
    for unit, orders in rules.items():
        labels = ['AGFW_Intercept_' + unit + '_' + rule['zone'] for rule in orders]
        selectors = [x for x in objects if x['id'] in live and x['class'] == 'TGDDescriptorIfThenElse'
                     and parts(child(x, 'Condition'))
                     and parts(child(x, 'Condition'))[0]['class'] == 'TGDConditionDetectUnitDansDetecteur'
                     and zone(parts(child(x, 'Condition'))[0]) == labels[0]]
        assert selectors, unit
        cases = 0
        for selector in selectors:
            group = None
            points = sorted({o['after_loss'] for o in orders if 'after_loss' in o})
            for bits in product([False, True], repeat=len(labels)+2*len(points)):
                seen = dict(zip(points, bits[len(labels):]))
                enemy = dict(zip(points, bits[len(labels)+len(points):]))
                active = [on and ('after_loss' not in rule or
                                  (seen[rule['after_loss']] and enemy[rule['after_loss']]))
                          for on, rule in zip(bits, orders)]
                current = selector
                selected = None
                for index, label in enumerate(labels):
                    condition, *extra = parts(child(current, 'Condition'))
                    if point := orders[index].get('after_loss'):
                        assert len(extra) == 2
                        if not any(bits):
                            validate_loss(*extra, point, sides[unit])
                    else:
                        assert not extra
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
                        assert membership[actual] == grouped[unit], (unit, actual)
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
        report[unit] = dict(selectors=len(selectors), cases=cases, members=grouped.get(unit),
                            possible_arrivals=sorted(m for m, lead in joined.items() if lead == unit),
                            priority=labels)
    return report


if __name__ == '__main__':
    print(json.dumps(check(Path(sys.argv[1])), indent=2))
