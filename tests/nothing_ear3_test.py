"""Nothing Ear (3): channel, capture replay and lifecycle, on the owner's capture.

    python -m unittest tests.nothing_ear3_test

Incoming bytes come from docs/captures/nothing-ear-3.txt, never from the
bridge's encoder. The device-info answer is left out of the replay: its
serial is redacted and its CRC dropped. Socket errors, clock progression and
CRC damage are synthetic fault injection, marked where they appear.
"""
import pathlib
import unittest
from unittest.mock import patch

from tests import harness
from tests.nothing_cmf_test import Socket, captured

bridge = harness.load_bridge("nothing-bridge")
ADDRESS = "2C:BE:EE:6C:EE:92"
NAME = "Nothing Ear (3)"
CAPTURE = pathlib.Path(harness.ROOT) / "docs/captures/nothing-ear-3.txt"
ROWS = captured(CAPTURE)


def rx_ear3(command, direction, payload):
    """A full captured Ear (3) frame, with its own header and CRC."""
    for _, flow, raw in ROWS:
        if (flow == "<-" and raw[3:5] == bytes((command, direction))
                and raw[8:8 + int.from_bytes(raw[5:7], "little")] == bytes.fromhex(payload)):
            return raw
    raise AssertionError("response absent from the Ear (3) capture: %02x %02x %s"
                         % (command, direction, payload))


def outgoing():
    return [raw for _, flow, raw in ROWS if flow == "->"]


