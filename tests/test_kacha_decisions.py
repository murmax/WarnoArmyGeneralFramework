import unittest
from pathlib import Path

import yaml

from warno_ag.choice_conditions import bind_requirements
from warno_ag.refresh_ai import battle_profile
from warno_ag.ai_control import mission_cooperates


class KachaDecisions(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        source = Path(__file__).resolve().parents[1] / 'campaigns/kacha'
        def load(name):
            return yaml.safe_load((source / (name + '.yaml')).read_text(encoding='utf8'))
        cls.production = load('production')
        cls.events = load('events')['events']
        cls.policy = load('campaign')['ai_policy']

    def test_decisions_resolve_before_ai_can_use_them(self):
        bind_requirements(self.production, self.events)
        for turn in (1, 2):
            row = dict(turn=turn, when=[dict(event='nato_difficulty', choice=1)])
            with self.assertRaises(ValueError):
                bind_requirements({'groups': [dict(ai_advance=row)]},
                                  [dict(id='nato_difficulty', choices=[0, 1], trigger=dict(turn=2))])

    def test_157_has_no_clones_or_early_player_cards(self):
        groups = [g for g in self.production['groups'] if g['division'] == 'sov_157']
        self.assertEqual([g['turn'] for g in groups], [9, 10, 11, 13])
        self.assertEqual([g['ai_advance']['turn'] for g in groups], [4, 6, 7, 8])
        units = [u for g in groups for u in g['battalions']]
        self.assertEqual(len(set(units)), 12)
        for g in groups:
            self.assertEqual({q['event']: q['choice'] for q in g['ai_advance']['when']},
                             {'nato_difficulty': 1, 'pact_difficulty': 0})

    def test_roles_and_aggression(self):
        self.assertEqual(self.policy['native_strategies'], dict(nato='attacker', pact='defender'))
        self.assertTrue(mission_cooperates({'campaign': {'ai_policy': self.policy}}, 'nato'))
        for turn in range(1, 21):
            self.assertEqual(battle_profile(self.policy, 'nato', turn), 4)
            self.assertEqual(battle_profile(self.policy, 'pact', turn), 4)
            self.assertEqual(battle_profile(self.policy, 'pact', turn, True), 0)
            self.assertTrue(mission_cooperates({'campaign': {'ai_policy': self.policy}}, 'pact'))
            self.assertEqual(battle_profile(self.policy, 'nato', turn, True), 0)

    def test_hawk_variants_deploy_after_approach(self):
        groups = [g for g in self.production['groups'] if g['id'].startswith('us_turn5')]
        self.assertEqual(len(groups), 3)
        for group in groups:
            unit, = [u for u in group['battalions'] if u.startswith('usmc_aa')]
            approach = group['member_ai'][unit]
            phase, = self.policy['phase_orders'][unit]
            self.assertEqual(approach['type'], 'move_to')
            self.assertEqual(phase, dict(from_turn=group['turn'] + 1, type='support',
                                         target=approach['target']))

    def test_interception_registration_is_stable_across_json_roundtrip(self):
        import json
        from warno_ag.map_registration import campaign_map_items
        rules = self.policy['interceptions']
        zones = [rule['zone'] for orders in rules.values() for rule in orders]
        sample = dict(campaign=dict(id='test', ai_policy=self.policy), deployments=[],
                      map=dict(flags=[dict(id=z, adapter_slot=dict(name=z), position=[0, 0],
                                           guid='0'*32) for z in zones],
                               runtime_positions=[], influence_sources=[], labels=[]))
        self.assertEqual(campaign_map_items(sample),
                         campaign_map_items(json.loads(json.dumps(sample, sort_keys=True))))
        self.assertEqual(len([r for r in campaign_map_items(sample) if r['kind']=='detector']), 6)

    def test_only_explicit_task_forces_share_missions(self):
        from warno_ag.bruderkrieg import _initial_operational_groups
        source = Path(__file__).resolve().parents[1] / 'campaigns/kacha/ai.yaml'
        ai = yaml.safe_load(source.read_text(encoding="utf8"))
        deployments = [dict(id=r['unit'], battalion=r['unit'][4:],
                            side='pact' if r['unit'].startswith('dep_sov_') else 'nato')
                       for r in ai['orders']]
        sample = dict(adapter=dict(ai_mission_version=6), ai=ai, deployments=deployments)
        teams = {g['order']['task_force']: sorted(m['battalion'] for m in g['deployments'])
                 for g in _initial_operational_groups(sample) if len(g['deployments']) > 1}
        self.assertEqual(teams, dict(belbek_group=['sov_881','sov_888'],
                                     sevastopol_reserve=['sov_113','sov_1613','sov_sev_guard_1']))
        for order in ai['orders']:
            order.pop('task_force', None)
        self.assertEqual(len(_initial_operational_groups(sample)), len(deployments))

    def test_southern_approach_is_screened_by_armour(self):
        import math
        source = Path(__file__).resolve().parents[1] / 'campaigns/kacha'
        row = yaml.safe_load((source/'deployments.yaml').read_text(encoding="utf8"))
        positions = {d['battalion']: d['position'] for d in row['deployments']}
        event = next(e for e in self.events if e['id']=='nato_seal_choice')
        landing = event['choices'][1]['effects'][0]['position']
        armour, aa = positions['sov_113'], positions['sov_60_pvo']
        self.assertLess(math.dist(landing, armour), math.dist(landing, aa))
        self.assertLess(math.dist(armour, aa), 2 * 13000)
