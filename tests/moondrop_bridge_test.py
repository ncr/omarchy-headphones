"""What moondrop-bridge sends Moondrop Space Travel 2, and what it prints.

    python -m unittest tests.moondrop_bridge_test

The frozen session is tests/pins/moondrop/space-travel-2.json. The frames here
are verbatim what a Moondrop Space Travel 2 sent
(docs/captures/moondrop-space-travel-2.txt), and the first test checks that
each of them is in that capture: the three answers to the mode get (1003 ->
1103) and the outgoing get and set frames. Beyond the pin: the framing against
those frames, synthetic damage and boundary cases (marked as such), the run
loop through the scheduled timers, socket callbacks and a fake BlueZ, stdin
handling, and CLI argument validation.

No hardware and no socket: the bridge's effects on the world are write(),
emit() and the file descriptor callbacks, and all of them are captured.
"""
import contextlib
import errno
import io
import os
import types
import unittest
from unittest import mock

from tests import harness

bridge = harness.load_bridge("moondrop-bridge")

ADDRESS = "AA:BB:CC:00:00:03"
NAME = "Space Travel 2"
CAPTURE = os.path.join(harness.ROOT, "docs", "captures", "moondrop-space-travel-2.txt")

# Answers to the mode get (1003): off, anc, transparency (ambient).
OFF = bytes.fromhex("ff 04 00 04 00 1d 11 03 00 01 00 00")
ANC = bytes.fromhex("ff 04 00 04 00 1d 11 03 01 01 00 00")
AMBIENT = bytes.fromhex("ff 04 00 04 00 1d 11 03 02 01 00 00")
# What the bridge sends.
GET = bytes.fromhex("ff 04 00 00 00 1d 10 03")
SET = {"off": bytes.fromhex("ff 04 00 01 00 1d 10 04 01"),
       "anc": bytes.fromhex("ff 04 00 01 00 1d 10 04 02"),
       "ambient": bytes.fromhex("ff 04 00 01 00 1d 10 04 04")}

# Synthetic frames: valid GAIA V3 framing for other features / PDU types.
OTHER_RESPONSE = bytes.fromhex("ff 04 00 01 00 1d 0b 02 3f")
NOTIFICATION = bytes.fromhex("ff 04 00 04 00 1d 10 83 01 01 00 00")
ERROR_REPLY = bytes.fromhex("ff 04 00 01 00 1d 11 83 02")


class Session(harness.Session):
    """A Moondrop session. "device" in a pin is bytes as hex, fed through the
    bridge's framer. "sent" is every whole frame the bridge wrote, as hex.
    "open" is the channel coming up, which asks for the mode and schedules the
    second ask, the first-answer check and the poll."""

    def __init__(self, name=NAME):
        super().__init__(bridge)
        self.bridge = bridge.Bridge(None, ADDRESS, name, harness.FakeLoop())
        self.bridge.write = self.frames.append

    def device(self, spec):
        self.bridge.buffer += harness.hexbytes(spec)
        self.bridge.parse_buffer()

    def do_open(self):
        self.bridge.opened(-1)


harness.pin_tests(globals(), "moondrop-bridge", Session)


def only(s, ms):
    """Keep only the timers scheduled for this interval."""
    s.glib.timers = [t for t in s.glib.timers if t[0] == ms]


class Evidence(unittest.TestCase):
    def test_every_captured_frame_here_is_in_the_capture(self):
        with open(CAPTURE) as handle:
            flat = " ".join(handle.read().split())
        for frame in (OFF, ANC, AMBIENT, GET, *SET.values()):
            with self.subTest(frame=frame.hex(" ")):
                self.assertIn(frame.hex(" "), flat)

    def test_the_pin_feeds_only_captured_frames(self):
        with open(CAPTURE) as handle:
            flat = " ".join(handle.read().split())
        for _path, pin in harness.pins_for("moondrop-bridge"):
            self.assertEqual(pin["capture"], "docs/captures/moondrop-space-travel-2.txt")
            for step in pin["steps"]:
                for key in ("device", "sent_last"):
                    if key in step:
                        self.assertIn(step[key], flat)
                for frame in step.get("sent", []):
                    self.assertIn(frame, flat)


class Encode(unittest.TestCase):
    def test_the_get_is_the_one_the_earbuds_answered(self):
        self.assertEqual(bridge.encode_get_mode(), GET)

    def test_the_three_sets(self):
        for mode, frame in SET.items():
            self.assertEqual(bridge.encode_set_mode(mode), frame, mode)


