"""Environment allowlist and secret hygiene (directive 9, 13.1, 13.3)."""
import json
import unittest

from empire_harness import environment as envm


class TestEnvironment(unittest.TestCase):
    def build(self, **kw):
        return envm.build_child_env(home="/scratch/home", tmpdir="/scratch/tmp", mode="self-test", run_id="r1", **kw)

    def test_only_allowlisted_keys(self):
        env = self.build()
        self.assertEqual(set(env), set(envm.BASE_KEYS))
        self.assertEqual(env["PATH"], envm.SAFE_PATH)
        self.assertEqual(env["TZ"], "UTC")
        self.assertEqual(env["ORCHESTRA_HARNESS_MODE"], "isolated")
        self.assertEqual(envm.validate_child_env(env), [])

    def test_parent_env_is_never_read(self):
        import os
        marker = "EMPIRE_HARNESS_UNIT_PARENT_MARKER"
        os.environ[marker] = "should-not-propagate"
        try:
            self.assertNotIn(marker, self.build())
        finally:
            del os.environ[marker]

    def test_inherited_secret_is_rejected(self):
        env = self.build()
        for bad in ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "TELEGRAM_BOT_TOKEN", "BALE_TOKEN", "AWS_SECRET_ACCESS_KEY",
                    "GITHUB_TOKEN", "SSH_AUTH_SOCK", "HTTPS_PROXY", "http_proxy", "ALL_PROXY", "NO_PROXY",
                    "ORCHESTRA_DATABASE_URL", "PGPASSWORD", "GOOGLE_APPLICATION_CREDENTIALS"):
            v = envm.validate_child_env({**env, bad: "x"})
            self.assertTrue(v, bad)
        with self.assertRaises(ValueError):
            self.build(extra={"OPENAI_API_KEY": "x"})
        with self.assertRaises(ValueError):
            self.build(extra={"HTTP_PROXY": "http://proxy"})

    def test_optional_keys_only_by_name(self):
        env = self.build(extra={"PGPASSFILE": "/scratch/home/pgpass"})
        self.assertEqual(envm.validate_child_env(env), [])

    def test_removed_names_report_no_values(self):
        parent = {"ANTHROPIC_API_KEY": "fake-provider-value-" + "7" * 8, "HOME": "/root",
                  "TELEGRAM_BOT_TOKEN": "fake-bot-value-" + "9" * 6, "HTTPS_PROXY": "http://fake-proxy-value:1",
                  "PWD": "/root"}
        rep = envm.removed_names(parent)
        blob = json.dumps(rep)
        for value in parent.values():
            if value not in ("/root",):
                self.assertNotIn(value, blob)
        self.assertEqual(rep["secret_like_removed"], ["ANTHROPIC_API_KEY", "HTTPS_PROXY", "TELEGRAM_BOT_TOKEN"])
        self.assertEqual(rep["removed_total"], 5)
        self.assertFalse(rep["values_recorded"])

    def test_bad_mode(self):
        with self.assertRaises(ValueError):
            envm.build_child_env(home="/h", tmpdir="/t", mode="production", run_id="r")


if __name__ == "__main__":
    unittest.main()
