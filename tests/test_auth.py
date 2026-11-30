"""Login core tests. Run with:  python -m unittest discover -s tests -v"""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core import totp  # noqa: E402
from core import users as U  # noqa: E402

PW = "correct horse battery"
T0 = 1_800_000_000.0  # fixed "now" so tests are deterministic


def make(tmp, fast=True):
    if fast:
        U.ITERATIONS = 1000  # keep tests quick; production uses 600k
    store = U.UserStore(Path(tmp) / "t.db")
    secret = totp.new_secret()
    codes = U.new_recovery_codes()
    store.create("alice", U.hash_password(PW), secret, codes, is_admin=True)
    return store, secret, codes


class TotpTests(unittest.TestCase):
    def test_rfc6238_vectors(self):
        # RFC 6238 appendix B, SHA-1, secret "12345678901234567890" (6-digit = last 6 of the 8-digit values)
        secret = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"
        for t, expected in ((59, "287082"), (1111111109, "081804"), (1111111111, "050471"),
                            (1234567890, "005924"), (2000000000, "279037")):
            self.assertEqual(totp.current_code(secret, t), expected, t)

    def test_window_and_garbage(self):
        s = totp.new_secret()
        now = 1_700_000_000.0
        code = totp.current_code(s, now)
        self.assertIsNotNone(totp.verify(s, code, now))
        self.assertIsNotNone(totp.verify(s, code, now + 30))   # one step of clock drift
        self.assertIsNone(totp.verify(s, code, now + 300))     # far outside
        for bad in ("", "12345", "abcdef", "1234567", None):
            self.assertIsNone(totp.verify(s, bad, now))

    def test_uri(self):
        uri = totp.provisioning_uri("ABCDEF", "al ice", "Home Records")
        self.assertTrue(uri.startswith("otpauth://totp/Home%20Records%3Aal%20ice?secret=ABCDEF"))
        self.assertIn("issuer=Home%20Records", uri)


class PasswordTests(unittest.TestCase):
    def test_hash_and_verify(self):
        U.ITERATIONS = 1000
        h = U.hash_password("hunter2hunter2")
        self.assertTrue(U.verify_password("hunter2hunter2", h))
        self.assertFalse(U.verify_password("hunter2hunter3", h))
        self.assertNotEqual(h, U.hash_password("hunter2hunter2"))  # random salt
        self.assertFalse(U.verify_password("x", "garbage"))

    def test_policy(self):
        self.assertIsNotNone(U.check_new_password("short"))
        self.assertIsNotNone(U.check_new_password("aaaaaaaaaaaaaaaa"))
        self.assertIsNotNone(U.check_new_password("alice-alice-alice", "alice"))
        self.assertIsNone(U.check_new_password("correct horse battery", "alice"))
        self.assertIsNotNone(U.check_username("a"))
        self.assertIsNotNone(U.check_username("bad name!"))
        self.assertIsNone(U.check_username("alice.smith"))


