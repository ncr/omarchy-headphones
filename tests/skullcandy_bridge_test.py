"""What skullcandy-bridge sends Skullcandy Crusher ANC 2, and what it prints.

    python -m unittest tests.skullcandy_bridge_test

Frozen session: tests/pins/skullcandy/crusher-anc-2.json. Every captured TX/RX
frame below is verbatim from docs/captures/skullcandy-crusher-anc-2.txt (serial
redacted, MAC masked). Synthetic damage and boundary cases are marked as such.
"""
import contextlib
import errno
import importlib.machinery
import importlib.util
import io
import os
import types
import unittest
from unittest import mock

from tests import harness

bridge = harness.load_bridge("skullcandy-bridge")

PROBE_PATH = os.path.join(harness.ROOT, "tools", "skullcandy_probe.py")
probe_loader = importlib.machinery.SourceFileLoader("skullcandy_probe", PROBE_PATH)
probe_spec = importlib.util.spec_from_loader("skullcandy_probe", probe_loader)
probe = importlib.util.module_from_spec(probe_spec)
probe_loader.exec_module(probe)

ADDRESS = "AA:BB:CC:00:00:05"
NAME = "Crusher ANC 2"
CAPTURE = os.path.join(harness.ROOT, "docs", "captures", "skullcandy-crusher-anc-2.txt")

TX_DEVINFO = b"AT.DEVINFO?\r\n"
TX_UIAUDIO = b"AT.UIAUDIO?\r\n"
TX_BATTERY = b"AT.SYSINFO=battery\r\n"
TX_ANC_ON = b"AT.UIAUDIO=anc,on\r\n"
TX_ANC_OFF = b"AT.UIAUDIO=anc,off\r\n"
TX_TR_ON = b"AT.UIAUDIO=transparency,on\r\n"
TX_TR_OFF = b"AT.UIAUDIO=transparency,off\r\n"

RX_DEVINFO = (
    b".DEVINFO:\r\n\ttype: headset\r\n\tgender: 0\r\n\tman: Skullcandy, Inc.\r\n"
    b"\tmodel: S6CAW\r\n\tswv: 1.0.0\r\n\tfwv: 5.1.0\r\n\thwv: 0.0.1\r\n"
    b"\trev: 800b888ec838641016a5676b3ef0553ac54c77c1\r\n\tsn: <REDACTED>\r\n"
    b"\tchip: ab1568\r\n\tmn: S6CAW-R740\r\nOK\r\n"
)
RX_OFF = (
    b".UIAUDIO:\r\naudio settings:\r\nanc: off\r\nmute: off\r\n"
    b"transparency: off\r\nspp: off\r\niap: off\r\nOK\r\n"
)
RX_ANC = (
    b".UIAUDIO:\r\naudio settings:\r\nanc: on\r\nmute: off\r\n"
    b"transparency: off\r\nspp: off\r\niap: off\r\nOK\r\n"
)
RX_AMBIENT = (
    b".UIAUDIO:\r\naudio settings:\r\nanc: off\r\nmute: off\r\n"
    b"transparency: on\r\nspp: off\r\niap: off\r\nOK\r\n"
)
RX_BAT_17 = b".SYSINFO: local: 17\r\nOK\r\n"
RX_BAT_18 = b".SYSINFO: local: 18\r\nOK\r\n"
RX_ACK_ANC_ON_1 = b".UIAUDIO:anc,on\r\n"
RX_ACK_OK = b"OK\r\n"
RX_ACK_ANC_OFF = b".UIAUDIO:anc,off\r\nOK\r\n"
RX_ACK_TR_ON = b".UIAUDIO:transparency,on\r\nOK\r\n"
RX_ACK_TR_OFF = b".UIAUDIO:transparency,off\r\nOK\r\n"
ASYNC_IDLE = b"Sink Status: BT_SINK_IDLE.\r\n"
ASYNC_STREAM = b"Sink Status: STREAMING.\r\n"


