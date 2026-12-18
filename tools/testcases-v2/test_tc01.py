import asyncio
import time
import unittest
from unittest.mock import patch
import tc01_rps_ladder as t

class TestLadder(unittest.TestCase):
    def rows(self, rate, missed=0, errors=0):
        rows=[]
        for i,name in enumerate(t.BACKENDS):
            n=len(t.samples(rate,i))
            counts={name:n-missed-errors,"generator_miss":missed,"timeout":errors}
            rows.append({"client":i,"target_rps":rate,"planned":n,"counts":counts,
                         "http_sent":n-missed,"lat_ms":[2.5]*(n-missed-errors)})
        return rows

    def test_full_ladder_exact_cumulative_and_nonduplicated_request_schedule(self):
        self.assertEqual(t.RATES,tuple(range(1000,10001,1000)))
        result=set()
        for rate in t.RATES:
            parts=[set(t.samples(rate,i)) for i in range(3)]
            self.assertEqual(set.union(*parts),set(range(rate*t.TEST_SECONDS)))
            self.assertEqual(sum(map(len,parts)),rate*t.TEST_SECONDS)
            result.add(t.summarize(rate,self.rows(rate))["status"])
        self.assertEqual(result,{"PASS"})

    def test_unreached_is_not_pass(self):
        s=t.summarize(1000,self.rows(1000,missed=21))
        self.assertEqual(s["status"],"NOT_REACHED")
        self.assertEqual(s["failure_counts"]["generator_miss"],63)

    def test_timeout_fails_even_if_sent_rps_is_target(self):
        s=t.summarize(1000,self.rows(1000,errors=5))
        self.assertEqual(s["status"],"FAIL")
        self.assertEqual(s["http_sent_rps"],1000)
        self.assertEqual(s["successes_by_backend"],dict.fromkeys(t.BACKENDS,995))

    def test_unbalanced_fails_even_at_requested_rps(self):
        rows=self.rows(1000)
        rows[1]["counts"]={"s1":1000}
        result=t.summarize(1000, rows)
        self.assertEqual(result["http_sent_rps"],1000)
        self.assertEqual(result["status"],"FAIL")
        self.assertGreater(result["max_share_deviation_pp"],10)

    def test_prevent_host_namespace(self):
        with patch.object(t.os,"stat",return_value=type("Result",(),{"st_ino":4})()):
            with self.assertRaisesRegex(ValueError,"non-host"):
                t.checked_client(0)

    def test_fake_worker_emits_complete_counters(self):
        async def fake(src,sent):
            sent()
            return "s1"
        with patch.object(t,"RATES",(6,)),patch.object(t,"TEST_SECONDS",1):
            r=asyncio.run(t.worker(6,0,time.monotonic()+0.02,issue=fake,src=t.CLIENTS[0]))
        self.assertEqual(r["counts"],{"s1":2})
        self.assertEqual(r["http_sent"],2)


    def test_http_parser_requires_matching_real_identity_and_complete_body(self):
        async def exercise():
            async def responder(reader,writer):
                await reader.readuntil(b"\r\n\r\n")
                body=b'{"backend":"s2","path":"/"}'
                writer.write(b"HTTP/1.0 200 OK\r\nX-Backend-Id: s2\r\nContent-Length: "+
                             str(len(body)).encode()+b"\r\n\r\n"+body)
                await writer.drain()
                writer.close()
                await writer.wait_closed()
            async with await asyncio.start_server(responder,"127.0.0.1",0) as svc:
                address=svc.sockets[0].getsockname()
                sends=[]
                with patch.object(t,"VIP",address):
                    self.assertEqual(await t.fetch("127.0.0.1",lambda:sends.append(1)),"s2")
                self.assertEqual(sends,[1])
        asyncio.run(exercise())

if __name__=="__main__":
    unittest.main()
