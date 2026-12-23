"""Offline safety tests for repair plans, cancellation and rollback."""
from contextlib import ExitStack, nullcontext, redirect_stdout
import hashlib
import io
import json
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch, call, Mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/"tools"))
import repair as r


class Repairs(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.use = stack.enter_context
        self.output = self.use(redirect_stdout(io.StringIO()))
        self.path = Path(self.use(tempfile.TemporaryDirectory())).resolve()
        self.use(patch.object(r.m, "BASE", self.path))
        self.use(patch.object(r, "ROOT", self.path))
        self.use(patch.dict(os.environ, {}, clear=True))
        self.dc = self.use(patch.object(r, "dc", return_value=""))
        self.docker = self.use(patch.object(r.m, "docker"))
        self.confirm = self.use(patch.object(r.dep, "confirm"))
        self.deps = self.use(patch.object(r.dep, "dependencies", return_value=("default", "engine")))
        self.lock = self.use(patch.object(r.m, "lock", return_value=nullcontext()))
        (self.path/"proxy").mkdir()
        (self.path/".env").write_text("DESKTOP_PORT=3080\n")
        self.proxy = self.path/"proxy/sing-box.json"
        self.good = (ROOT/"proxy/sing-box.json.example").read_bytes()
        self.proxy.write_bytes(self.good)
        self.job = SimpleNamespace(engine="engine", port=3080, project="voiddeck", name="default",
            proxy=self.proxy, stamp="test", gateway=("volume", "voiddeck_gateway", False),
            mounts={"/workspace/code": ("volume", "voiddeck_scratch-code", True)},
            was_running=True, desktop={"Id":"desktop","State":{"Running":True,"Status":"running","StartedAt":"T"}},
            net={"Id":"net","State":{"Running":True,"Status":"running","StartedAt":"T"}},
            settings=lambda: {"proxy": self.proxy})
        self.before = "12:34:0:0:555"
        self.after = "12:34:1000:1000:755"

    def test_approval_and_races(self):
        self.use(patch.object(r, "validate_job", return_value=self.job))
        repair = self.use(patch.object(r, "fix_services"))
        self.use(patch.object(r, "inspect_instance", return_value=r.Report(errors=["down"], action="start")))
        self.assertEqual(r.run("default", True), 1)
        self.confirm.assert_not_called()
        self.lock.assert_not_called()
        self.confirm.side_effect = r.dep.Pause("cancelled")
        with self.assertRaises(r.dep.Pause):
            r.run("default", False)
        self.confirm.side_effect = lambda _: self.proxy.write_text("{}")
        with self.assertRaises(r.dep.Pause):
            r.run("default", False)
        repair.assert_not_called()

    def test_missing_dependencies(self):
        self.deps.side_effect = r.dep.Pause("not ready")
        self.assertEqual(r.run("default", True), 1)
        self.deps.assert_called_once_with(True)
        self.confirm.assert_not_called()
        self.docker.assert_not_called()

    def test_different_project_and_link(self):
        self.dc.return_value = "desktop\tdesktop\t" + str(self.path/"proxy")
        with self.assertRaises(r.dep.Pause):
            r.validate_job("default")
        os.link(self.proxy, self.path/"copy")
        with self.assertRaises(r.dep.Pause):
            r.config_files("default")

    def test_mode_policy(self):
        self.assertEqual(r.permission_target(self.before, "1000:1000"), self.after)
        for state in (None, "1:2:501:20:600", "1:2:0:0:4755", "1:2:0:1000:770", "unavailable"):
            self.assertIsNone(r.permission_target(state, "1000:1000"))
        self.assertIsNone(r.permission_target(self.before, "0:0"))

    def test_foreign_or_shared_volume(self):
        target = "/workspace/code"
        name = self.job.mounts[target][1]
        details = {"Name":name, "Driver":"local", "Options":None,
                   "Labels":{"com.docker.compose.project":"voiddeck", "com.docker.compose.volume":"scratch-code"}}
        for opt, users, allowed in ((None, "desktop", True), (None, "another\ndesktop", False),
                                    ({"type":"none","o":"bind"}, "desktop", False)):
            self.dc.side_effect = [json.dumps([dict(details, Options=opt)]), users]
            self.assertEqual(r.managed(self.job, target), allowed)
        for spec in (("bind", name, True), ("volume",name,False), ("volume","other_scratch-code",True)):
            self.job.mounts[target] = spec
            self.assertFalse(r.managed(self.job, target))

    def test_partial_failure_undo(self):
        change = self.use(patch.object(r, "change_root", side_effect=[None, r.dep.Pause("fault"), None]))
        self.use(patch.object(r, "access", return_value=True))
        self.job.mounts["/skills"] = ("volume", "voiddeck_scratch-skills", True)
        with self.assertRaises(r.dep.Pause):
            r.fix_permissions(self.job, {p:(self.before,self.after) for p in self.job.mounts})
        self.assertEqual(change.call_args_list[-1], call(self.job,"/workspace/code",self.after,self.before))
        self.assertTrue(next(self.path.glob("repair-*.json")).is_file())

    def test_valid_custom_proxy_is_never_replaced(self):
        self.proxy.write_text('{"custom":true}')
        self.assertFalse(r.damaged(self.proxy))
        self.assertIsNone(r.active_proxy(self.job))
        with self.assertRaises(r.dep.Pause):
            r.restore_proxy(self.job, "unavailable", r.signature(self.job))
        self.assertEqual(self.proxy.read_text(), '{"custom":true}')

    def test_restore_verified_bytes(self):
        self.use(patch.object(r, "validate_job", return_value=self.job))
        self.use(patch.object(r, "active_proxy", return_value=self.good))
        self.proxy.write_bytes(b"{broken")
        old = r.signature(self.job)
        with self.assertRaises(r.dep.Pause):
            r.restore_proxy(self.job, "changed", old)
        self.assertEqual(self.proxy.read_bytes(), b"{broken")
        r.restore_proxy(self.job, hashlib.sha256(self.good).hexdigest(), old)
        self.assertEqual(self.proxy.read_bytes(), self.good)
        self.assertEqual(next(self.path.glob("*.bak")).read_bytes(), b"{broken")
        self.assertNotIn("{broken", self.output.getvalue())

    def test_failed_backup_preserves_service(self):
        job = self.job
        job.preflight = Mock()
        job.unchanged = Mock()
        job.old, job.tag = "original", "snapshot"
        job.backup = Mock(side_effect=OSError("disk full"))
        self.dc.return_value = "false"
        with self.assertRaises(OSError):
            r.fix_services(job, "network")
        self.dc.assert_any_call("start", "desktop")
        self.assertFalse(any("net" in x.args for x in self.docker.call_args_list))

    def test_proxy_probe_never_forwards_credentials(self):
        sample = r.parse_proxy(self.good)
        sample.update(username="fixture")
        self.assertFalse(r.local_upstream("net", sample))
        self.dc.assert_not_called()
        self.assertIsNone(r.parse_proxy(b"{broken"))
        self.assertNotIn("fixture", self.output.getvalue())

    def test_no_repair_on_untrusted_state(self):
        report = r.Report(action="network", blocked=True)
        self.assertEqual(r.describe(report), "")
        report.blocked = False
        self.assertIn("备份", r.describe(report))

    def test_recheck_without_endless_retry(self):
        self.use(patch.object(r, "validate_job", return_value=self.job))
        fix = self.use(patch.object(r, "fix_services"))
        self.use(patch.object(r, "inspect_instance", return_value=r.Report(errors=["down"], action="desktop")))
        self.assertEqual(r.run("default", False), 1)
        fix.assert_called_once()
        self.confirm.assert_called_once()


if __name__ == "__main__":
    unittest.main(verbosity=2)
