"""What jbl-bridge tells btgatt-client for the TUNE230NC TWS.

    python -m unittest tests.jbl_bridge_test

The frozen session is tests/pins/jbl/tune230nc-tws.json. This bridge speaks
to the earbuds through btgatt-client, so what it "sends" is the lines it
writes to that child's stdin — register-notify and write-value commands, the
frames spelled out byte by byte — and what it "receives" is the child's
output lines. The child is a fake with a queue for its stdout; the bridge's
own reader thread runs as it does live, and start() runs on a thread of its
own so the pin can answer it mid-way, in the order the hardware would.

No hardware and no child process: the bridge's effects on the world are the
lines it tells the child, emit(), and the two support-file writes, and all
of them are captured. The record of silent models is tested on a second copy of
the bridge, against a file in a temporary directory.
"""
import contextlib
import io
import json
import queue
import os
import subprocess
import sys
import tempfile
import threading
import time
import types
import unittest
from unittest import mock

from tests import harness

bridge_module = harness.load_bridge("jbl-bridge")


class FakeClient:
    """btgatt-client as the bridge sees it: a stdin to write, a stdout to read."""

    def __init__(self, told):
        self.told = told
        self.queue = queue.Queue()
        self.returncode = None
        self.stdin = self
        self.stdout = self

    def write(self, text):
        self.told.append(text.rstrip("\n"))

    def flush(self):
        pass

    def readline(self):
        return self.queue.get()

    def poll(self):
        return self.returncode

    def wait(self, timeout=None):
        self.returncode = 0
        self.queue.put("")
        return 0

    def kill(self):
        self.wait()


class Session(harness.Session):
    """A JBL session. "device" in a pin is one output line of btgatt-client.
    "sent" is every line the bridge wrote to btgatt-client. "start" runs the
    bridge's opening conversation on a thread; "wait_start" joins it, after
    which state "start_code" is what it returned (null to carry on)."""

    def __init__(self, model_id="0x1234"):
        super().__init__(bridge_module)
        self.support = []
        self.client = None
        self.thread = None
        self.start_code = "not started"
        self.processed = threading.Semaphore(0)

        def popen(*_args, **_kwargs):
            self.client = FakeClient(self.frames)
            return self.client

        bridge_module.subprocess = types.SimpleNamespace(
            Popen=popen, PIPE=subprocess.PIPE, STDOUT=subprocess.STDOUT,
            TimeoutExpired=subprocess.TimeoutExpired)
        # The gaps between frames are the earbuds' business, not the test's.
        bridge_module.time = types.SimpleNamespace(sleep=lambda _s: None)
        bridge_module.remember_answered = lambda model: self.support.append(("answered", model))
        bridge_module.record_miss = lambda model: self.support.append(("miss", model))

        self.bridge = bridge_module.Bridge("48:B4:41:00:00:01", model_id)
        original = self.bridge.on_client_line

        def on_client_line(line):
            try:
                original(line)
            finally:
                self.processed.release()

        self.bridge.on_client_line = on_client_line

    def device(self, line):
        self.client.queue.put(line + "\n")
        if not self.processed.acquire(timeout=2):
            raise AssertionError("the bridge did not read %r" % line)

    def command(self, line):
        self.bridge.run_command(line)

    def do_start(self):
        def run():
            self.start_code = self.bridge.start()
        self.thread = threading.Thread(target=run, daemon=True)
        self.thread.start()

    def do_wait_start(self):
        self.thread.join(5)
        if self.thread.is_alive():
            raise AssertionError("start() did not return")

    def wait_sent(self, count):
        deadline = time.monotonic() + 2
        while len(self.frames) < count and time.monotonic() < deadline:
            time.sleep(0.005)
        super().wait_sent(count)

    @property
    def sent(self):
        return list(self.frames)

    def state(self, name):
        if name == "start_code":
            return self.start_code
        return super().state(name)

    def close(self):
        self.bridge.finish(0)
        self.bridge.stop()
        if self.thread is not None:
            self.thread.join(2)
        os.close(self.bridge.wake_read)
        os.close(self.bridge.wake_write)


harness.pin_tests(globals(), "jbl-bridge", Session)

DISCOVERED = "GATT discovery procedures complete"
REGISTERED = "Registered notify handler"


