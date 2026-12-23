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
        cls.aviation = load('aviation')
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
            self.assertEqual(battle_profile(self.policy, 'nato', turn), 7 if turn <= 2 else 0)
            self.assertEqual(battle_profile(self.policy, 'pact', turn), 4)
            self.assertEqual(battle_profile(self.policy, 'pact', turn, True), 0)
            self.assertTrue(mission_cooperates({'campaign': {'ai_policy': self.policy}}, 'pact'))
            self.assertEqual(battle_profile(self.policy, 'nato', turn, True), 0)

    def test_beach_and_assault_have_different_responsibilities(self):
        source = Path(__file__).resolve().parents[1] / 'campaigns/kacha'
        orders = yaml.safe_load((source/'ai.yaml').read_text(encoding='utf8'))['orders']
        guards = {'usmc_1st_landing','usmc_beachhead_guard'}
        self.assertEqual({o['unit'][4:] for o in orders if o['type']=='defend'
                          and o['target']=='kacha_beach'}, guards)
        phases = self.policy['phase_orders']
        self.assertFalse(guards.intersection(phases))
        responders = set(self.policy['recapture_units']['nato'])
        self.assertEqual(responders - guards, {'usmc_1_8'})
        for member in responders - guards:
            self.assertEqual(self.policy['interceptions'][member][0]['zone'], 'kacha_beach')
        for member in ('usmc_armor_hard_pact','usmc_tank_reserve_hard_pact','us_m1a1_hard_pact'):
            self.assertNotIn(member, responders)
            leader = self.policy['attach_to'][member]
            self.assertEqual(leader in responders, member == 'usmc_tank_reserve_hard_pact')
            self.assertEqual(phases[leader][-1]['target'], 'sevastopol')
        self.assertFalse(any('aa' in member for member in responders))

    def test_regimental_groups_and_relief(self):
        links = self.policy['attach_to']
        for regiment in ('91', '520'):
            for suffix in ('2', 'tank'):
                self.assertEqual(links['sov_' + regiment + '_' + suffix], 'sov_' + regiment + '_1')
        self.assertEqual(links['usmc_2_8'], 'usmc_1_8')
        self.assertEqual(links['usmc_engineers_2'], 'usmc_3_8')
        self.assertEqual(links['usmc_engineers'], 'usmc_reserve')
        self.assertEqual(links['sov_odessa_airassault_2'], 'sov_odessa_airassault_1')
        rules = self.policy['interceptions']['usmc_1_8']
        self.assertTrue(all(r['after_loss']=='bakhchysarai' for r in rules))
        self.assertEqual(self.policy['phase_orders']['usmc_3_8'][-1]['target'], 'bakhchysarai')
        for suffix in ('', '_hard_nato', '_hard_pact'):
            support = ['us_2md_hq'+suffix, 'usmc_supply'+suffix]
            self.assertEqual(len({self.policy['phase_orders'][k][-1]['target'] for k in support}), 2)
        for commander, support in [('usmc_reserve', ['us_6_hq','usmc_artillery']),
                                   ('usmc_1_8', ['us_8_hq','usmc_artillery_2']),
                                   ('sov_91_1', ['sov_157_art1']),
                                   ('sov_520_1', ['sov_157_art2'])]:
            # On the beach the Soviet regiments need neighbouring battalions
            # to start a battle. They still march with their own guns.
            side = 'pact' if commander.startswith('sov_') else 'nato'
            self.assertEqual(mission_cooperates({'campaign': {'ai_policy': self.policy}},
                                                side, [commander]), side == 'pact')
            for member in support:
                self.assertEqual(links[member], commander)

    def test_crossroads_releases_only_after_securing_the_road(self):
        for member, turn in [('sov_kacha_territorial', 11), ('sov_880', 11), ('sov_888', 12)]:
            phase, = self.policy['phase_orders'][member]
            self.assertEqual(phase, dict(from_turn=turn, type='counterattack',
                target='kacha_beach', require_control=['sevastopol', 'belbek', 'kacha_crossroads']))

    def test_air_missions_follow_the_parent_regiment(self):
        links = self.policy['attach_to']
        assigned = self.aviation['mission_support']
        self.assertEqual({name: links[member] for member, name in assigned.items()}, {
            'us_f14': 'usmc_reserve',
            'us_av8b': 'usmc_1_8',
            'sov_mig29': 'sov_91_1',
        })
        departing = {wing['battalion'] for wing in self.aviation['wings']
                     if wing.get('withdraw_turn') == 15}
        self.assertEqual(departing, {'us_f14', 'us_sead'})
        self.assertNotIn('us_av8b', departing)

    def test_direct_aa_preserves_legacy_mode(self):
        import uuid
        from warno_ag.pawn import authored_pawn
        support = dict(kind='direct_aa', radius_ap=6.6)
        strategy = dict(type='mechanized', battle_role='auxiliary_support',
                        visual='soviet_armor', support=support)
        row = dict(id='test', strategic=strategy, unit_export='unit', name_token='t',
                   coalition='PACT', country='SOV', deck_id='deck',
                   state=dict(fatigue=0, action_points=dict(initial=12, recovery=12)))
        def render():
            return authored_pawn(row, uuid.NAMESPACE_URL)[0]
        direct = render()
        self.assertIn('Texture_STRATEGIC_AA', direct)
        self.assertIn('BattleSupportRadiusInAPCase = 6.6', direct)
        self.assertNotIn('AirDenyRadiusInAPCase', direct)
        self.assertNotIn('AntiAir', direct)
        strategy['battle_role'] = 'fighter'
        with self.assertRaises(ValueError):
            render()
        strategy['battle_role'] = 'auxiliary_support'
        support['kind'] = 'air_defence'
        intercept = render()
        self.assertIn('FortifyAntiAir', intercept)
        self.assertIn('AirDenyRadiusInAPCase = 6.6', intercept)
        self.assertNotIn('BattleSupportRadiusInAPCase', intercept)

    def test_hawk_variants_follow_eighth_regiment(self):
        groups = [g for g in self.production['groups'] if g['id'].startswith('us_turn5')]
        self.assertEqual(len(groups), 3)
        for group in groups:
            unit, = [u for u in group['battalions'] if u.startswith('usmc_aa')]
            approach = group['member_ai'][unit]
            self.assertEqual(approach, dict(type='support', target='landing_support'))
            self.assertNotIn(unit, self.policy['phase_orders'])
            self.assertEqual(self.policy['attach_to'][unit], 'usmc_1_8')

    def test_pact_exploits_only_after_securing_belbek(self):
        phases = self.policy['phase_orders']
        for k in ('sov_91_1', 'sov_520_1'):
            order, = phases[k]
            self.assertTrue({'sevastopol','belbek'}.issubset(order['require_control']))
            self.assertEqual(order['target'], 'kacha_beach')
        self.assertIn('bakhchysarai', phases['sov_520_1'][0]['require_control'])
        self.assertNotEqual(phases['sov_520_1'][0]['route'], phases['sov_91_1'][0]['route'])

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
        self.assertEqual(len([r for r in campaign_map_items(sample) if r['kind']=='detector']), 9)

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
        self.assertEqual(teams, dict(belbek_assault=['us_seal_belbek','usmc_2nd_landing'],
                                     belbek_group=['sov_881','sov_888'],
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
