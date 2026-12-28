"""What the gateway says about an account outranks what an older probe said."""

import time
import unittest

from litellm_rtksync.models import ConnectionRecord, group_connections, RegisteredModelRecord


def key_row(**data):
    return ConnectionRecord(id="c", provider="gemini", name="fake", data={"apiKey": "fake-key", **data})


class GatewayStamps(unittest.TestCase):
    def test_a_disabled_connection_says_so(self):
        row = ConnectionRecord(id="c", provider="groq", name="fake", data={"apiKey": "k", "testStatus": "active"},
                               columns={"isActive": 0})
        self.assertEqual(row.health_status, "disabled")
        self.assertEqual(key_row(isActive=False).health_status, "disabled")

    def test_a_key_the_gateway_refused_is_not_shown_as_unchecked(self):
        for stamp in ("expired", "invalid", "banned", "deactivated", "error"):
            self.assertEqual(key_row(testStatus=stamp).health_status, "invalid", stamp)
        self.assertEqual(key_row(testStatus="credits_exhausted").health_status, "over_budget")

    def test_an_older_accepted_probe_does_not_hide_a_later_refusal(self):
        self.assertEqual(key_row(testStatus="expired", credentialState="valid").health_status, "invalid")
        oauth = ConnectionRecord(id="c", provider="antigravity", name="fake", data={
            "accessToken": "a", "credentialState": "valid", "testStatus": "banned",
            "expiresAt": int(time.time() * 1000) + 3600000})
        self.assertEqual(oauth.health_status, "invalid")

    def test_an_accepted_probe_still_wins_over_an_old_error_word(self):
        self.assertEqual(key_row(testStatus="error", credentialState="valid").health_status, "active")

    def test_a_test_that_never_judged_the_credential_does_not_reject_it(self):
        for kind in ("network_error", "upstream_unavailable", "upstream_rate_limited"):
            self.assertEqual(key_row(testStatus="error", lastErrorType=kind).health_status, "not_checked", kind)
        oauth = ConnectionRecord(id="c", provider="antigravity", name="fake", data={
            "accessToken": "a", "testStatus": "error", "lastErrorType": "network_error",
            "expiresAt": int(time.time() * 1000) + 3600000})
        self.assertEqual(oauth.health_status, "active")
        self.assertEqual(key_row(testStatus="error", lastErrorType="upstream_auth_error").health_status, "invalid")

    def test_an_address_the_gateway_could_not_reach_is_not_a_refused_key(self):
        # OmniRoute 3.8.56's own connection test writes "upstream_error" for a
        # DNS failure, a closed port and a timeout on a compatible node. A key
        # a provider refuses (401, 403, Gemini's 400) gets "upstream_auth_error".
        unreached = key_row(testStatus="error", lastErrorType="upstream_error")
        self.assertEqual(unreached.health_status, "not_checked")
        refused = key_row(testStatus="error", lastErrorType="upstream_auth_error")
        self.assertEqual(refused.health_status, "invalid")

    def test_a_refusal_recorded_after_an_accepted_probe_is_not_hidden_by_it(self):
        probe = {"credentialState": "valid", "credentialDetail": "HTTP 200",
                 "credentialCheckedAt": "2026-12-27T06:10:17.616Z"}
        refusal = {"testStatus": "error", "lastErrorType": "upstream_auth_error",
                   "rateLimitedUntil": "2099-01-01T00:00:00Z"}
        later = key_row(lastErrorAt="2026-12-27T06:11:33.497Z", **probe, **refusal)
        self.assertEqual(later.health_status, "invalid")
        # The words of the accepted probe do not explain a refusal.
        self.assertEqual(later.diagnosis(900), ("reason.rejected", {"detail": "error"}))
        earlier = key_row(lastErrorAt="2026-12-27T06:09:00Z", **probe, testStatus="error")
        self.assertEqual(earlier.health_status, "active")
        oauth = ConnectionRecord(id="c", provider="antigravity", name="fake", data={
            "accessToken": "a", "expiresAt": int(time.time() * 1000) + 3600000,
            "lastErrorAt": "2026-12-27T06:11:33.497Z", **probe, **refusal})
        self.assertEqual(oauth.health_status, "invalid")

    def test_a_gateway_that_names_no_error_type_says_in_the_message_that_nothing_answered(self):
        # 9Router 0.6.5 records no type: these are the messages its connection
        # test stores when the address does not answer, and when it is refused.
        for message in ("fetch failed", "The operation was aborted due to timeout", "Proxy test timed out"):
            self.assertEqual(key_row(testStatus="error", lastError=message).health_status, "not_checked", message)
        refused = key_row(testStatus="error", lastError="Invalid API key or base URL")
        self.assertEqual(refused.health_status, "invalid")

    def test_the_last_check_is_the_newest_record_of_one(self):
        row = key_row(credentialCheckedAt="2026-12-27T06:00:00Z", lastTested="2026-12-27T06:05:00.000Z")
        self.assertEqual(row.last_checked_at, "2026-12-27T06:05:00.000Z")


class OneRowPerStoredCredential(unittest.TestCase):
    def test_two_credentials_on_one_endpoint_are_two_connections(self):
        models = [RegisteredModelRecord(data={"model_name": name, "litellm_params": {
            "model": "openai/x", "api_base": "http://upstream", "litellm_credential_name": name}})
            for name in ("good-cred", "bad-cred")]
        self.assertEqual(len(group_connections(models)), 2)


class LocalInstanceNames(unittest.TestCase):
    """A single-word host name is a Docker service or a LAN short name, never a public service."""

    def instance(self, address, **data):
        return ConnectionRecord(id="c", provider="ollama-local", name="local", data={"baseUrl": address, **data})

    def test_a_connection_without_a_credential_on_a_single_word_host_is_local(self):
        for address in ("http://ollama:11434", "http://my_vllm-1:8000/v1", "ollama:11434"):
            self.assertTrue(self.instance(address).is_local, address)

    def test_an_account_with_a_credential_keeps_being_checked_as_one(self):
        self.assertFalse(self.instance("http://vllm:8000/v1", apiKey="k").is_local)
        self.assertFalse(self.instance("http://proxy:8000/v1", accessToken="a").is_local)
        self.assertFalse(self.instance("http://proxy:8000/v1", credentialName="stored").is_local)
        # Grouped from registered models: the gateway hides whether there is a key.
        model = RegisteredModelRecord(data={"model_name": "m", "litellm_params": {
            "model": "openai/x", "api_base": "http://vllm:8000/v1"}})
        self.assertFalse(group_connections([model])[0].is_local)

    def test_other_addresses_are_not_taken_for_local_by_their_shape(self):
        for address in ("https://ollama.com/v1", "http://192.168.1.10:11434", "http://3232235777:11434", "http://"):
            self.assertFalse(self.instance(address).is_local, address)

    def test_a_numeric_form_of_a_public_address_is_not_a_single_word_name(self):
        # The resolver reads 0x08080808 as 8.8.8.8.
        for address in ("http://0x08080808", "http://0XC0A8010A:11434"):
            self.assertFalse(self.instance(address).is_local, address)

    def test_only_the_loopback_ipv6_address_is_this_machine(self):
        for address in ("http://[::1]:11434", "http://[::ffff:127.0.0.1]:11434"):
            self.assertTrue(self.instance(address).is_local, address)
        # Public and LAN addresses that merely contain "::1".
        for address in ("http://[2606:4700::1]", "http://[2001:db8::1]:11434", "https://[fd00::1]/v1"):
            self.assertFalse(self.instance(address).is_local, address)


if __name__ == "__main__":
    unittest.main()