class Silent(unittest.TestCase):
    def test_no_report_records_a_miss_and_parks_the_model(self):
        bridge_module.ANSWER_TIMEOUT = 0.05
        try:
            s = Session()
            self.addCleanup(s.close)
            s.device("Connecting to device... Done")
            s.device(DISCOVERED)
            s.do_start()
            s.wait_sent(1)
            s.device(REGISTERED)
            s.do_wait_start()
        finally:
            bridge_module.ANSWER_TIMEOUT = 12
        self.assertEqual(s.start_code, bridge_module.EXIT_UNSUPPORTED)
        self.assertEqual(s.support, [("miss", "0x1234")])
        self.assertEqual(s.lines[-1]["modes"], False)

    def test_a_refused_link_is_transient_and_records_nothing(self):
        s = Session()
        self.addCleanup(s.close)
        s.device("Failed to connect: Connection refused (111)")
        self.assertEqual(s.bridge.exit_code, bridge_module.EXIT_TRANSIENT)
        self.assertEqual(s.support, [])


class RememberedSilence(unittest.TestCase):
    """What mode-support.json says about a model, and how long it holds.

    The entries are synthetic: they are this bridge's own file, not anything a
    device sent. "ffffff" stands for a model with no row in MODELS.
    """

    DEFAULT = ["0x000c", "0x0010"]

    def setUp(self):
        self.module = harness.load_bridge("jbl-bridge")
        self.module.STATE_DIR = self.enterContext(tempfile.TemporaryDirectory())
        self.module.SUPPORT_FILE = os.path.join(self.module.STATE_DIR, "mode-support.json")

    def write(self, entries):
        with open(self.module.SUPPORT_FILE, "w") as handle:
            json.dump(entries, handle)

    def read(self):
        with open(self.module.SUPPORT_FILE) as handle:
            return json.load(handle)

    def run_main(self, *arguments):
        """main() as the shell starts it: the exit code, its lines, and whether
        it got as far as opening a link."""
        opened = []

        def refuse(*args):
            opened.append(args)
            raise OSError("no link in a test")

        self.module.arm_parent_death_signal = lambda: None
        self.module.Bridge = refuse
        out = io.StringIO()
        with mock.patch.object(sys, "argv", ["jbl-bridge", *arguments]), \
                mock.patch.object(self.module.shutil, "which", return_value="/bin/true"), \
                contextlib.redirect_stdout(out), self.assertRaises(SystemExit) as ended:
            self.module.main()
        lines = [json.loads(line) for line in out.getvalue().splitlines()]
        return ended.exception.code, lines, bool(opened)

    def test_three_misses_retire_a_silent_model_for_good(self):
        for misses in (1, 2):
            self.module.record_miss("ffffff")
            self.assertFalse(self.module.given_up("ffffff"), misses)
        self.module.record_miss("ffffff")
        self.assertTrue(self.module.given_up("ffffff"))
        self.assertEqual(self.read()["ffffff"],
                         {"handles": self.DEFAULT, "misses": 3, "supported": False})

    def test_a_retired_model_exits_3_without_opening_a_link(self):
        self.write({"ffffff": {"handles": self.DEFAULT, "misses": 3, "supported": False}})
        code, lines, opened = self.run_main("48:B4:41:00:00:01", "ffffff")
        self.assertEqual(code, self.module.EXIT_UNSUPPORTED)
        self.assertFalse(opened)
        self.assertEqual([line["modes"] for line in lines], [False])

    def test_an_old_entry_still_retires_a_model_without_a_row(self):
        for entry in ({"misses": 3, "supported": False}, False):
            self.write({"ffffff": entry})
            self.assertTrue(self.module.given_up("ffffff"), entry)

    def test_a_model_that_gained_a_row_is_asked_again(self):
        # Every version wrote this for a model it had no row for.
        self.write({"ea59a0": {"misses": 3, "supported": False}})
        self.assertFalse(self.module.given_up("ea59a0"))
        _code, _lines, opened = self.run_main("48:B4:41:00:00:01", "ea59a0")
        self.assertTrue(opened)

    def test_the_count_starts_over_on_new_handles_and_retires_again(self):
        self.write({"ea59a0": {"misses": 3, "supported": False}})
        self.module.record_miss("ea59a0")
        self.assertEqual(self.read()["ea59a0"],
                         {"handles": ["0xa205", "0xa202"], "misses": 1})
        self.module.record_miss("ea59a0")
        self.module.record_miss("ea59a0")
        self.assertTrue(self.module.given_up("ea59a0"))

    def test_a_model_that_answered_is_never_given_up(self):
        self.write({"ea59a0": {"supported": True}, "ffffff": True})
        for model in ("ea59a0", "ffffff"):
            for _ in range(4):
                self.module.record_miss(model)
            self.assertFalse(self.module.given_up(model), model)

    def test_no_model_id_or_no_record_costs_a_probe(self):
        self.assertFalse(self.module.given_up("ffffff"))
        self.write({"": {"misses": 3, "supported": False}})
        self.assertFalse(self.module.given_up(""))


if __name__ == "__main__":
    unittest.main()