class Session(harness.Session):
    """Skullcandy session: 'device' feeds hex bytes, 'sent' records raw writes as hex."""

    def __init__(self, name=NAME):
        super().__init__(bridge)
        self.bridge = bridge.Bridge(None, ADDRESS, name, harness.FakeLoop())
        self.bridge.write = self.frames.append

    def device(self, spec):
        self.bridge.buffer += harness.hexbytes(spec)
        self.bridge.parse_buffer()

    def do_open(self):
        self.bridge.opened(-1)

    def do_readback(self):
        self.bridge.readback()


harness.pin_tests(globals(), "skullcandy-bridge", Session)


def only_timers(s, ms):
    s.glib.timers = [t for t in s.glib.timers if t[0] == ms]


class Evidence(unittest.TestCase):
    def test_every_frame_exists_in_capture(self):
        with open(CAPTURE) as handle:
            text = handle.read()
        flat = " ".join(text.split())
        for frame in (TX_DEVINFO, TX_UIAUDIO, TX_BATTERY, TX_ANC_ON, TX_ANC_OFF,
                      TX_TR_ON, TX_TR_OFF, RX_DEVINFO, RX_OFF, RX_ANC, RX_AMBIENT,
                      RX_BAT_17, RX_ACK_ANC_ON_1, RX_ACK_OK, RX_ACK_TR_ON,
                      RX_ACK_TR_OFF):
            with self.subTest(frame=frame[:24]):
                self.assertIn(frame.hex(" "), flat)
        self.assertIn(".SYSINFO: local: 18\\r\\nOK\\r\\n", text)
        self.assertIn("Sink Status: BT_SINK_IDLE.", text)
        self.assertIn("Sink Status: STREAMING.", text)

    def test_pin_uses_only_captured_frames(self):
        with open(CAPTURE) as handle:
            flat = " ".join(handle.read().split())
        for _path, pin in harness.pins_for("skullcandy-bridge"):
            self.assertEqual(pin["capture"], "docs/captures/skullcandy-crusher-anc-2.txt")
            for step in pin["steps"]:
                for key in ("device", "sent_last"):
                    if key in step:
                        self.assertIn(step[key], flat)
                for frame in step.get("sent", []):
                    self.assertIn(frame, flat)


class Parsing(unittest.TestCase):
    def test_devinfo_auth(self):
        lines = RX_DEVINFO.decode().splitlines()[:-1]
        self.assertTrue(bridge.is_skullcandy(lines))
        # Synthetic non-Skullcandy reply.
        other = [line.replace("Skullcandy, Inc.", "Other Corp") for line in lines]
        self.assertFalse(bridge.is_skullcandy(other))
        self.assertFalse(bridge.is_skullcandy([]))

    def test_uiaudio_modes(self):
        self.assertEqual(bridge.parse_uiaudio(RX_OFF.decode().splitlines()[:-1]), "off")
        self.assertEqual(bridge.parse_uiaudio(RX_ANC.decode().splitlines()[:-1]), "anc")
        self.assertEqual(bridge.parse_uiaudio(RX_AMBIENT.decode().splitlines()[:-1]), "ambient")

    # Synthetic malformed/contradictory replies.
    def test_uiaudio_rejects_contradictory_or_incomplete(self):
        self.assertIsNone(bridge.parse_uiaudio(["anc: on", "transparency: on"]))
        self.assertIsNone(bridge.parse_uiaudio(["anc: on"]))
        self.assertIsNone(bridge.parse_uiaudio(["transparency: off"]))
        self.assertIsNone(bridge.parse_uiaudio([]))

    def test_battery_exact_and_bounds(self):
        self.assertEqual(bridge.parse_battery([".SYSINFO: local: 17"]), 17)
        self.assertEqual(bridge.parse_battery([".SYSINFO: local: 18"]), 18)
        # Synthetic boundary values.
        self.assertEqual(bridge.parse_battery([".SYSINFO: local: 0"]), 0)
        self.assertEqual(bridge.parse_battery([".SYSINFO: local: 100"]), 100)
        self.assertIsNone(bridge.parse_battery([".SYSINFO: local: -1"]))
        self.assertIsNone(bridge.parse_battery([".SYSINFO: local: 101"]))
        self.assertIsNone(bridge.parse_battery([".SYSINFO: local: abc"]))
        self.assertIsNone(bridge.parse_battery([]))


