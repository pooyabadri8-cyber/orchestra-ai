"""PostgreSQL identity gates with stub sessions — never a real connection (01B-1-R R4)."""
import json
import unittest

from empire_harness import postgres_smoke as ps

FACTS = {"system_identifier": "7715805713405296684", "data_directory": "/harness/pg/data", "socket_directory": "/harness/pg/sock",
         "port": 55021, "session_user_name": "postgres", "postmaster_pid": 40, "postmaster_start_epoch": 1765000000}
EXPECTED = {"system_identifier": FACTS["system_identifier"], "nonce": "n" * 32, "database": "harness_smoke_abc",
            "data_directory": FACTS["data_directory"], "socket_directory": FACTS["socket_directory"], "port": 55021,
            "session_user_name": "harness_migrator"}
PARAMS = {"socket_dir": FACTS["socket_directory"], "port": 55021, "database": "harness_smoke_abc", "nonce": "n" * 32}
SECRETS = {"migrator_password": "unit-test-placeholder-1", "runtime_password": "unit-test-placeholder-2"}
MUTATION_WORDS = ("CREATE", "DROP", "INSERT", "UPDATE", "ALTER", "GRANT", "REVOKE", "DELETE", "SET ROLE", "TRUNCATE")


def mutations(sent):
    return [s for s in sent if s.strip().upper().startswith(MUTATION_WORDS)]


class Stub:
    """Answers identity queries from a configurable server state; records every statement."""

    def __init__(self, server: dict, backend_pid=4242, pid_after=None, close_rc=0, database="postgres", nonce=None):
        self.server, self.backend_pid, self.close_rc = server, backend_pid, close_rc
        self.pid_after = backend_pid if pid_after is None else pid_after
        self.database, self.nonce = database, nonce
        self.sent = []
        self.created_provenance = False

    def run(self, sql):
        self.sent.append(sql)
        if sql == ps.BOOTSTRAP_IDENTITY_SQL:
            return [json.dumps({**{k: self.server.get(k) for k in ("system_identifier", "data_directory", "socket_directory", "port")},
                                "database": self.database, "session_user_name": self.server.get("session_user_name", "postgres"),
                                "backend_pid": self.backend_pid, "postmaster_start_epoch": self.server.get("postmaster_start_epoch"),
                                "server_addr": self.server.get("server_addr"), "in_recovery": False})]
        if sql == ps.FULL_IDENTITY_SQL:
            return [json.dumps({**{k: self.server.get(k) for k in ("system_identifier", "data_directory", "socket_directory", "port")},
                                "database": self.database, "nonce": self.nonce if self.nonce is not None else self.server.get("nonce"),
                                "session_user_name": self.server.get("session_user_name", "postgres"),
                                "backend_pid": self.backend_pid, "server_version": "16"})]
        if sql.strip() == "SELECT pg_catalog.pg_backend_pid();":
            return [str(self.pid_after)]
        return []

    def close(self):
        return self.close_rc


def ppid_of_postmaster(_pid):
    return FACTS["postmaster_pid"]


class Factory:
    def __init__(self, sessions):
        self.sessions = list(sessions)
        self.opened = []

    def __call__(self, argv, env, on_error_stop=True, timeout=60):
        s = self.sessions.pop(0)
        s.argv = argv
        self.opened.append(s)
        return s


def server(**over):
    return {**FACTS, "nonce": EXPECTED["nonce"], **over}


