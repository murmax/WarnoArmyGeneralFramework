"""Run a two-peer model against Kacha's cooked choices. No socket/engine simulation."""
import argparse
import itertools
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from warno_ag.cndf import decode


def field(obj, name):
    return next(p['value'] for p in obj['properties'] if p['property_name'] == name)


def check(build):
    compiled = json.loads((build/'build/package/compiled/campaign.compiled.json').read_text(encoding='utf8'))
    script, = (build/'build/package/candidate/Gen').rglob('GDScript.txn')
    objects = decode(script.read_bytes())[1]['objects']

    def child(obj, key):
        return objects[field(obj, key)['object_id']]

    def children(obj, key):
        return [objects[item['object_id']] for item in field(obj, key)['items']]

    def spawns(obj):
        if obj['class'] == 'TGDDescriptorCreateUnitOnPosition':
            return [field(obj, 'TypeUnit')['value']]
        if obj['class'] in ('TGDDescriptorSequential', 'TGDDescriptorSimultaneous'):
            return [unit for sub in children(obj, 'SubActions') for unit in spawns(sub)]
        return []

    events = {e['id']: e for e in compiled['events'] if e['choices']}
    event = events['nato_seal_choice']
    expected = [['$/GFX/Pawn/' + c['effects'][0]['unit_export']] for c in event['choices']]
    found = []
    # The remote branch may be an AI fallback on the authoritative machine.
    # Do not infer the network protocol from the name of the condition.
    for obj in objects:
        if obj['class'] != 'TGDDescriptorIfThenElse':
            continue
        if child(obj, 'Condition')['class'] != 'TGDConditionCutSceneIsCampControllableByLocalPlayer':
            continue
        local = child(obj, 'EffetIfTrue')
        if local['class'] != 'TGDDescriptorSequential':
            continue
        steps = children(local, 'SubActions')
        if len(steps) != 2 or not steps[0]['class'].endswith('WithMultipleChoice'):
            continue
        branches = [spawns(child(steps[1], key)) for key in ('EffetIfTrue', 'EffetIfFalse')]
        if branches != expected:
            continue
        dialog, = children(steps[0], 'DialogList')
        assert child(dialog, 'SelectedButton') == child(child(steps[1], 'Condition'), 'Variable')
        remote = spawns(child(obj, 'EffetIfFalse'))
        found.append((branches, remote))
    branches, fallback = found[0]
    assert len(found) == 1 and fallback == expected[event.get('ai_choice', 0)]
    assert event['trigger']['turn'] == 2 and event['side'] == 'nato'
    # Negative control: local-only dispatch, with no network authority.
    split = [i for i in range(2) if branches[i] != fallback]
    # Positive control: the owner sends one choice, delivered twice and
    # replayed on reload. Both peers must deduplicate by event identity.
    runs = 0
    def accept(peer, sender, key, value):
        owner = int(events[key]['side'] != 'nato')
        if sender != owner or key in peer['decisions']:
            return
        peer['decisions'][key] = value
        if key == 'nato_seal_choice':
            peer['units'].extend(branches[value])

    for host, nato, pact, seal, air in itertools.product(range(2), repeat=5):
        votes = dict(nato_difficulty=nato, pact_difficulty=pact,
                     nato_seal_choice=seal, sov_air_choice=air)
        assert set(events) == set(votes)
        peers = [dict(decisions={}, units=[]) for _ in range(2)]
        for turn in range(1, 5):
            for key, e in events.items():
                if e['trigger'].get('turn') != turn:
                    continue
                owner = int(e['side'] != 'nato')
                for i in (host, 1-host):
                    accept(peers[i], 1-owner, key, 1-votes[key])
                    assert key not in peers[i]['decisions']
                    accept(peers[i], owner, key, votes[key])
                    accept(peers[i], owner, key, votes[key])
                peers = json.loads(json.dumps(peers))
                for peer in peers:
                    accept(peer, owner, key, 1-votes[key])
            assert peers[0] == peers[1]
        assert peers[host]['decisions'] == votes
        assert peers[host]['units'] == expected[seal]
        runs += 1
    return dict(authoritative_model_runs=runs, independent_dispatch_divergent_choices=split,
                remote_fallback=fallback, seal_branches=branches,
                caveat='No WARNO network, dialog acknowledgments or real saves simulated.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('build', type=Path)
    print(json.dumps(check(parser.parse_args().build), indent=2))