class SignInTests(unittest.TestCase):
    def test_success_and_each_failure_is_generic(self):
        with tempfile.TemporaryDirectory() as tmp:
            store, secret, _ = make(tmp)
            good = totp.current_code(secret, T0)
            ok, msg, name = store.authenticate("alice", PW, good, now=T0)
            self.assertEqual((ok, name), (True, "alice"))
            for user, pw, code in (("alice", "wrong password!!", totp.current_code(secret, T0 + 60)),
                                   ("alice", PW, "000000"),
                                   ("nobody", PW, good)):
                ok, msg, _ = store.authenticate(user, pw, code, now=T0 + 60)
                self.assertFalse(ok)
                self.assertEqual(msg, U.GENERIC_FAIL)

    def test_username_is_case_insensitive(self):
        with tempfile.TemporaryDirectory() as tmp:
            store, secret, _ = make(tmp)
            ok, _, name = store.authenticate("ALICE", PW, totp.current_code(secret, T0), now=T0)
            self.assertTrue(ok)
            self.assertEqual(name, "alice")

    def test_code_cannot_be_reused(self):
        with tempfile.TemporaryDirectory() as tmp:
            store, secret, _ = make(tmp)
            code = totp.current_code(secret, T0)
            self.assertTrue(store.authenticate("alice", PW, code, now=T0)[0])
            self.assertFalse(store.authenticate("alice", PW, code, now=T0 + 5)[0])        # replay
            self.assertTrue(store.authenticate("alice", PW, totp.current_code(secret, T0 + 30), now=T0 + 30)[0])

    def test_lockout_after_five_failures_then_unlocks(self):
        with tempfile.TemporaryDirectory() as tmp:
            store, secret, _ = make(tmp)
            for i in range(5):
                self.assertFalse(store.authenticate("alice", "wrong password!!", "000000", now=T0 + i)[0])
            ok, msg, _ = store.authenticate("alice", PW, totp.current_code(secret, T0 + 10), now=T0 + 10)
            self.assertFalse(ok)
            self.assertIn("Too many", msg)
            later = T0 + U.LOCK_SECONDS + 60
            self.assertTrue(store.authenticate("alice", PW, totp.current_code(secret, later), now=later)[0])

    def test_recovery_code_is_single_use(self):
        with tempfile.TemporaryDirectory() as tmp:
            store, _, codes = make(tmp)
            self.assertEqual(store.recovery_codes_left("alice"), 8)
            self.assertTrue(store.authenticate("alice", PW, codes[0].lower(), now=T0)[0])  # case/format tolerant
            self.assertFalse(store.authenticate("alice", PW, codes[0], now=T0 + 1)[0])
            self.assertEqual(store.recovery_codes_left("alice"), 7)

    def test_recovery_code_needs_the_password(self):
        with tempfile.TemporaryDirectory() as tmp:
            store, _, codes = make(tmp)
            self.assertFalse(store.authenticate("alice", "wrong password!!", codes[1], now=T0)[0])
            self.assertEqual(store.recovery_codes_left("alice"), 8)


class ManageTests(unittest.TestCase):
    def test_create_duplicate_delete_last_admin(self):
        with tempfile.TemporaryDirectory() as tmp:
            store, secret, _ = make(tmp)
            with self.assertRaises(ValueError):
                store.create("Alice", U.hash_password(PW), secret, [])
            store.create("bob", U.hash_password(PW), totp.new_secret(), U.new_recovery_codes())
            self.assertEqual([u["username"] for u in store.list()], ["alice", "bob"])
            with self.assertRaises(ValueError):
                store.delete("alice")            # last administrator
            store.delete("bob")
            self.assertEqual(store.count(), 1)

    def test_change_password(self):
        with tempfile.TemporaryDirectory() as tmp:
            store, secret, _ = make(tmp)
            self.assertIsNotNone(store.change_password("alice", "nope nope nope", "another long password"))
            self.assertIsNotNone(store.change_password("alice", PW, "short"))
            self.assertIsNone(store.change_password("alice", PW, "another long password"))
            self.assertTrue(store.authenticate("alice", "another long password", totp.current_code(secret, T0), now=T0)[0])

    def test_reset_authenticator_unlocks_and_replaces_secret(self):
        with tempfile.TemporaryDirectory() as tmp:
            store, old, _ = make(tmp)
            for i in range(5):
                store.authenticate("alice", "wrong password!!", "000000", now=T0 + i)
            new, codes = totp.new_secret(), U.new_recovery_codes()
            store.reset_authenticator("alice", new, codes)
            self.assertFalse(store.authenticate("alice", PW, totp.current_code(old, T0 + 100), now=T0 + 100)[0])
            self.assertTrue(store.authenticate("alice", PW, totp.current_code(new, T0 + 200), now=T0 + 200)[0])


if __name__ == "__main__":
    unittest.main()
