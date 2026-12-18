from __future__ import annotations

from collections import Counter
from dataclasses import replace
from pathlib import Path
import tempfile
import unittest

from controller.config import load_controller_config
from controller.desired_state import BUCKET_TABLE, build_desired_state, bucket_assignments, reassign_failed_buckets
from controller.models import DesiredState, UpdateType
from controller.reconciler import Reconciler
from tools.acceptance_v2.cases34 import (
    S4, offline_report, plan_tc03, plan_tc04, verify_tc03_runtime_observation,
    verify_tc04_activation_gate, verify_tc04_post_cutover,
)


class Case34Tests(unittest.TestCase):
    def setUp(self):
        self.config = load_controller_config()
        self.before = build_desired_state(self.config)

    def test_tc03_retains_192_explicit_drops_no_other_changes(self):
        desired = plan_tc03(self.config, self.before)
        changes = Reconciler.plan_updates(desired, self.before)
        self.assertEqual(len(changes), 192)
        self.assertTrue(all(u.type is UpdateType.MODIFY and u.entry.table == BUCKET_TABLE and
                            u.entry.action.name == "MyIngress.drop_default" for u in changes))

    def _tc03_observation(self):
        return {
            "config": self.config,
            "before": self.before,
            "actual": plan_tc03(self.config, self.before),
            "health_statuses": {"s1":[503]*3,"s2":[None]*3,"s3":[503]*3},
            "client_vip_attempts": 12,
            "matching_switch_ingress_packets": 12,
            "matching_backend_egress_by_name": {"s1":0,"s2":0,"s3":0},
            "successful_vip_responses": 0,
        }

    def test_tc03_expected_denial_is_not_successful_request(self):
        verify_tc03_runtime_observation(**self._tc03_observation())
        with self.assertRaisesRegex(ValueError, "HTTP response"):
            verify_tc03_runtime_observation(**(self._tc03_observation() | {"successful_vip_responses": 1}))

    def test_tc03_false_pass_prevented_for_no_traffic_or_backend_leak(self):
        with self.assertRaisesRegex(ValueError, "no attempted"):
            verify_tc03_runtime_observation(**(self._tc03_observation() | {"matching_switch_ingress_packets":0}))
        with self.assertRaisesRegex(ValueError, "traffic leaked"):
            verify_tc03_runtime_observation(**(self._tc03_observation() |
                {"matching_backend_egress_by_name":{"s1":0,"s2":1,"s3":0}}))

    def test_tc03_incomplete_or_healthy_observation_blocks(self):
        with self.assertRaisesRegex(ValueError, "DOWN threshold"):
            verify_tc03_runtime_observation(**(self._tc03_observation() |
                {"health_statuses":{"s1":[503]*3,"s2":[None]*3,"s3":[503,200,503]}}))

    def test_tc04_scale_out_stages_three_prereqs_then_48_modifies(self):
        plan = plan_tc04(self.config, self.before)
        self.assertEqual(len(self.before.entries),205)
        self.assertEqual(plan.expanded.lab.by_name["s4"], S4)
        infra = Reconciler.plan_updates(plan.prerequisites, self.before)
        activation = Reconciler.plan_updates(plan.activated, plan.prerequisites)
        self.assertEqual(len(infra),3)
        self.assertEqual(len(activation),48)
        self.assertTrue(all(u.type is UpdateType.INSERT and u.entry.table != BUCKET_TABLE for u in infra))
        self.assertTrue(all(u.type is UpdateType.MODIFY and u.entry.table == BUCKET_TABLE for u in activation))
        a,b=bucket_assignments(self.before),bucket_assignments(plan.activated)
        self.assertEqual(sum(a[k] != b[k] for k in a),48)
        self.assertEqual(Counter(b.values()), {entry.dip:48 for entry in plan.expanded.backends})
        self.assertEqual({name:len(ids) for name,ids in plan.moved_by_owner.items()}, {"s1":16,"s2":16,"s3":16})
        reverse = [u.entry for u in infra if u.entry.table.endswith(".reverse_nat")][0]
        self.assertEqual({k.name:k.value for k in reverse.keys},
                         {"std.ingress_port":8,"hdr.ipv4.srcAddr":0x0A00000E,"hdr.tcp.srcPort":8080})
        self.assertEqual(reverse.action.name,"MyIngress.restore_vip")

    def test_tc04_requires_confirmed_health_data_and_drain(self):
        p=plan_tc04(self.config, self.before)
        verify_tc04_activation_gate(self.config,p,p.prerequisites,[200,200,200],True,True,True)
        with self.assertRaisesRegex(ValueError,"read back"):
            verify_tc04_activation_gate(self.config,p,self.before,[200,200,200],True,True,True)
        with self.assertRaisesRegex(ValueError,"UP threshold"):
            verify_tc04_activation_gate(self.config,p,p.prerequisites,[503,200,200],True,True,True)
        with self.assertRaisesRegex(ValueError,"must be pinned or drained"):
            verify_tc04_activation_gate(self.config,p,p.prerequisites,[200,200,200],True,True,False)

    def test_tc04_does_not_accept_expansion_during_failover(self):
        d = reassign_failed_buckets(self.config,self.before,{"s1","s3"})
        with self.assertRaisesRegex(ValueError,"healthy baseline"):
            plan_tc04(self.config,d)

    def test_tc04_post_cutover_requires_s4_vip_and_nat(self):
        p=plan_tc04(self.config,self.before)
        counts={"s1":6,"s2":4,"s3":8,"s4":2}
        verify_tc04_post_cutover(p,p.activated,counts,True)
        with self.assertRaisesRegex(ValueError,"live path"):
            verify_tc04_post_cutover(p,p.activated,counts,False)
        with self.assertRaisesRegex(ValueError,"all 4"):
            verify_tc04_post_cutover(p,p.activated,counts | {"s4":0},True)
