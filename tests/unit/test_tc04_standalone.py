from __future__ import annotations

import argparse
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock

TOOLS = Path(__file__).resolve().parents[2]/"tools"
if str(TOOLS) not in sys.path:
    sys.path.insert(0,str(TOOLS))

from controller.config import load_controller_config
from run_tc04_runtime_acceptance import _expected
from tools.acceptance_v2.cases34 import S4, expanded_config
from tools.acceptance_v2.tc04_runtime import _active_vip_or_backend_sockets, _nat_pair, _start_s4_owned, stop_s4_owned, ROOT


class TC04StandaloneTests(unittest.TestCase):
    def test_receipt_binds_expected_port_eight_and_source_hashes(self):
        config=expanded_config(load_controller_config())
        args=argparse.Namespace(
            p4info=ROOT/"build/load_balancer.p4info.txt",
            pipeline_json=ROOT/"build/load_balancer.json",
            manifest=ROOT/"build/pipeline-manifest.json",
            controller_config=ROOT/"config/controller.yaml",
        )
        result=_expected(args,config)
        self.assertEqual(len(result["expected_interfaces"]),8)
        self.assertIn("lb-eth8",result["expected_interfaces"])
        self.assertEqual(result["case"],"TC04-add-s4")
        self.assertEqual(set(result["tc04_source_sha256"]),{"cases34.py","tc04_runtime.py"})

    def test_spawn_and_cleanup_only_two_owned_handles(self):
        host=Mock()
        host.name="s4"
        data,health=Mock(pid=12345),Mock(pid=12346)
        data.poll.return_value=health.poll.return_value=None
        host.popen.side_effect=[data,health]
        owned,pids,errors=[],[],[]
        with tempfile.TemporaryDirectory() as directory:
            _start_s4_owned(host,Path(directory),owned,pids)
            self.assertEqual(owned,[data,health])
            self.assertEqual(pids,["12345","12346"])
            for inv in host.popen.call_args_list:
                self.assertIn(S4.ip,inv.args[0])
            stop_s4_owned(owned,errors)
        for service in (data,health):
            service.terminate.assert_called_once()
            service.wait.assert_called_once_with(timeout=2)
        self.assertEqual(errors,[])

    def test_cutover_denied_while_client_still_connected(self):
        conf=expanded_config(load_controller_config())
        net=Mock()
        ready=Mock()
        ready.cmd.return_value="TC04_SS_STATUS=0\n"
        busy=Mock()
        busy.cmd.return_value="ESTAB 0 0 10.0.0.1:33200 10.0.0.100:80\nTC04_SS_STATUS=0\n"
        net.get.side_effect=lambda host:busy if host=="c1" else ready
        self.assertIn("c1",_active_vip_or_backend_sockets(net,conf))

    def test_nat_must_match_same_s4_five_tuple_both_interfaces(self):
        from scapy.all import Ether,IP,TCP,wrpcap
        client,vip,port="10.0.0.1","10.0.0.100",33200
        cm,vm="02:00:00:00:00:01","02:00:00:00:00:64"
        with tempfile.TemporaryDirectory() as tmp:
            a,b=Path(tmp)/"client.pcap",Path(tmp)/"s4.pcap"
            records={"c1":{"pcap":str(a)},"s4":{"pcap":str(b)}}
            FLOW={"client":"c1","client_ip":client,"source_port":port}
            wrpcap(str(a),[
                Ether(src=cm,dst=vm)/IP(src=client,dst=vip)/TCP(sport=port,dport=80),
                Ether(src=vm,dst=cm)/IP(src=vip,dst=client)/TCP(sport=80,dport=port),
            ])
            wrpcap(str(b),[
                Ether(src=cm,dst=S4.mac)/IP(src=client,dst=S4.ip)/TCP(sport=port,dport=8080),
                Ether(src=S4.mac,dst=cm)/IP(src=S4.ip,dst=client)/TCP(sport=8080,dport=port),
            ])
            self.assertTrue(all(_nat_pair(vip,vm,FLOW,records)["checks"].values()))
            with self.assertRaisesRegex(Exception,"same-flow NAT capture mismatch"):
                _nat_pair(vip,vm,FLOW | {"source_port":port+1},records)