class ModeOf(unittest.TestCase):
    def test_the_three_answers(self):
        self.assertEqual(bridge.mode_of(OFF), "off")
        self.assertEqual(bridge.mode_of(ANC), "anc")
        self.assertEqual(bridge.mode_of(AMBIENT), "ambient")

    def test_our_own_frames_echoed_back_are_not_answers(self):
        self.assertIsNone(bridge.mode_of(GET))
        for frame in SET.values():
            self.assertIsNone(bridge.mode_of(frame))

    # Synthetic below: fault injection and unrelated GAIA V3 frames.
    def test_unrelated_gaia_frames_are_not_the_mode(self):
        for frame in (OTHER_RESPONSE, NOTIFICATION, ERROR_REPLY):
            self.assertIsNone(bridge.mode_of(frame))

    def test_an_unknown_slot_is_not_a_mode(self):
        odd = bytearray(ANC)
        odd[8] = 0x03
        self.assertIsNone(bridge.mode_of(bytes(odd)))

    def test_another_vendor_is_not_a_mode(self):
        other = bytearray(ANC)
        other[5] = 0x0A
        self.assertIsNone(bridge.mode_of(bytes(other)))

    def test_a_payload_of_another_length_is_not_a_mode(self):
        self.assertIsNone(bridge.mode_of(bytes.fromhex("ff 04 00 01 00 1d 11 03 01")))
        self.assertIsNone(bridge.mode_of(bytes.fromhex("ff 04 00 05 00 1d 11 03 01 01 00 00 00")))


def split_all(data):
    frames = []
    buffer = bytearray(data)
    while True:
        frame, buffer = bridge.split_frame(buffer)
        if frame is None:
            return frames, bytes(buffer)
        frames.append(frame)


class Framing(unittest.TestCase):
    def test_every_split_point_of_every_recorded_answer(self):
        for frame in (OFF, ANC, AMBIENT):
            for cut in range(1, len(frame)):
                with self.subTest(frame=frame.hex(), cut=cut):
                    got, rest = split_all(frame[:cut])
                    self.assertEqual(got, [])
                    got, rest = split_all(rest + frame[cut:])
                    self.assertEqual(got, [frame])
                    self.assertEqual(rest, b"")

    def test_glued_frames_in_one_read(self):
        self.assertEqual(split_all(OTHER_RESPONSE + AMBIENT + OFF),
                         ([OTHER_RESPONSE, AMBIENT, OFF], b""))

    # Synthetic damage.
    def test_garbage_before_a_frame(self):
        self.assertEqual(split_all(b"\x00\x13\x37" + ANC), ([ANC], b""))

    def test_a_start_byte_without_the_seen_version_or_flags_resyncs(self):
        self.assertEqual(split_all(b"\xff\x03\x00" + ANC)[0], [ANC])
        self.assertEqual(split_all(b"\xff\x04\x01" + ANC)[0], [ANC])
        self.assertEqual(split_all(b"\xff\xff" + ANC)[0], [ANC])

    def test_a_truncated_frame_waits_and_nothing_is_read_from_it(self):
        s = Session()
        s.do_open()
        s.device(ANC[:-1].hex(" "))
        self.assertEqual(s.lines, [])
        self.assertEqual(bytes(s.bridge.buffer), ANC[:-1])

    def test_a_lone_start_byte_is_kept(self):
        self.assertEqual(split_all(b"\x00\xff"), ([], b"\xff"))

    def test_nothing_and_no_start_byte(self):
        self.assertEqual(split_all(b""), ([], b""))
        self.assertEqual(split_all(b"\x01\x02\x03"), ([], b""))