class Ear3CaptureReplay(unittest.TestCase):
    """Every control, battery shape and unsolicited report the owner's buds sent."""

    def setUp(self):
        self.lines, self.cached = [], []
        for name, value in (("emit", self.lines.append),
                            ("write_case_cache", lambda address, level: self.cached.append(level)),
                            ("read_case_cache", lambda address: None)):
            patcher = patch.object(bridge, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.device = bridge.Bridge(ADDRESS, NAME)
        self.device.sock = Socket()

    def feed(self, *frames):
        for raw in frames:
            self.device.buffer += raw
            for frame in bridge.take_frames(self.device.buffer):
                self.device.on_frame(*frame)

    def start_in_transparency(self):
        # The session's own initial read: transparency (level byte adaptive),
        # left and right 60%, low latency off.
        self.feed(rx_ear3(0x07, 0x40, "02 02 3c 03 3c"),
                  rx_ear3(0x1e, 0x40, "01 07 00 02 04 00"),
                  rx_ear3(0x41, 0x40, "02"))
        self.assertEqual(self.lines[-1]["mode"], "ambient")
        self.assertEqual(self.lines[-1]["ancLevel"], "adaptive")
        self.assertFalse(self.lines[-1]["latency"])

    def test_every_ear3_frame_has_valid_framing(self):
        self.assertEqual(len(ROWS), 83)
        for number, _, raw in ROWS:
            with self.subTest(line=number):
                buffer = bytearray(raw)
                self.assertEqual(len(bridge.take_frames(buffer)), 1)
                self.assertEqual(buffer, b"")

    def test_every_reply_survives_every_split_and_joined_stream(self):
        replies = [raw for _, flow, raw in ROWS if flow == "<-"]
        expected_stream = []
        for raw in replies:
            expected = bridge.take_frames(bytearray(raw))
            expected_stream.extend(expected)
            for cut in range(1, len(raw)):
                with self.subTest(frame=raw.hex(), cut=cut):
                    buffer = bytearray(raw[:cut])
                    self.assertEqual(bridge.take_frames(buffer), [])
                    buffer += raw[cut:]
                    self.assertEqual(bridge.take_frames(buffer), expected)
                    self.assertEqual(buffer, b"")
        buffer = bytearray(b"".join(replies))
        self.assertEqual(bridge.take_frames(buffer), expected_stream)
        self.assertEqual(buffer, b"")

    def test_ear3_noise_controls_in_the_devices_own_order(self):
        # The buds announce the change (E0 03), then ack (70 0F); the
        # read-back answer repeats the state and must not print it twice.
        self.start_in_transparency()
        cases = [
            ("set off", "01 05 00", "01 05 00 02 04 00", "off", "adaptive"),
            ("set ambient", "01 07 00", "01 07 00 02 04 00", "ambient", "adaptive"),
            ("set anc", "01 04 00", "01 04 00 02 04 00", "anc", "adaptive"),
            ("level low", "01 03 00", "01 03 00 02 03 00", "anc", "low"),
            ("level mid", "01 02 00", "01 02 00 02 02 00", "anc", "mid"),
            ("level high", "01 01 00", "01 01 00 02 01 00", "anc", "high"),
            ("level adaptive", "01 04 00", "01 04 00 02 04 00", "anc", "adaptive"),
        ]
        for command, payload, answer, mode, level in cases:
            with self.subTest(command=command):
                before = len(self.lines)
                self.device.command(command)
                sent = self.device.sock.sent[-1]
                self.assertIn(sent, outgoing())
                self.assertEqual(sent[3:5], bytes((0x0f, 0xf0)))
                self.assertEqual(sent[8:-2], bytes.fromhex(payload))
                self.assertEqual(len(self.lines), before)  # sending alone shows nothing
                self.feed(rx_ear3(0x03, 0xe0, payload))
                self.device.readback_at = None  # so only the ack can schedule it
                self.feed(rx_ear3(0x0f, 0x70, "00"))
                self.assertIsNotNone(self.device.readback_at)
                self.device.readback()
                self.assertEqual(self.device.sock.sent[-2:], [
                    rx for rx in outgoing() if rx[3:5] == bytes((0x1e, 0xc0))][:1]
                    + [rx for rx in outgoing() if rx[3:5] == bytes((0x41, 0xc0))][:1])
                self.feed(rx_ear3(0x1e, 0x40, answer))
                self.assertEqual(len(self.lines), before + 1)
                self.assertEqual(self.lines[-1]["mode"], mode)
                self.assertEqual(self.lines[-1]["ancLevel"], level)

    def test_ear3_low_latency_is_what_the_read_back_says(self):
        self.start_in_transparency()
        for value, byte in (("on", "01"), ("off", "02")):
            with self.subTest(latency=value):
                before = len(self.lines)
                self.device.command("latency " + value)
                sent = self.device.sock.sent[-1]
                self.assertIn(sent, outgoing())
                self.assertEqual(sent[3:5], bytes((0x40, 0xf0)))
                self.assertEqual(sent[8:-2], bytes.fromhex(byte))
                self.device.readback_at = None  # so only the ack can schedule it
                self.feed(rx_ear3(0x40, 0x70, ""))  # the Ear (3) ack has no payload
                self.assertEqual(len(self.lines), before)
                self.assertIsNotNone(self.device.readback_at)
                self.device.readback()
                self.feed(rx_ear3(0x41, 0x40, byte))
                self.assertEqual(self.lines[-1]["latency"], value == "on")
                self.assertEqual(len(self.lines), before + 1)

    def test_ear3_case_battery_and_staleness(self):
        self.start_in_transparency()
        self.assertNotIn("case", self.lines[-1]["battery"])
        # Left bud into the case, lid open: the case reports itself.
        self.feed(rx_ear3(0x01, 0xe0, "03 02 3c 03 3c 04 50"))
        battery = self.lines[-1]["battery"]
        self.assertEqual((battery["left"], battery["right"], battery["case"]), (60, 60, 80))
        self.assertFalse(battery["caseStale"])
        self.assertEqual(self.cached, [80])
        # Lid closed: the left bud drops off and the case goes quiet.
        self.feed(rx_ear3(0x07, 0x40, "01 03 3c"))
        battery = self.lines[-1]["battery"]
        self.assertNotIn("left", battery)
        self.assertEqual((battery["right"], battery["case"]), (60, 80))
        self.assertTrue(battery["caseStale"])
        # Back in the ear: both buds, the last case reading kept and dimmed.
        self.feed(rx_ear3(0x01, 0xe0, "02 02 3c 03 37"))
        battery = self.lines[-1]["battery"]
        self.assertEqual((battery["left"], battery["right"], battery["case"]), (60, 55, 80))
        self.assertTrue(battery["caseStale"])
        self.assertEqual(battery["charging"], [])

    def test_ear3_unknown_reports_change_nothing(self):
        self.start_in_transparency()
        count = len(self.lines)
        # E0 02 (per-part status) and E0 0E (the address, reversed) arrive
        # around the case; the bridge does not parse either.
        self.feed(rx_ear3(0x02, 0xe0, "03 02 81 03 84 04 01"),
                  rx_ear3(0x02, 0xe0, "03 02 02 03 84 04 01"),
                  rx_ear3(0x0e, 0xe0, "00 92 ee 6c ee be 2c 01"),
                  rx_ear3(0x29, 0x40, "00"))
        self.assertEqual(len(self.lines), count)

    def test_ear3_unsolicited_reports_dedup_and_crc_recovery(self):
        # The touch window: pinch-and-hold cycles transparency and adaptive.
        self.start_in_transparency()
        self.feed(rx_ear3(0x03, 0xe0, "01 04 00"))
        self.assertEqual((self.lines[-1]["mode"], self.lines[-1]["ancLevel"]), ("anc", "adaptive"))
        count = len(self.lines)
        self.feed(rx_ear3(0x03, 0xe0, "01 04 00"))
        self.assertEqual(len(self.lines), count)
        damaged = bytearray(rx_ear3(0x03, 0xe0, "01 07 00"))
        damaged[-1] ^= 0xff  # Synthetic CRC damage, not owner evidence.
        self.feed(bytes(damaged))
        self.assertEqual(len(self.lines), count)
        self.feed(rx_ear3(0x03, 0xe0, "01 07 00"))
        self.assertEqual(self.lines[-1]["mode"], "ambient")
        self.assertEqual(len(self.lines), count + 1)


class Ear3Lifecycle(unittest.TestCase):
    def run_device(self, incoming=()):
        sock, lines, clock = Socket(incoming), [], [0.0]
        with patch.object(bridge, "read_case_cache", return_value=None):
            device = bridge.Bridge(ADDRESS, NAME)

        def connect():
            device.sock = sock
            return True

        def select(readers, *_):
            clock[0] += 1  # Synthetic clock: one second per loop turn.
            if clock[0] > 20:
                raise AssertionError("loop failed to terminate")
            return ([sock] if sock.incoming else [], [], [])

        with patch.object(device, "connect", connect), \
             patch.object(bridge, "emit", lines.append), \
             patch.object(bridge, "write_case_cache", lambda *_: None), \
             patch.object(bridge.time, "monotonic", lambda: clock[0]), \
             patch.object(bridge.select, "select", select):
            result = device.run()
            device.close()
        return device, sock, lines, result

    def test_silence_expires_and_the_queries_are_the_captured_ones(self):
        device, sock, lines, result = self.run_device()
        self.assertEqual(result, bridge.EXIT_UNSUPPORTED)
        self.assertEqual(sock.sent[:4], outgoing()[:4])
        self.assertFalse(device.info_seen)
        self.assertEqual(len(lines), 1)
        self.assertFalse(lines[0]["modes"])
        self.assertTrue(sock.closed)
        self.assertIsNone(device.sock)

    def test_eof_is_transient_and_a_fresh_bridge_recovers_from_its_reports(self):
        first, old_sock, old_lines, result = self.run_device([
            rx_ear3(0x1e, 0x40, "01 01 00 02 01 00"), b""])  # Synthetic EOF.
        self.assertEqual(result, bridge.EXIT_TRANSIENT)
        self.assertTrue(old_sock.closed)
        self.assertIsNone(first.sock)
        snapshot = list(old_lines)
        second, _, lines, _ = self.run_device([
            rx_ear3(0x07, 0x40, "02 02 3c 03 37"),
            rx_ear3(0x1e, 0x40, "01 07 00 02 04 00"), b""])
        self.assertEqual(lines[0]["mode"], "ambient")
        self.assertEqual(lines[0]["battery"]["right"], 55)
        self.assertEqual(second.level, "adaptive")
        self.assertEqual(first.level, "high")
        self.assertEqual(old_lines, snapshot)


class Ear3Channel(unittest.TestCase):
    def setUp(self):
        # CI Python may omit Bluetooth constants. All sockets here are fake.
        constants = patch.multiple(bridge.socket, AF_BLUETOOTH=31,
                                   BTPROTO_RFCOMM=3, create=True)
        constants.start()
        self.addCleanup(constants.stop)

    def connect(self, name, successes):
        attempts, sockets = [], []

        class Candidate(Socket):
            def __init__(self, *_):
                super().__init__()
                sockets.append(self)

            def settimeout(self, _):
                pass

            def setblocking(self, _):
                pass

            def connect(self, target):
                channel = target[1]
                attempts.append(channel)
                if (channel, attempts.count(channel)) not in successes:
                    raise OSError(111, "Connection refused")

        with patch.object(bridge.socket, "socket", Candidate), \
             patch.object(bridge.time, "sleep") as sleep, \
             patch.object(bridge, "read_case_cache", return_value=None), \
             patch.object(bridge, "emit"):
            device = bridge.Bridge(ADDRESS, name)
            result = device.connect()
        return device, result, attempts, sockets, sleep.call_count

    def test_ear_3_uses_only_15_including_retry(self):
        # Synthetic refusals: the owner's buds answered 15 on the first try.
        for name in (NAME, "Ear (3)", " NOTHING EAR (3) "):
            with self.subTest(name=name):
                device, ok, tried, sockets, sleeps = self.connect(name, {(15, 2), (28, 1)})
                self.assertTrue(ok)
                self.assertEqual(tried, [15, 15])
                self.assertEqual(device.channel, 15)
                self.assertTrue(sockets[0].closed)
                self.assertFalse(sockets[1].closed)
                self.assertEqual(sleeps, 1)


if __name__ == "__main__":
    unittest.main()
