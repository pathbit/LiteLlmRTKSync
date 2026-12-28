"""The test bench tools still take the old flags and clean up what they created before."""

import contextlib
import io
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))

import register_gateways  # noqa: E402
import seed_test_bench  # noqa: E402
from test_bench_and_gateway_verdict import FakeProxyClient  # noqa: E402


class TestOldFlags(unittest.TestCase):
    def test_the_seeder_reads_its_old_flags(self):
        for flag, attribute in (("--limpar", "cleanup"), ("--conferir", "check"),
                                ("--aposentar-demo", "retire_demo"),
                                ("--referencia-ambiente", "env_reference")):
            with self.subTest(flag=flag):
                args = seed_test_bench.build_parser().parse_args([flag])
                self.assertIs(getattr(args, attribute), True)

    def test_the_gateway_registration_reads_its_old_flags(self):
        for flag, attribute in (("--conferir", "check"), ("--testar", "probe_gateways")):
            with self.subTest(flag=flag):
                args = register_gateways.build_parser().parse_args([flag])
                self.assertIs(getattr(args, attribute), True)


class TestOldBenchObjects(unittest.TestCase):
    def test_cleanup_removes_what_earlier_versions_created_and_nothing_else(self):
        proxy = FakeProxyClient()
        for prefix in ("bancada-", "bench-", "operator-"):
            proxy.teams.append({"team_alias": f"{prefix}team", "team_id": f"id-{prefix}team"})
            proxy.keys.append({"key_alias": f"{prefix}key", "expires": None})
            proxy.models.append({"model_name": f"{prefix}model", "litellm_params": {},
                                 "model_info": {"id": f"{prefix}model"}})
            proxy.credentials.append({"credential_name": f"{prefix}cred"})
        api = seed_test_bench.AdminAPI("http://proxy:4000", "mk", opener=proxy.opener)
        with contextlib.redirect_stdout(io.StringIO()):
            seed_test_bench.cleanup(api)
        self.assertEqual([t["team_alias"] for t in proxy.teams], ["operator-team"])
        self.assertEqual([k["key_alias"] for k in proxy.keys], ["operator-key"])
        self.assertEqual([m["model_name"] for m in proxy.models], ["operator-model"])
        self.assertEqual([c["credential_name"] for c in proxy.credentials], ["operator-cred"])


if __name__ == "__main__":
    unittest.main()