class Modes(unittest.TestCase):
    def ready(self, answer=ANC):
        s = Session()
        s.do_open()
        s.device(answer.hex(" "))
        s.frames.clear()
        s.glib.timers.clear()
        return s

    def test_the_first_answer_is_printed(self):
        s = self.ready()
        self.assertEqual(s.lines, [{"modes": True, "mode": "anc",
                                    "available": ["off", "anc", "ambient"]}])

    def test_a_set_sends_one_frame_and_does_not_claim_the_mode(self):
        s = self.ready()
        s.command("set ambient")
        self.assertEqual(s.frames, [SET["ambient"]])
        self.assertEqual(s.lines[-1]["mode"], "anc")
        self.assertEqual(len(s.lines), 1)

    def test_the_readback_is_driven_by_the_timer_until_the_earbuds_agree(self):
        s = self.ready()
        s.command("set ambient")
        self.assertEqual(s.timers, [bridge.RECHECK_MS])
        s.frames.clear()
        # Transition in flight: first readback still returns anc.
        s.fire()
        self.assertEqual(s.frames, [GET])
        s.device(ANC.hex(" "))
        self.assertEqual(len(s.lines), 1)
        self.assertTrue(s.bridge.recheck())
        s.device(AMBIENT.hex(" "))
        self.assertEqual(s.lines[-1]["mode"], "ambient")
        s.frames.clear()
        self.assertFalse(s.bridge.recheck())
        self.assertEqual(s.frames, [])

    def test_the_readback_gives_up_after_its_count(self):
        s = self.ready()
        s.command("set off")
        s.frames.clear()
        results = [s.bridge.recheck() for _ in range(bridge.RECHECKS + 2)]
        self.assertEqual(results, [True] * bridge.RECHECKS + [False, False])
        self.assertEqual(s.frames, [GET] * bridge.RECHECKS)
        self.assertEqual(s.lines[-1]["mode"], "anc")

    def test_a_second_set_during_the_readback_starts_no_second_timer(self):
        s = self.ready()
        s.command("set ambient")
        s.bridge.recheck()
        s.command("set off")
        self.assertEqual(s.timers, [bridge.RECHECK_MS])
        self.assertEqual(s.bridge.rechecks, bridge.RECHECKS)
        self.assertEqual(s.bridge.wanted, "off")

    def test_nothing_is_sent_before_the_earbuds_have_said_their_mode(self):
        s = Session()
        s.do_open()
        s.frames.clear()
        s.command("set off")
        self.assertEqual(s.frames, [])

    def test_unknown_commands_are_ignored_without_sending(self):
        s = self.ready()
        for line in ("set talkthru", "set wind", "set", "level 3", "voice on",
                     "set anc now", "SET ANC", ""):
            s.command(line)
        self.assertEqual(s.frames, [])

    def test_the_same_state_is_not_printed_twice(self):
        s = self.ready()
        s.device(ANC.hex(" "))
        s.device((OTHER_RESPONSE + ANC).hex(" "))
        self.assertEqual(len(s.lines), 1)

    def test_the_poll_asks_again(self):
        s = self.ready()
        self.assertTrue(s.bridge.poll())
        self.assertEqual(s.frames, [GET])

    def test_a_change_the_bridge_did_not_ask_for_is_printed_when_the_poll_reads_it(self):
        # The frames are recorded; simulating an external change (e.g. touch).
        s = self.ready(AMBIENT)
        s.bridge.poll()
        s.device(OFF.hex(" "))
        self.assertEqual(s.lines[-1]["mode"], "off")
        self.assertEqual(len(s.lines), 2)


