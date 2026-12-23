import unittest
from warno_ag.ai_control import native_controlled, recovery_target, objective_radii


class AIControlTests(unittest.TestCase):
    def test_mission_wing_must_precede_earliest_ai_card(self):
        from warno_ag.aviation import validate_mission_support
        wing = dict(battalion="fighter", side="pact", available=dict(turn=3))
        card = dict(battalions=["art"], side="pact", turn=9, ai_advance=dict(turn=4))
        aviation = dict(wings=[wing], mission_support={"art": "fighter"})
        def validate():
            validate_mission_support(aviation, dict(groups=[card]), dict(attach_to={"art":"lead"}))
        validate()
        for change in (dict(available=dict(turn=4)), dict(side="nato"),
                       dict(withdraw_turn=9), dict(available=dict(event="choice"))):
            aviation["wings"] = [dict(wing, **change)]
            with self.assertRaises(ValueError):
                validate()

    def test_free_aircraft_keep_required_handles(self):
        from warno_ag.aviation import needs_wing_group, compile_aviation
        option = dict(free_wings=True)
        self.assertTrue(needs_wing_group({}, {}))
        self.assertFalse(needs_wing_group(option, {}))
        self.assertTrue(needs_wing_group(option, dict(loss_budget=2)))
        self.assertTrue(needs_wing_group(option, dict(withdraw_turn=15)))
        self.assertFalse(needs_wing_group(dict(option, withdrawal_version=2), dict(withdraw_turn=15)))
        with self.assertRaisesRegex(ValueError, 'free_wings'):
            compile_aviation(dict(schema=1, airfields=[], wings=[], free_wings=1), {}, {}, {}, {})

    def test_stock_control_and_specific_exception(self):
        c={'campaign':{'ai_policy':{'native_controller_sides':['nato'],'scripted_exceptions':['flank']}}}
        self.assertTrue(native_controlled(c,'nato',['main']))
        self.assertFalse(native_controlled(c,'nato',['flank']))
        self.assertFalse(native_controlled(c,'pact',['guard']))
        self.assertFalse(native_controlled(c,'nato',['main','flank']))

    def test_recovery_is_scoped_to_assigned_formation(self):
        policy = dict(recapture_if_lost={'nato': 'beach', 'pact': 'city'},
                      recapture_units={'nato': ['guard']})
        self.assertEqual(recovery_target(policy, 'nato', ['engineers', 'guard']), 'beach')
        for member in ['battery', 'tanks', 'artillery']:
            self.assertIsNone(recovery_target(policy, 'nato', [member]))
        self.assertEqual(recovery_target(policy, 'pact', ['tank']), 'city')
        self.assertIsNone(recovery_target({}, 'nato', ['guard']))

    def test_tighter_flag_tolerance_does_not_reduce_engagement_radius(self):
        policy = dict(objective_radius_gru={'beach':120})
        self.assertEqual(objective_radii(policy, 'beach', 530, 500), (530,120))
        self.assertEqual(objective_radii(policy, 'beach', 530, 95), (530,95))
        self.assertEqual(objective_radii(policy, 'road', 530, 500), (530,500))

    def test_legacy_campaign_remains_scripted(self):
        self.assertFalse(native_controlled({'campaign':{}},'nato',['main']))


class AttachmentTests(unittest.TestCase):
    def validate(self, links, **options):
        from warno_ag.ai_control import validate_attachments
        def wave(turn, members, **extra):
            return dict(turn=turn, side="nato", battalions=members, ai={"type":"attack"},
                        member_ai={m: {"type":"support" if m == "aa" else "attack"} for m in members},
                        **extra)
        groups = [wave(2, ["a", "b"]), wave(3, ["c", "aa"], when=[1]), wave(5, ["d"])]
        validate_attachments(dict(attach_to=links, refresh_each_turn=True, **options), {"groups":groups})

    def test_arrivals(self):
        self.validate({"b":"a", "c":"a", "d":"a"})

    def test_reinforcing_support_and_attack_scope(self):
        from warno_ag.ai_control import mission_cooperates
        self.validate({"aa":"a"}, regimental_attacks=["a"])
        for invalid in [["aa"], ["a", "a"], ["missing"], "a"]:
            with self.assertRaises(ValueError):
                self.validate({"aa":"a"}, regimental_attacks=invalid)
        policy = dict(regimental_attacks=["a"], cooperate=True)
        compiled = dict(campaign=dict(ai_policy=policy))
        self.assertFalse(mission_cooperates(compiled, "nato", ["a"]))
        self.assertTrue(mission_cooperates(compiled, "nato", ["other"]))
        self.assertTrue(mission_cooperates(compiled, "nato"))

    def test_no_aliases_or_unscheduled_leaders(self):
        for links in [{"a":"a"}, {"d":"c"}, {"a":"d"}, {"d":"e"}, {"d":"b","b":"a"},
                      {"d":"a","a":"d"}, {"a":"aa"}]:
            with self.subTest(links=links), self.assertRaises(ValueError):
                self.validate(links)

    def test_no_override_of_detached_missions(self):
        for key in ["interceptions", "phase_orders"]:
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.validate({"d":"a"}, **{key:{"d":[]}})
