import unittest
from warno_ag.ai_control import native_controlled, recovery_target, objective_radii


class AIControlTests(unittest.TestCase):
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

    def test_no_aliases_or_unscheduled_leaders(self):
        for links in [{"a":"a"}, {"d":"c"}, {"a":"d"}, {"d":"e"}, {"d":"b","b":"a"},
                      {"d":"a","a":"d"}, {"aa":"a"}]:
            with self.subTest(links=links), self.assertRaises(ValueError):
                self.validate(links)

    def test_no_override_of_detached_missions(self):
        for key in ["interceptions", "phase_orders"]:
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.validate({"d":"a"}, **{key:{"d":[]}})