class RunLoop(unittest.TestCase):
    """The bridge through its timers and its descriptor callbacks."""

    def open(self):
        s = Session()
        s.do_open()
        return s

    def feed(self, s, *chunks):
        reads = list(chunks)

        def read(fd, size):
            item = reads.pop(0)
            if isinstance(item, Exception):
                raise item
            return item

        with mock.patch.object(bridge.os, "read", side_effect=read):
            result = None
            for _ in chunks:
                result = s.bridge.on_io(-1, bridge.GLib.IO_IN)
            return result

    def test_open_asks_and_schedules_the_second_ask_the_check_and_the_poll(self):
        s = self.open()
        self.assertEqual(s.frames, [GET])
        self.assertEqual(sorted(s.timers),
                         sorted([bridge.ASK_AGAIN_MS, bridge.FIRST_ANSWER_MS, bridge.POLL_MS]))

    def test_silence_asks_once_more_then_is_exit_3(self):
        s = self.open()
        only(s, bridge.ASK_AGAIN_MS)
        s.fire()
        self.assertEqual(s.frames, [GET, GET])
        self.assertIsNone(s.bridge.exit_code)
        s = self.open()
        only(s, bridge.FIRST_ANSWER_MS)
        s.fire()
        self.assertEqual(s.bridge.exit_code, bridge.EXIT_UNSUPPORTED)
        self.assertEqual(s.lines[-1]["modes"], False)

    def test_unrelated_frames_alone_are_not_an_answer(self):
        s = self.open()
        self.feed(s, OTHER_RESPONSE, ERROR_REPLY)
        only(s, bridge.FIRST_ANSWER_MS)
        s.fire()
        self.assertEqual(s.bridge.exit_code, bridge.EXIT_UNSUPPORTED)

    def test_an_answer_means_the_timers_find_nothing_to_do(self):
        s = self.open()
        self.feed(s, OFF)
        s.glib.timers = [t for t in s.glib.timers if t[0] != bridge.POLL_MS]
        s.frames.clear()
        s.fire()
        self.assertIsNone(s.bridge.exit_code)
        self.assertEqual(s.frames, [])

    def test_replies_through_the_socket_callback_in_pieces(self):
        s = self.open()
        self.assertTrue(self.feed(s, OTHER_RESPONSE[:4], OTHER_RESPONSE[4:] + AMBIENT[:5],
                                  AMBIENT[5:]))
        self.assertEqual(s.lines, [{"modes": True, "mode": "ambient",
                                    "available": ["off", "anc", "ambient"]}])

    def test_echoes_and_junk_print_nothing(self):
        s = self.open()
        self.feed(s, GET + SET["anc"], b"\x00\x01\x02", OTHER_RESPONSE, ERROR_REPLY)
        self.assertEqual(s.lines, [])
        self.assertIsNone(s.bridge.exit_code)

    def test_the_link_closing_is_exit_1(self):
        s = self.open()
        self.assertFalse(self.feed(s, b""))
        self.assertEqual(s.bridge.exit_code, bridge.EXIT_TRANSIENT)
        self.assertIn("closed", s.lines[-1]["error"])

    def test_a_read_error_is_exit_1(self):
        s = self.open()
        self.assertFalse(self.feed(s, OSError(errno.ECONNRESET, "reset")))
        self.assertEqual(s.bridge.exit_code, bridge.EXIT_TRANSIENT)

    def test_a_hangup_condition_is_exit_1(self):
        s = self.open()
        self.assertFalse(s.bridge.on_io(-1, bridge.GLib.IO_HUP))
        self.assertEqual(s.bridge.exit_code, bridge.EXIT_TRANSIENT)

    def test_a_write_error_is_exit_1(self):
        s = self.open()
        s.bridge.write = bridge.Bridge.write.__get__(s.bridge)
        s.bridge.fd = 99
        with mock.patch.object(bridge.os, "write", side_effect=OSError(errno.EPIPE, "pipe")):
            s.bridge.write(GET)
        self.assertEqual(s.bridge.exit_code, bridge.EXIT_TRANSIENT)

    def test_a_short_write_is_finished(self):
        s = self.open()
        s.bridge.write = bridge.Bridge.write.__get__(s.bridge)
        s.bridge.fd = 99
        written = []

        def write(fd, data):
            written.append(bytes(data[:3]))
            return min(3, len(data))

        with mock.patch.object(bridge.os, "write", side_effect=write):
            s.bridge.write(SET["anc"])
        self.assertEqual(b"".join(written), SET["anc"])

    def test_nothing_is_written_once_the_bridge_has_stopped(self):
        s = self.open()
        self.feed(s, OFF)
        s.command("set anc")
        s.bridge.finish(0)
        s.bridge.write = bridge.Bridge.write.__get__(s.bridge)
        s.bridge.fd = 99
        with mock.patch.object(bridge.os, "write") as write:
            s.bridge.command("set ambient")
            s.bridge.ask()
            self.assertFalse(s.bridge.poll())
            self.assertFalse(s.bridge.recheck())
        write.assert_not_called()

    def test_a_late_link_after_the_stop_is_closed_and_asks_nothing(self):
        b = bridge.Bridge(mock.Mock(), ADDRESS, NAME, mock.Mock())
        b.finish(0)
        b.write = mock.Mock()
        with mock.patch.object(bridge.os, "close") as close:
            b.opened(8)
        close.assert_called_once_with(8)
        self.assertIsNone(b.fd)
        b.write.assert_not_called()

    def test_a_stop_during_connect_makes_no_later_attempt(self):
        loop = mock.Mock()
        b = bridge.Bridge(mock.Mock(), ADDRESS, NAME, loop)
        b.device = mock.Mock()
        b.finish(0)
        self.assertFalse(b.connect(0))
        b.device.ConnectProfile.assert_not_called()
        loop.quit.assert_called_once()

    def busy(self):
        return types.SimpleNamespace(get_dbus_message=lambda: "br-connection-create-socket")

    def test_a_busy_connect_is_retried_on_the_timer_with_the_same_uuid(self):
        s = Session()
        b = bridge.Bridge(mock.Mock(), ADDRESS, NAME, harness.FakeLoop())
        b.device = mock.Mock()
        b.connect(0)
        b.device.ConnectProfile.call_args.kwargs["error_handler"](self.busy())
        self.assertIsNone(b.exit_code)
        self.assertEqual(s.timers, [bridge.CONNECT_RETRY])
        s.fire()
        self.assertEqual(b.device.ConnectProfile.call_count, 2)
        self.assertEqual(b.device.ConnectProfile.call_args.args, (bridge.UUID,))

    def test_retries_stop_at_the_count_and_say_why(self):
        s = Session()
        b = bridge.Bridge(mock.Mock(), ADDRESS, NAME, harness.FakeLoop())
        b.device = mock.Mock()
        b.connect(0)
        for _ in range(bridge.CONNECT_ATTEMPTS):
            b.device.ConnectProfile.call_args.kwargs["error_handler"](self.busy())
            s.fire()
        self.assertEqual(b.device.ConnectProfile.call_count, bridge.CONNECT_ATTEMPTS)
        self.assertEqual(b.exit_code, bridge.EXIT_TRANSIENT)
        self.assertIn("br-connection-create-socket", s.lines[-1]["error"])

    def test_a_retry_due_after_the_stop_does_not_dial(self):
        s = Session()
        b = bridge.Bridge(mock.Mock(), ADDRESS, NAME, harness.FakeLoop())
        b.device = mock.Mock()
        b.connect(0)
        b.device.ConnectProfile.call_args.kwargs["error_handler"](self.busy())
        b.finish(0)
        s.fire()
        self.assertEqual(b.device.ConnectProfile.call_count, 1)

    def test_a_connect_that_fails_after_the_stop_changes_nothing(self):
        Session()
        b = bridge.Bridge(mock.Mock(), ADDRESS, NAME, mock.Mock())
        b.device = mock.Mock()
        b.connect(0)
        failed = b.device.ConnectProfile.call_args.kwargs["error_handler"]
        b.finish(0)
        failed(types.SimpleNamespace(get_dbus_message=lambda: "late"))
        self.assertEqual(b.exit_code, 0)

    def test_an_unpaired_address_is_exit_1(self):
        s = Session()
        b = bridge.Bridge(mock.Mock(), ADDRESS, NAME, mock.Mock())
        with mock.patch.object(bridge, "find_device_path", return_value=None):
            b.register()
        self.assertEqual(b.exit_code, bridge.EXIT_TRANSIENT)
        self.assertIn(ADDRESS, s.lines[-1]["error"])

    def test_cleanup_closes_the_socket_and_the_profile(self):
        b = bridge.Bridge(mock.Mock(), ADDRESS, NAME, mock.Mock())
        b.fd = 42
        b.manager = mock.Mock()
        b.registered = True
        with mock.patch.object(bridge.os, "close") as close:
            b.unregister()
            b.unregister()
        close.assert_called_once_with(42)
        b.manager.UnregisterProfile.assert_called_once()
        self.assertIsNone(b.fd)
        self.assertFalse(b.registered)

    def test_a_second_channel_is_closed_and_ignored(self):
        b = bridge.Bridge(mock.Mock(), ADDRESS, NAME, mock.Mock())
        b.fd = 7
        with mock.patch.object(bridge.os, "close") as close:
            b.opened(8)
        close.assert_called_once_with(8)
        self.assertEqual(b.fd, 7)

    def test_a_closed_stdout_is_a_clean_stop(self):
        real = harness.load_bridge("moondrop-bridge")
        closed = mock.Mock(write=mock.Mock(side_effect=BrokenPipeError))
        with mock.patch.object(real.sys, "stdout", closed), \
                mock.patch.object(real.os, "_exit", side_effect=SystemExit) as leave:
            with self.assertRaises(SystemExit):
                real.emit({"modes": True})
        leave.assert_called_once_with(0)