class TestBootstrapBoundary(unittest.TestCase):
    def run_phases(self, sessions, ppid_fn=ppid_of_postmaster):
        f = Factory(sessions)
        return f, ps.provision_sql_phases(FACTS, PARAMS, SECRETS, factory=f, ppid_fn=ppid_fn, env={})

    def test_happy_path_mutates_only_after_verification(self):
        s1 = Stub(server(), database="postgres")
        s2 = Stub(server(), database="harness_smoke_abc", backend_pid=5555)
        f, rec = self.run_phases([s1, s2])
        self.assertEqual(s1.sent[0], ps.BOOTSTRAP_IDENTITY_SQL, "first statement on the first session is read-only identity")
        self.assertEqual(s2.sent[0], ps.BOOTSTRAP_IDENTITY_SQL, "reconnect re-verifies before mutation group 2")
        self.assertTrue(mutations(s1.sent) and mutations(s2.sent))
        self.assertIn(ps.FULL_IDENTITY_SQL, s2.sent, "full identity incl. nonce checked after provenance exists")
        self.assertEqual([x["close_rc"] for x in rec["sessions"]], [0, 0])
        self.assertTrue(all(not any("\\connect" in s for s in st.sent) for st in (s1, s2)), "no implicit reconnect in a batch")
        self.assertIn("not applicable", rec["sessions"][0]["nonce"])

    def test_initial_identity_mismatch_sends_zero_mutations(self):
        for field, wrong in (("system_identifier", "1"), ("data_directory", "/var/lib/postgresql/16/main"),
                             ("socket_directory", "/var/run/postgresql"), ("port", 5432), ("session_user_name", "app"),
                             ("postmaster_start_epoch", 1), ("server_addr", "127.0.0.1")):
            s1 = Stub(server(**{field: wrong}))
            with self.assertRaises(ps.IdentityMismatch, msg=field):
                self.run_phases([s1, Stub(server())])
            self.assertEqual(mutations(s1.sent), [], field)

    def test_missing_independent_evidence_sends_zero_mutations(self):
        for missing in ("system_identifier", "postmaster_pid", "postmaster_start_epoch"):
            facts = {k: v for k, v in FACTS.items() if k != missing}
            s1 = Stub(server())
            f = Factory([s1, Stub(server())])
            with self.assertRaises(ps.IdentityMismatch, msg=missing):
                ps.provision_sql_phases(facts, PARAMS, SECRETS, factory=f, ppid_fn=ppid_of_postmaster, env={})
            self.assertEqual(mutations(s1.sent), [], missing)

    def test_wrong_backend_parent_sends_zero_mutations(self):
        s1 = Stub(server())
        with self.assertRaises(ps.IdentityMismatch):
            self.run_phases([s1, Stub(server())], ppid_fn=lambda pid: 999)
        self.assertEqual(mutations(s1.sent), [])

    def test_unexpected_reconnect_detected(self):
        s1 = Stub(server(), backend_pid=10, pid_after=11)  # backend changed during the guarded block
        with self.assertRaises(ps.IdentityMismatch):
            self.run_phases([s1, Stub(server())])

    def test_close_failure_after_mutation_fails_and_does_not_claim_no_mutation(self):
        s1 = Stub(server(), close_rc=2)
        s2 = Stub(server(), database="harness_smoke_abc")
        with self.assertRaises(ps.SessionError) as cm:
            self.run_phases([s1, s2])
        self.assertTrue(mutations(s1.sent), "mutations were sent before the failing close")
        self.assertIn("mutations may have been applied", str(cm.exception))
        self.assertEqual(s2.sent, [], "no further session after a failed close")

    def test_post_provenance_nonce_mismatch_fails(self):
        s1 = Stub(server())
        s2 = Stub(server(), database="harness_smoke_abc", nonce="x" * 32)
        with self.assertRaises(ps.IdentityMismatch):
            self.run_phases([s1, s2])

    def test_verify_bootstrap_pure(self):
        good = {**FACTS, "database": "postgres"}
        obs = {"system_identifier": FACTS["system_identifier"], "data_directory": FACTS["data_directory"], "database": "postgres",
               "socket_directory": FACTS["socket_directory"], "port": 55021, "session_user_name": "postgres",
               "postmaster_start_epoch": FACTS["postmaster_start_epoch"], "server_addr": None, "in_recovery": False}
        self.assertEqual(ps.verify_bootstrap(good, obs, FACTS["postmaster_pid"]), [])
        self.assertTrue(ps.verify_bootstrap(good, {**obs, "in_recovery": True}, FACTS["postmaster_pid"]))
        self.assertTrue(ps.verify_bootstrap(good, obs, None))


class TestClientGate(unittest.TestCase):
    MUTATION = ["SET ROLE harness_owner;", "DROP TABLE harness_smoke.probe_t;"]

    def stub(self, **over):
        st = Stub(server(**{"session_user_name": "harness_migrator", **over}), database="harness_smoke_abc")
        return st

    def test_match_allows_mutation_on_same_session(self):
        s = self.stub()
        out = ps.guarded(s, EXPECTED, self.MUTATION, postmaster_pid=FACTS["postmaster_pid"], ppid_fn=ppid_of_postmaster)
        self.assertEqual(out["statements"], 2)
        self.assertEqual(s.sent[1:3], self.MUTATION)

    def test_each_mismatch_blocks_every_mutation(self):
        for field, wrong in (("nonce", "x" * 32), ("system_identifier", "1"), ("data_directory", "/var/lib/postgresql"),
                             ("socket_directory", "/var/run/postgresql"), ("port", 5432), ("session_user_name", "postgres")):
            s = self.stub(**{field: wrong})
            with self.assertRaises(ps.IdentityMismatch, msg=field):
                ps.guarded(s, EXPECTED, self.MUTATION, postmaster_pid=FACTS["postmaster_pid"], ppid_fn=ppid_of_postmaster)
            self.assertEqual(mutations(s.sent), [], field)

    def test_wrong_backend_blocks_mutation(self):
        s = self.stub()
        with self.assertRaises(ps.IdentityMismatch):
            ps.guarded(s, EXPECTED, self.MUTATION, postmaster_pid=FACTS["postmaster_pid"], ppid_fn=lambda p: 1)
        self.assertEqual(mutations(s.sent), [])

    def test_missing_values_and_name_or_nonce_alone_never_pass(self):
        self.assertTrue(ps.verify_identity({k: v for k, v in EXPECTED.items() if k != "nonce"}, EXPECTED))
        self.assertTrue(ps.verify_identity(EXPECTED, {**EXPECTED, "nonce": None}))
        self.assertTrue(ps.verify_identity(EXPECTED, {"database": EXPECTED["database"], "nonce": EXPECTED["nonce"]}))

    def test_garbage_identity_row(self):
        class Garbage(Stub):
            def run(self, sql):
                self.sent.append(sql)
                return ["ERROR:  permission denied for function whoami"]
        g = Garbage(server())
        with self.assertRaises(ps.IdentityMismatch):
            ps.guarded(g, EXPECTED, self.MUTATION)
        self.assertEqual(mutations(g.sent), [])


if __name__ == "__main__":
    unittest.main()