class FramingAndFaults(unittest.TestCase):
    def ready_session(self, mode_rx=RX_AMBIENT, bat_rx=RX_BAT_17):
        s = Session()
        s.do_open()
        s.device(RX_DEVINFO.hex(" "))
        s.device(mode_rx.hex(" "))
        s.device(bat_rx.hex(" "))
        s.frames.clear()
        s.glib.timers.clear()
        return s

    def test_every_byte_split_of_captured_replies(self):
        for payload in (RX_DEVINFO, RX_ANC, RX_BAT_17):
            for cut in range(1, len(payload)):
                with self.subTest(size=len(payload), cut=cut):
                    s = Session()
                    s.do_open()
                    if payload == RX_DEVINFO:
                        s.device(payload[:cut].hex(" "))
                        self.assertFalse(s.bridge.authenticated)
                        s.device(payload[cut:].hex(" "))
                        self.assertTrue(s.bridge.authenticated)
                    elif payload == RX_ANC:
                        s.device(RX_DEVINFO.hex(" "))
                        s.device(payload[:cut].hex(" "))
                        self.assertIsNone(s.bridge.last_mode)
                        s.device(payload[cut:].hex(" "))
                        self.assertEqual(s.bridge.last_mode, "anc")
                    else:
                        s.device(RX_DEVINFO.hex(" "))
                        s.device(RX_AMBIENT.hex(" "))
                        s.device(payload[:cut].hex(" "))
                        self.assertIsNone(s.bridge.battery)
                        s.device(payload[cut:].hex(" "))
                        self.assertEqual(s.bridge.battery, 17)

    def test_real_split_ack_and_coalesced_reads(self):
        s = self.ready_session(RX_OFF)
        s.command("set anc")
        s.device(RX_ACK_ANC_ON_1.hex(" "))
        self.assertIsNotNone(s.bridge.inflight)
        # Coalesce OK + unsolicited Sink Status line.
        s.device((RX_ACK_OK + ASYNC_STREAM).hex(" "))
        self.assertIsNone(s.bridge.inflight)
        self.assertEqual(s.lines[-1]["mode"], "off")

    def test_async_sink_status_interleaved_does_not_corrupt_reply(self):
        s = Session()
        s.do_open()
        s.device((ASYNC_IDLE + RX_DEVINFO).hex(" "))
        self.assertTrue(s.bridge.authenticated)
        mixed = b".UIAUDIO:\r\n" + ASYNC_STREAM + b"anc: on\r\ntransparency: off\r\nOK\r\n"
        s.device(mixed.hex(" "))
        self.assertEqual(s.bridge.last_mode, "anc")

    # Synthetic damage.
    def test_oversized_buffer_resyncs(self):
        s = self.ready_session()
        s.bridge.enqueue(bridge.CMD_UIAUDIO, "uiaudio")
        s.bridge.buffer += b"X" * (bridge.MAX_BUFFER + 10)
        s.bridge.parse_buffer()
        self.assertEqual(bytes(s.bridge.buffer), b"")
        s.device(RX_ANC.hex(" "))
        self.assertEqual(s.bridge.last_mode, "anc")

    def test_non_skullcandy_devinfo_exits_3(self):
        s = Session()
        s.do_open()
        bad = RX_DEVINFO.replace(b"Skullcandy, Inc.", b"Wrong Vendor")
        s.device(bad.hex(" "))
        self.assertEqual(s.bridge.exit_code, bridge.EXIT_UNSUPPORTED)
        self.assertFalse(s.lines[-1]["modes"])

    def test_devinfo_error_exits_3(self):
        s = Session()
        s.do_open()
        s.device(b"ERROR\r\n".hex(" "))
        self.assertEqual(s.bridge.exit_code, bridge.EXIT_UNSUPPORTED)