class DevicePath(unittest.TestCase):
    def objects(self, *devices):
        managed = {path: {"org.bluez.Device1": {"Address": address, "Connected": connected}}
                   for path, address, connected in devices}
        manager = mock.Mock(GetManagedObjects=mock.Mock(return_value=managed))
        return mock.patch.object(bridge.dbus, "Interface", return_value=manager)

    def test_the_adapter_it_is_connected_through_wins(self):
        with self.objects(("/org/bluez/hci0/dev_AA_BB_CC_00_00_03", ADDRESS, False),
                          ("/org/bluez/hci1/dev_AA_BB_CC_00_00_03", ADDRESS, True)):
            self.assertEqual(bridge.find_device_path(mock.Mock(), ADDRESS.lower()),
                             "/org/bluez/hci1/dev_AA_BB_CC_00_00_03")

    def test_both_connected_or_neither_is_the_first_adapter(self):
        for connected in (True, False):
            with self.objects(("/org/bluez/hci1/dev_AA_BB_CC_00_00_03", ADDRESS, connected),
                              ("/org/bluez/hci0/dev_AA_BB_CC_00_00_03", ADDRESS, connected)):
                self.assertEqual(bridge.find_device_path(mock.Mock(), ADDRESS),
                                 "/org/bluez/hci0/dev_AA_BB_CC_00_00_03")

    def test_another_device_is_not_it(self):
        with self.objects(("/org/bluez/hci0/dev_AA_BB_CC_00_00_04", "AA:BB:CC:00:00:04", True)):
            self.assertIsNone(bridge.find_device_path(mock.Mock(), ADDRESS))


