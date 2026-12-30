"""Tests for jblrtk-bridge (JBL Tune 520BT over BlueZ D-Bus GATT)."""
import json
import os
import subprocess
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import harness

bridge = harness.load_bridge("jblrtk-bridge")


class Session(harness.Session):
    """Harness adapter for jblrtk-bridge.Session.

    "device" is a hex notification string from excelpoint.com RX (0x0012).
    "sent" captures every outgoing TX frame (0x0016) as lowercase spaced hex.
    """

    def __init__(self, name="JBL Tune 520BT"):
        super().__init__(bridge)
        self.bridge = bridge.Session(
            name,
            lambda bs: self.frames.append(bytes(bs)),
            self.lines.append,
            lambda ms, fn: self.glib.timeout_add(ms, fn),
            mtu=512,
        )
        self.bridge.start()

    def device(self, hex_frame):
        self.bridge.on_notify(harness.hexbytes(hex_frame))

    def command(self, line):
        self.bridge.on_command(line)


class JblRtkPinTests(unittest.TestCase):
    def test_pins(self):
        for path, pin in harness.pins_for("jblrtk"):
            with self.subTest(pin=os.path.basename(path)):
                harness.run_pin(self, Session(pin.get("model", "JBL Tune 520BT")), pin, path)


class JblRtkBehaviorTests(unittest.TestCase):
    def test_ignores_data_and_commands_before_handshake(self):
        s = Session()
        self.assertEqual(s.sent, ["aa 9b 02 01 01"])
        s.device("aa 25 0d 01 ff 00 ff 23 ff ff ff ff ff ff ff ff")
        s.command("voiceaware 2")
        self.assertEqual(s.lines, [])
        self.assertEqual(s.sent, ["aa 9b 02 01 01"])

    def test_synthetic_charging_and_out_of_range_battery(self):
        s = Session()
        s.device("aa 9b 03 02 01 00")
        s.device("aa 25 0d 01 ff 01 ff 23 ff ff ff ff ff ff ff ff")
        self.assertEqual(s.lines[-1]["battery"], {"headset": 35, "charging": ["headset"]})
        count = len(s.lines)
        s.device("aa 25 0d 01 ff 00 ff ff ff ff ff ff ff ff ff ff")
        self.assertEqual(len(s.lines), count)

    def test_malformed_and_truncated_frames_ignored(self):
        s = Session()
        s.device("aa 9b 03 02 01 00")
        count = len(s.lines)
        for bad in ("", "bb 9b 01 00", "aa 25 0d 01", "aa a6 1a 00 04 01"):
            s.device(bad)
        self.assertEqual(len(s.lines), count)

    def test_unsupported_commands_send_no_frames(self):
        s = Session()
        s.device("aa 9b 03 02 01 00")
        while s.timers:
            s.fire()
        before = len(s.sent)
        for bad in ("set anc", "smartaudio bogus", "smartaudio audio", "balance 70", "balance 130",
                    "autooff 15", "eq missing", "voiceaware 5"):
            s.command(bad)
        self.assertEqual(len(s.sent), before)

    def test_eq_write_requires_design_curve_and_produces_two_parts(self):
        s = Session()
        s.device("aa 9b 03 02 01 00")
        while s.timers:
            s.fire()
        before = len(s.sent)
        s.command("eq off")
        self.assertEqual(len(s.sent), before)
        s.device("aa a6 1a 00 04 01 02 00 ca 37 00 3e fe e0 81 25 78 00 20 c3 95 69 01 40 86 c1 e1 2e 20 83")
        s.device("aa a6 16 00 04 01 02 01 da f1 0a b0 84 25 30 11 80 82 da 4d 04 40 06 f1 d1 07")
        s.command("eq off")
        while s.timers:
            s.fire()
        added = s.sent[before + 1:]
        self.assertEqual(len(added), 3)
        self.assertTrue(added[0].startswith("aa a6 f2 01 03 01 02 00"))
        self.assertTrue(added[1].startswith("aa a6 13 01 03 01 02 01"))
        self.assertEqual(added[2], "aa a6 02 01 ff")

    def test_parse_harman_curve_rejects_short_and_parses_default(self):
        self.assertIsNone(bridge.parse_harman_curve(b"\x00\x01"))
        default = bridge.parse_harman_curve(b"\x00")
        self.assertEqual(default["category"], 0)
        self.assertEqual(len(default["bands"]), 10)

    def test_setup_validation(self):
        script = os.path.join(harness.ROOT, "jblrtk-bridge")
        for args in (["not-an-addr", "JBL Tune 520BT"], ["69:54:A9:87:E4:18", "Unknown Model"]):
            proc = subprocess.run([sys.executable, script] + args, capture_output=True, text=True)
            self.assertEqual(proc.returncode, 4)
            self.assertEqual(json.loads(proc.stdout.strip())["modes"], False)


if __name__ == "__main__":
    unittest.main()