class StateAndCommands(unittest.TestCase):
    def ready(self, mode_rx=RX_AMBIENT, bat_rx=RX_BAT_17):
        s = Session()
        s.do_open()
        s.device(RX_DEVINFO.hex(" "))
        s.device(mode_rx.hex(" "))
        s.device(bat_rx.hex(" "))
        s.frames.clear()
        s.glib.timers.clear()
        return s

    def test_set_off_uses_anc_off_from_anc(self):
        s = self.ready(RX_ANC)
        s.command("set off")
        self.assertEqual(s.frames, [TX_ANC_OFF])
        self.assertEqual(s.lines[-1]["mode"], "anc")
        s.device(RX_ACK_ANC_OFF.hex(" "))
        self.assertIn(bridge.READBACK_MS, s.timers)
        only_timers(s, bridge.READBACK_MS)
        s.fire()
        self.assertEqual(s.frames[-1], TX_UIAUDIO)
        s.device(RX_OFF.hex(" "))
        self.assertEqual(s.lines[-1]["mode"], "off")

    def test_set_off_uses_transparency_off_from_ambient(self):
        s = self.ready(RX_AMBIENT)
        s.command("set off")
        self.assertEqual(s.frames, [TX_TR_OFF])

    def test_set_off_from_off_sends_both_offs(self):
        s = self.ready(RX_OFF)
        s.command("set off")
        self.assertEqual(s.frames, [TX_ANC_OFF])
        s.device(RX_ACK_ANC_OFF.hex(" "))
        self.assertEqual(s.frames, [TX_ANC_OFF, TX_TR_OFF])

    def test_rapid_set_anc_then_off_uses_pending_target_not_stale_mode(self):
        s = self.ready(RX_AMBIENT)
        s.command("set anc")
        s.device((RX_ACK_ANC_ON_1 + RX_ACK_OK).hex(" "))
        # Still before readback: last_mode is stale "ambient", pending target is "anc".
        self.assertEqual(s.bridge.last_mode, "ambient")
        s.command("set off")
        self.assertEqual(s.frames, [TX_ANC_ON, TX_ANC_OFF])
        # Stale readback timer from first set must be ignored.
        first_rb = [t for t in s.glib.timers if t[0] == bridge.READBACK_MS][0]
        second_rb = [t for t in s.glib.timers if t[0] == bridge.READBACK_MS][1]
        s.device(RX_ACK_ANC_OFF.hex(" "))
        s.frames.clear()
        first_rb[1](*first_rb[2])
        self.assertEqual(s.frames, [])
        second_rb[1](*second_rb[2])
        self.assertEqual(s.frames, [TX_UIAUDIO])
        s.device(RX_OFF.hex(" "))
        self.assertEqual(s.lines[-1]["mode"], "off")
        self.assertIsNone(s.bridge.pending_target)

    def test_rapid_set_ambient_then_off_uses_transparency_off(self):
        s = self.ready(RX_ANC)
        s.command("set ambient")
        s.device(RX_ACK_TR_ON.hex(" "))
        s.command("set off")
        self.assertEqual(s.frames, [TX_TR_ON, TX_TR_OFF])

    def test_poll_updates_mode_and_battery_and_deduplicates(self):
        s = self.ready(RX_AMBIENT, RX_BAT_18)
        before = len(s.lines)
        self.assertTrue(s.bridge.poll())
        self.assertEqual(s.frames, [TX_UIAUDIO])
        s.device(RX_AMBIENT.hex(" "))
        self.assertEqual(s.frames, [TX_UIAUDIO, TX_BATTERY])
        s.device(RX_BAT_18.hex(" "))
        self.assertEqual(len(s.lines), before)
        # Battery drops by 1% on next poll.
        self.assertTrue(s.bridge.poll())
        s.device(RX_ANC.hex(" "))
        s.device(RX_BAT_17.hex(" "))
        self.assertEqual(s.lines[-1]["mode"], "anc")
        self.assertEqual(s.lines[-1]["battery"], {"headset": 17, "charging": []})

    def test_commands_before_first_mode_ignored(self):
        s = Session()
        s.do_open()
        s.device(RX_DEVINFO.hex(" "))
        s.frames.clear()
        s.command("set anc")
        self.assertEqual(s.frames, [])

    def test_unsupported_commands_send_nothing(self):
        s = self.ready()
        for cmd in ("set talkthru", "latency on", "latency off", "level 5", "voice on", "bogus", ""):
            s.command(cmd)
        self.assertEqual(s.frames, [])


