"""Daily checks never authorize upgrades or depend on trusted background hooks."""
import json
from pathlib import Path
import unittest
from unittest.mock import patch
import test_updates as fixtures

router = fixtures.router


class ConfirmedChecks(unittest.TestCase):
    def setUp(self):
        self.fixture = fixtures.Updates(methodName="runTest")
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.root = self.fixture.install
        self.home = self.fixture.home

    def run_check(self, language="zh"):
        return router.confirmed_check(self.root, self.home, True, language)

    def test_missing_confirmation_does_not_read_or_request(self):
        with patch.object(router, "load_package", side_effect=AssertionError("must not read")):
            with self.assertRaises(router.UpdateError):
                router.confirmed_check(self.root, self.home)
        self.assertFalse((self.home / "cache").exists())

    def test_checks_once_and_retries_only_after_day(self):
        with patch.object(router, "time") as clock, patch.object(router, "latest_release", return_value=self.fixture.release()) as fetch:
            clock.time.return_value = 2000000000
            self.assertTrue(self.run_check()["update_available"])
            self.assertEqual(self.run_check()["status"], "skipped")
            clock.time.return_value += router.DAY - 1
            self.assertEqual(self.run_check()["status"], "skipped")
            clock.time.return_value += 1
            self.assertTrue(self.run_check()["update_available"])
            self.assertEqual(fetch.call_count, 2)

    def test_failure_is_quiet_and_throttled(self):
        with patch.object(router, "latest_release", side_effect=OSError("offline")) as fetch:
            self.assertEqual(self.run_check()["status"], "unavailable")
            self.assertIsNone(self.run_check()["notice"])
            self.assertEqual(fetch.call_count, 1)

    def test_manual_check_can_bypass_failed_daily_attempt(self):
        with patch.object(router, "latest_release", side_effect=OSError("offline")):
            self.run_check()
        with patch.object(router, "latest_release", return_value=self.fixture.release()):
            data = router.refresh(self.home, force=True)
        self.assertTrue(router.available(data, "1.2.0"))

    def test_reuses_hook_cache_without_duplicate_network(self):
        self.fixture.cache()
        with patch.object(router, "latest_release", side_effect=AssertionError("cached")):
            self.assertTrue(self.run_check()["update_available"])

    def test_languages_and_no_install_or_hook_mutation(self):
        originals = {p: p.read_bytes() for p in self.home.rglob("*") if p.is_file()}
        with patch.object(router, "latest_release", return_value=self.fixture.release()):
            result = self.run_check("en")
        self.assertIn('Send "update router"', result["notice"])
        self.assertFalse(any("\u4e00" <= c <= "\u9fff" for c in result["notice"]))
        for path, content in originals.items():
            self.assertEqual(path.read_bytes(), content)
        self.assertFalse((self.home / "skill-backups").exists())

    def test_current_version_and_corrupt_or_future_marker(self):
        marker = self.home / "cache/model-router/confirmed-check.json"
        router.atomic_write(marker, b"bad json")
        with patch.object(router, "latest_release", return_value=self.fixture.release("1.2.0")):
            result = self.run_check()
        self.assertFalse(result["update_available"])
        self.assertIsNone(result["notice"])
        router.write_json(marker, {"repository": router.REPO, "attempted_at": 99999999999})
        with patch.object(router, "latest_release", side_effect=AssertionError("reuse cache")):
            self.assertEqual(self.run_check()["status"], "ok")

    def test_lock_contention_and_permission_failure_do_not_block(self):
        with router.lock(self.home / "cache/model-router/confirmed-check.lock"):
            self.assertEqual(self.run_check()["status"], "unavailable")
        with patch.object(router, "write_json", side_effect=PermissionError("denied")), patch.object(router, "latest_release", side_effect=AssertionError("no network")):
            self.assertEqual(self.run_check()["status"], "unavailable")


if __name__ == "__main__":
    unittest.main()