class Stdin(unittest.TestCase):
    def read(self, s, *chunks):
        reads = list(chunks)
        with mock.patch.object(bridge.os, "read", side_effect=lambda fd, n: reads.pop(0)):
            result = True
            for _ in chunks:
                result = s.bridge.on_stdin(0, bridge.GLib.IO_IN)
            return result

    def ready(self):
        s = Session()
        s.do_open()
        s.device(ANC.hex(" "))
        s.frames.clear()
        return s

    def test_a_command_in_two_reads(self):
        s = self.ready()
        self.read(s, b"set amb", b"ient\n")
        self.assertEqual(s.frames, [SET["ambient"]])

    def test_two_commands_in_one_read(self):
        s = self.ready()
        self.read(s, b"set ambient\nset off\n")
        self.assertEqual(s.frames, [SET["ambient"], SET["off"]])

    def test_eof_is_a_clean_stop(self):
        s = self.ready()
        self.assertFalse(self.read(s, b""))
        self.assertEqual(s.bridge.exit_code, 0)

    def test_a_hangup_is_a_clean_stop(self):
        s = self.ready()
        self.assertFalse(s.bridge.on_stdin(0, bridge.GLib.IO_HUP))
        self.assertEqual(s.bridge.exit_code, 0)


class Arguments(unittest.TestCase):
    def run_main(self, argv):
        with mock.patch.object(bridge.sys, "argv", ["moondrop-bridge"] + argv):
            lines = []
            with mock.patch.object(bridge, "emit", lines.append):
                with self.assertRaises(SystemExit) as raised:
                    bridge.main()
        return raised.exception.code, lines

    def test_no_address_is_exit_4(self):
        code, lines = self.run_main([])
        self.assertEqual(code, bridge.EXIT_SETUP)
        self.assertFalse(lines[0]["modes"])

    def test_a_string_that_is_not_an_address_is_exit_4_and_never_reaches_bluez(self):
        for bad in ("nope", "AA:BB:CC:00:00", "AA:BB:CC:00:00:0G", "; rm -rf /",
                    "AA:BB:CC:00:00:03 --evil"):
            with mock.patch.object(bridge.dbus, "SystemBus") as bus:
                code, _lines = self.run_main([bad, NAME])
            self.assertEqual(code, bridge.EXIT_SETUP, bad)
            bus.assert_not_called()

    def test_a_model_without_a_row_is_exit_4(self):
        for name in ("", "Space Travel", "Space Travel 2 ", "space travel 2", "Space Travel 2 Ultra"):
            with mock.patch.object(bridge.dbus, "SystemBus") as bus:
                code, lines = self.run_main([ADDRESS, name] if name else [ADDRESS])
            self.assertEqual(code, bridge.EXIT_SETUP, repr(name))
            self.assertIn("no row for the model", lines[0]["error"])
            bus.assert_not_called()

    def test_help_prints_usage_and_exits_0(self):
        with mock.patch.object(bridge.sys, "argv", ["moondrop-bridge", "--help"]), \
                contextlib.redirect_stdout(io.StringIO()) as printed:
            self.assertEqual(bridge.main(), 0)
        self.assertIn("usage: moondrop-bridge", printed.getvalue())


if __name__ == "__main__":
    unittest.main()