class RunLoop(unittest.TestCase):
    def feed(self, s, *chunks):
        reads = list(chunks)

        def fake_read(_fd, _size):
            item = reads.pop(0)
            if isinstance(item, Exception):
                raise item
            return item

        with mock.patch.object(bridge.os, "read", side_effect=fake_read):
            result = None
            for _ in chunks:
                result = s.bridge.on_io(-1, bridge.GLib.IO_IN)
            return result

    def test_silence_timeout_via_timer_is_exit_3(self):
        s = Session()
        s.do_open()
        only_timers(s, bridge.FIRST_ANSWER_MS)
        s.fire()
        self.assertEqual(s.bridge.exit_code, bridge.EXIT_UNSUPPORTED)

    def test_devinfo_command_timeout_is_exit_3(self):
        s = Session()
        s.do_open()
        only_timers(s, bridge.COMMAND_TIMEOUT_MS)
        s.fire()
        self.assertEqual(s.bridge.exit_code, bridge.EXIT_UNSUPPORTED)

    def test_stale_command_timeout_does_not_cancel_next_command(self):
        s = Session()
        s.do_open()
        # seq 1 timer saved before devinfo completes.
        stale_cb = [t for t in s.glib.timers if t[0] == bridge.COMMAND_TIMEOUT_MS][0]
        s.device(RX_DEVINFO.hex(" "))
        self.assertEqual(s.bridge.inflight, (bridge.CMD_UIAUDIO, "uiaudio"))
        stale_cb[1](*stale_cb[2])
        self.assertEqual(s.bridge.inflight, (bridge.CMD_UIAUDIO, "uiaudio"))

    def test_eof_hup_oserror_write_error_exit_1(self):
        for kind in ("eof", "hup", "read_err"):
            s = Session()
            s.do_open()
            if kind == "eof":
                self.assertFalse(self.feed(s, b""))
            elif kind == "hup":
                self.assertFalse(s.bridge.on_io(-1, bridge.GLib.IO_HUP))
            else:
                self.assertFalse(self.feed(s, OSError(errno.ECONNRESET, "reset")))
            self.assertEqual(s.bridge.exit_code, bridge.EXIT_TRANSIENT)

        s = Session()
        s.bridge.write = bridge.Bridge.write.__get__(s.bridge)
        s.bridge.fd = 42
        with mock.patch.object(bridge.os, "write", side_effect=OSError(errno.EPIPE, "pipe")):
            s.bridge.write(TX_DEVINFO)
        self.assertEqual(s.bridge.exit_code, bridge.EXIT_TRANSIENT)

    def test_short_write_loops_until_complete(self):
        s = Session()
        s.bridge.write = bridge.Bridge.write.__get__(s.bridge)
        s.bridge.fd = 42
        parts = []

        def fake_write(_fd, data):
            piece = bytes(data[:4])
            parts.append(piece)
            return len(piece)

        with mock.patch.object(bridge.os, "write", side_effect=fake_write):
            s.bridge.write(TX_UIAUDIO)
        self.assertEqual(b"".join(parts), TX_UIAUDIO)

    def busy(self):
        return types.SimpleNamespace(get_dbus_message=lambda: "br-connection-busy")

    def test_busy_retry_and_cancel_on_stop(self):
        s = Session()
        b = bridge.Bridge(mock.Mock(), ADDRESS, NAME, harness.FakeLoop())
        b.device = mock.Mock()
        b.connect(0)
        for _ in range(bridge.CONNECT_ATTEMPTS):
            b.device.ConnectProfile.call_args.kwargs["error_handler"](self.busy())
            s.fire()
        self.assertEqual(b.device.ConnectProfile.call_count, bridge.CONNECT_ATTEMPTS)
        self.assertEqual(b.exit_code, bridge.EXIT_TRANSIENT)

        s2 = Session()
        b2 = bridge.Bridge(mock.Mock(), ADDRESS, NAME, harness.FakeLoop())
        b2.device = mock.Mock()
        b2.connect(0)
        b2.device.ConnectProfile.call_args.kwargs["error_handler"](self.busy())
        b2.finish(0)
        s2.fire()
        self.assertEqual(b2.device.ConnectProfile.call_count, 1)

    def test_late_and_duplicate_opened_closed_cleanly(self):
        b = bridge.Bridge(mock.Mock(), ADDRESS, NAME, mock.Mock())
        b.finish(0)
        with mock.patch.object(bridge.os, "close") as close:
            b.opened(9)
        close.assert_called_once_with(9)

        b2 = bridge.Bridge(mock.Mock(), ADDRESS, NAME, mock.Mock())
        b2.fd = 7
        with mock.patch.object(bridge.os, "close") as close:
            b2.opened(8)
        close.assert_called_once_with(8)

    def test_unregister_idempotent(self):
        b = bridge.Bridge(mock.Mock(), ADDRESS, NAME, mock.Mock())
        b.fd = 42
        b.manager = mock.Mock()
        b.registered = True
        with mock.patch.object(bridge.os, "close") as close:
            b.unregister()
            b.unregister()
        close.assert_called_once_with(42)
        b.manager.UnregisterProfile.assert_called_once()

    def test_closed_stdout_exits_0(self):
        real = harness.load_bridge("skullcandy-bridge")
        closed = mock.Mock(write=mock.Mock(side_effect=BrokenPipeError))
        with mock.patch.object(real.sys, "stdout", closed), \
                mock.patch.object(real.os, "_exit", side_effect=SystemExit) as leave:
            with self.assertRaises(SystemExit):
                real.emit({"modes": True})
        leave.assert_called_once_with(0)


