"""OpenCode Go and Zen keys are checked like every other provider's."""

import unittest
import urllib.error

from litellm_rtksync.credential_check import check_api_key, select_probe


class OpenCodeKeys(unittest.TestCase):
    def test_each_plan_has_its_own_model_list(self):
        self.assertEqual(select_probe("opencode-go").url, "https://opencode.ai/inference/go/openai/v1/models")
        self.assertEqual(select_probe("opencode-zen").url, "https://opencode.ai/zen/v1/models")

    def test_a_wrong_key_is_rejected(self):
        def refuse(request, timeout):
            raise urllib.error.HTTPError(request.full_url, 401, "Invalid credential", None, None)

        self.assertEqual(check_api_key("opencode-go", "sk-fake", opener=refuse).state, "invalid")


if __name__ == "__main__":
    unittest.main()