class DevicePath(unittest.TestCase):
    def objects(self, *devices):
        managed = {path: {"org.bluez.Device1": {"Address": addr, "Connected": conn}}
                   for path, addr, conn in devices}
        manager = mock.Mock(GetManagedObjects=mock.Mock(return_value=managed))
        return mock.patch.object(bridge.dbus, "Interface", return_value=manager)

    def test_connected_adapter_wins(self):
        with self.objects(("/org/bluez/hci0/dev_A", ADDRESS, False),
                          ("/org/bluez/hci1/dev_A", ADDRESS, True)):
            self.assertEqual(bridge.find_device_path(mock.Mock(), ADDRESS.lower()),
                             "/org/bluez/hci1/dev_A")

    def test_fallback_to_first_when_none_connected(self):
        with self.objects(("/org/bluez/hci0/dev_A", ADDRESS, False)):
            self.assertEqual(bridge.find_device_path(mock.Mock(), ADDRESS),
                             "/org/bluez/hci0/dev_A")


class StdinAndArguments(unittest.TestCase):
    def test_stdin_split_coalesced_and_eof(self):
        s = Session()
        s.do_open()
        s.device(RX_DEVINFO.hex(" "))
        s.device(RX_AMBIENT.hex(" "))
        s.device(RX_BAT_17.hex(" "))
        s.frames.clear()
        chunks = [b"set a", b"nc\nset off\n"]
        with mock.patch.object(bridge.os, "read", side_effect=lambda _f, _n: chunks.pop(0)):
            s.bridge.on_stdin(0, bridge.GLib.IO_IN)
            s.bridge.on_stdin(0, bridge.GLib.IO_IN)
        self.assertEqual(s.frames, [TX_ANC_ON])
        self.assertEqual(list(s.bridge.queue), [(bridge.CMD_ANC_OFF, "set")])
        with mock.patch.object(bridge.os, "read", return_value=b""):
            self.assertFalse(s.bridge.on_stdin(0, bridge.GLib.IO_IN))
        self.assertEqual(s.bridge.exit_code, 0)

    def run_main(self, argv):
        lines = []
        with mock.patch.object(bridge.sys, "argv", ["skullcandy-bridge"] + argv), \
                mock.patch.object(bridge, "emit", lines.append):
            with self.assertRaises(SystemExit) as raised:
                bridge.main()
        return raised.exception.code, lines

    def test_bad_address_and_unknown_model_exit_4_without_dbus(self):
        for argv in ([], ["not-a-mac", NAME], [ADDRESS, "Other Headset"]):
            with mock.patch.object(bridge.dbus, "SystemBus") as bus:
                code, lines = self.run_main(argv)
            self.assertEqual(code, bridge.EXIT_SETUP, argv)
            self.assertFalse(lines[0]["modes"])
            bus.assert_not_called()

    def test_help_exits_0(self):
        with mock.patch.object(bridge.sys, "argv", ["skullcandy-bridge", "--help"]), \
                contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(bridge.main(), 0)
        self.assertIn("usage: skullcandy-bridge", out.getvalue())


class FakeProbeIO:
    def __init__(self, responses):
        self.responses = responses
        self.sent = []
        self.pending = bytearray()

    def write(self, data):
        cmd = data.decode("ascii").strip()
        self.sent.append(cmd)
        reply = self.responses.pop(0) if self.responses else b""
        if callable(reply):
            reply = reply(cmd)
        if reply is None:
            self._closed = True
            return
        self.pending += reply

    def read(self, _timeout):
        if getattr(self, "_closed", False):
            return None
        if not self.pending:
            return b""
        out = bytes(self.pending)
        self.pending.clear()
        return out


class ProbeBehavior(unittest.TestCase):
    def fake_clock(self):
        t = [0.0]

        def clock():
            t[0] += 0.1
            return t[0]

        return clock

    def test_read_only_sends_no_sets(self):
        io_dev = FakeProbeIO([RX_DEVINFO, RX_AMBIENT, RX_BAT_17])
        logs = []
        code = probe.run(io_dev, [], 0.0, logs.append, clock=self.fake_clock(), redact_sn=True)
        self.assertEqual(code, probe.EXIT_OK)
        self.assertEqual(io_dev.sent, ["AT.DEVINFO?", "AT.UIAUDIO?", "AT.SYSINFO=battery"])

    def test_cycle_restores_initial_mode(self):
        io_dev = FakeProbeIO([
            RX_DEVINFO, RX_AMBIENT, RX_BAT_17,
            RX_ACK_ANC_ON_1 + RX_ACK_OK, RX_ANC,
            RX_ACK_TR_ON, RX_AMBIENT,
        ])
        logs = []
        code = probe.run(io_dev, ["anc"], 0.0, logs.append, clock=self.fake_clock())
        self.assertEqual(code, probe.EXIT_OK)
        self.assertEqual(io_dev.sent[-2:], ["AT.UIAUDIO=transparency,on", "AT.UIAUDIO?"])

    def test_unknown_initial_mode_aborts_without_writes(self):
        io_dev = FakeProbeIO([RX_DEVINFO, b"ERROR\r\n", RX_BAT_17])
        logs = []
        code = probe.run(io_dev, ["anc"], 0.0, logs.append, clock=self.fake_clock())
        self.assertEqual(code, probe.EXIT_NO_INITIAL)
        self.assertNotIn("AT.UIAUDIO=anc,on", io_dev.sent)

    def test_disconnect_during_cycle_reports_restore_failed(self):
        io_dev = FakeProbeIO([RX_DEVINFO, RX_AMBIENT, RX_BAT_17, None])
        logs = []
        code = probe.run(io_dev, ["anc"], 0.0, logs.append, clock=self.fake_clock())
        self.assertEqual(code, probe.EXIT_NOT_RESTORED)
        self.assertTrue(any("RESTORE FAILED" in line for line in logs))

    def test_glued_trailing_bytes_preserved_across_queries(self):
        io_dev = FakeProbeIO([RX_DEVINFO + RX_AMBIENT[:10], RX_AMBIENT[10:], RX_BAT_17])
        logs = []
        code = probe.run(io_dev, [], 0.0, logs.append, clock=self.fake_clock())
        self.assertEqual(code, probe.EXIT_OK)
        self.assertTrue(any("parsed mode=ambient" in line for line in logs))


if __name__ == "__main__":
    unittest.main()
