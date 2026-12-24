"""What soundcore-bridge sends to each model in MODELS.

    python -m unittest tests.soundcore_bridge_test

The frozen sessions — one per MODELS row, somebody's working headphones — are
the pin files in tests/pins/soundcore/. What is here is the model lookup and
the behaviour of UNKNOWN, the one row that may change.

No hardware and no D-Bus: the bridge's only two effects on the world are
`write()` and `emit()`, and both are captured.
"""
import unittest

from tests import harness

bridge_module = harness.load_bridge("soundcore-bridge")

INBOUND_HDR = bytes([0x09, 0xFF, 0x00, 0x00, 0x01])


def inbound(cmd, body):
    """A device frame, the mirror of make_packet."""
    total = 5 + 2 + 2 + len(body) + 1
    raw = INBOUND_HDR + bytes(cmd) + bytes([total & 0xFF, total >> 8]) + bytes(body)
    return raw + bytes([bridge_module.calc_checksum(raw)])


def state_payload(length, offset, six):
    """A 01 01 state payload with the six sound-mode bytes at `offset`.

    Everything else is 0x31: a plausible switch value, which is what makes a
    wrong offset read as a plausible mode — the trap PROTOCOL.md describes.
    """
    body = bytearray([0x31] * length)
    body[offset:offset + 6] = bytes(six)
    return bytes(body)


class Session(harness.Session):
    """A Soundcore session. "device" in a pin is {"cmd": "06 01", "body": hex}
    — the command pair and the body, wrapped the way the device wraps them.
    "sent" is every whole frame the bridge wrote, as hex."""

    def __init__(self, uuid):
        super().__init__(bridge_module)
        self.bridge = bridge_module.Bridge(None, "84:9D:4B:B0:2D:00", harness.FakeLoop())
        self.bridge.model = bridge_module.model_for(uuid)
        self.bridge.write = self.frames.append

    def receive(self, frame):
        self.bridge.buffer += frame
        self.bridge.parse_buffer()

    def device(self, spec):
        self.receive(inbound(harness.hexbytes(spec["cmd"]),
                             harness.hexbytes(spec.get("body", ""))))


def pin_session(uuid, full_levels=False):
    session = Session(uuid)
    if session.bridge.model.get("mode_levels") and not full_levels:
        # The original A3954 pin freezes mode-only stdout. Preserve its
        # exact mode sequence and wire assertions while the new pin checks
        # the expanded reports, including changes within a single mode.
        def emit_mode(line):
            mode_line = {key: value for key, value in line.items()
                         if key not in ("level", "strength")}
            if not session.lines or session.lines[-1] != mode_line:
                session.lines.append(mode_line)

        bridge_module.emit = emit_mode
    return session


harness.pin_tests(globals(), "soundcore-bridge", pin_session)


class ModelLookup(unittest.TestCase):
    def test_space_2_by_uuid_suffix(self):
        row = bridge_module.model_for("0cf12d31-fac3-4553-bd80-d6832e7d1402")
        self.assertEqual(row["name"], "Space 2")

    def test_case_insensitive(self):
        row = bridge_module.model_for("0CF12D31-FAC3-4553-BD80-D6832E7D1402")
        self.assertEqual(row["name"], "Space 2")

    def test_default_uuid_is_unknown(self):
        self.assertIs(bridge_module.model_for(bridge_module.DEFAULT_UUID),
                      bridge_module.UNKNOWN)

    def test_unseen_model_is_unknown(self):
        self.assertIs(bridge_module.model_for("0cf12d31-fac3-4553-bd80-d6832e7ffff0"),
                      bridge_module.UNKNOWN)

    def test_every_pinned_model_has_a_row(self):
        for _path, pin in harness.pins_for("soundcore-bridge"):
            row = bridge_module.model_for(pin["session"]["uuid"])
            self.assertIsNot(row, bridge_module.UNKNOWN, pin["model"])


class ShortState(unittest.TestCase):
    def test_short_state_is_unsupported(self):
        s = Session("0cf12d31-fac3-4553-bd80-d6832e7d1402")
        s.receive(inbound((0x01, 0x01), bytes(40)))
        self.assertEqual(s.sent, [])
        self.assertEqual(s.bridge.exit_code, bridge_module.EXIT_UNSUPPORTED)


class Unknown(unittest.TestCase):
    """A model nobody has held. Not frozen — this is the row that may change."""

    UUID = bridge_module.DEFAULT_UUID
    # Six bytes at 69, as on the One Pro, so 71 reads a plausible wrong mode.
    SIX = [0x02, 0x50, 0x01, 0x01, 0x00, 0x05]
    STATE = state_payload(95, 69, SIX)

    def test_reply_stands_over_the_offset(self):
        s = Session(self.UUID)
        QUERY = bridge_module.CMD_SOUND_MODES_NOTIFY
        SET = bridge_module.CMD_SOUND_MODES_SET
        make = bridge_module.make_packet

        s.receive(inbound((0x01, 0x01), self.STATE))
        self.assertEqual(s.lines[0]["mode"], "ambient")   # 71: the wrong byte
        self.assertEqual(s.frames, [make(QUERY)])
        s.receive(inbound((0x06, 0x01), self.SIX))
        self.assertEqual(s.lines[-1]["mode"], "off")      # corrected
        # And the write carries the reply's five bytes, not the neighbours'.
        s.command("set anc")
        self.assertEqual(s.frames[-1], make(SET, bytes([0x00, 0x50, 0x01, 0x01, 0x00, 0x05])))
        self.assertEqual(s.timers, [400])

    def test_silent_device_is_asked_once(self):
        s = Session(self.UUID)
        QUERY = bridge_module.CMD_SOUND_MODES_NOTIFY
        make = bridge_module.make_packet
        s.receive(inbound((0x01, 0x01), state_payload(103, 71, [0x01, 0x1F, 0xFF, 0, 0, 3])))
        s.command("set anc")
        # Never answered 06 01, so nothing is asked after the write.
        self.assertEqual([f for f in s.frames if f == make(QUERY)], [make(QUERY)])
        self.assertEqual(s.timers, [])


class FourByteBlock(unittest.TestCase):
    """The Life Q30's block is four bytes: no ambient level, no wind switch.
    The state is the complete frame body in docs/captures/soundcore-life-q30.txt."""

    UUID = "0cf12d31-fac3-4553-bd80-d6832e7b302a"
    STATE = bytes.fromhex(
        "0100fefe9d93949faa8d8f7800000000000000000000000000000000000000000000"
        "010002000030352e32343330323842343634354638353045383800010101000001030407")

    def test_level_and_switch_commands_send_nothing(self):
        s = Session(self.UUID)
        s.receive(inbound((0x01, 0x01), self.STATE))
        frames, lines = list(s.frames), list(s.lines)
        for line in ("level 3", "voice on", "wind on", "wind off"):
            s.command(line)
        self.assertEqual(s.frames, frames)
        self.assertEqual(s.lines, lines)
        self.assertNotIn("level", s.lines[-1])
        self.assertNotIn("voice", s.lines[-1])

    def test_mode_write_is_four_bytes_of_the_devices_own(self):
        s = Session(self.UUID)
        s.receive(inbound((0x01, 0x01), self.STATE))
        s.command("set ambient")
        make = bridge_module.make_packet
        # 35..38 of the captured state, with the mode replaced: the firmware
        # string at 39 stays out of the write.
        self.assertEqual(s.frames[-1], make(bridge_module.CMD_SOUND_MODES_SET,
                                            bytes([0x01]) + self.STATE[36:39]))


class SevenByteBlock(unittest.TestCase):
    """The Liberty 5's block is seven bytes at 119, and its bytes 4 and 5 are
    wind bits and an adaptive sensitivity, not the switch and the dial. The
    state is the complete frame body in docs/captures/soundcore-liberty-5.txt,
    from the raw logger session."""

    UUID = "0cf12d31-fac3-4553-bd80-d6832e7b3957"
    STATE = bytes.fromhex(
        "01010808000030332e393730332e39373339353730303746314437314434433630332e32"
        "3109000078787878787878787878ffffffffffffffffffffff0000000000000000000000"
        "000000000000000000000000000000000000000000000000000000000000000000000000"
        "000a66663233ffff4444330150000000000033010100010102005a0000010000ff000000"
        "01010002ffffff03ffff")

    def test_captured_state_is_154_bytes_with_the_reply_at_119(self):
        self.assertEqual(len(self.STATE), 154)
        # docs/captures/soundcore-liberty-5.txt: 06 01 answered 01 50 00 00 00 00 00
        self.assertEqual(self.STATE[119:126], bytes.fromhex("01500000000000"))

    def test_mode_read_at_119_before_the_reply(self):
        s = Session(self.UUID)
        s.receive(inbound((0x01, 0x01), self.STATE))
        self.assertEqual(s.lines, [{"modes": True, "mode": "ambient",
                                    "available": ["off", "anc", "ambient"]}])
        self.assertEqual(s.frames, [bridge_module.make_packet(
            bridge_module.CMD_SOUND_MODES_NOTIFY)])

    def test_level_and_switch_commands_send_nothing(self):
        s = Session(self.UUID)
        s.receive(inbound((0x01, 0x01), self.STATE))
        s.receive(inbound((0x06, 0x01), self.STATE[119:126]))
        frames, lines = list(s.frames), list(s.lines)
        for line in ("level 3", "voice on", "wind on", "wind off"):
            s.command(line)
        self.assertEqual(s.frames, frames)
        self.assertEqual(s.lines, lines)
        self.assertNotIn("level", s.lines[-1])
        self.assertNotIn("voice", s.lines[-1])

    def test_mode_write_is_seven_bytes_of_the_devices_own(self):
        s = Session(self.UUID)
        s.receive(inbound((0x01, 0x01), self.STATE))
        s.receive(inbound((0x06, 0x01), self.STATE[119:126]))
        s.command("set anc")
        self.assertEqual(s.frames[-1], bridge_module.make_packet(
            bridge_module.CMD_SOUND_MODES_SET, bytes([0x00]) + self.STATE[120:126]))
        # Nothing is published until the device says so.
        self.assertEqual(s.lines[-1]["mode"], "ambient")


class Liberty4Pro(unittest.TestCase):
    """The A3954 row: five bytes at 125, and the six-byte offset is a decoy.

    The real state is in tests/pins/soundcore/liberty-4-pro.json; these are
    the faults and unsolicited changes around it. The decoy at 71 is the
    Space 2's offset, the one UNKNOWN reads, and it says "off" here so a row
    that forgot its own offset would publish the wrong mode.
    """

    UUID = "0cf12d31-fac3-4553-bd80-d6832e7b3954"
    DECOY = [0x02, 0x50, 0x01, 0x01, 0x00, 0x05]
    BLOCK = [0x01, 0x01, 0x00, 0x00, 0xFF]

    def test_off_with_retained_slider(self):
        s = Session(self.UUID)
        # Observed in docs/captures/soundcore-liberty-4-pro.txt.
        s.device({"cmd": "06 01", "body": "02 01 00 00 ff"})
        self.assertEqual(s.lines[-1], {"modes": True, "mode": "off",
                                       "available": ["off", "anc", "ambient"]})
        for command in ("level 3", "strength 3", "wind on", "voice on"):
            s.command(command)
        self.assertEqual(s.frames, [])

    def test_unknown_slider_keeps_mode(self):
        s = Session(self.UUID)
        # Synthetic out-of-range pairs: the mode is still authoritative.
        for body, mode in (("01 06 00 00 ff", "ambient"),
                           ("00 01 00 00 ff", "anc")):
            s.device({"cmd": "06 01", "body": body})
            self.assertEqual(s.lines[-1], {"modes": True, "mode": mode,
                                           "available": ["off", "anc", "ambient"]})

    def test_mode_scoped_commands(self):
        s = Session(self.UUID)
        s.receive(inbound((0x01, 0x01), self.state()))
        query = bridge_module.make_packet(bridge_module.CMD_SOUND_MODES_NOTIFY)
        s.command("level 2")
        self.assertEqual(s.frames, [query])
        s.device({"cmd": "06 01", "body": "01 01 00 00 ff"})
        for command in ("strength 2", "level 0", "level 6", "level invalid",
                        "level 2.5", "wind on", "voice on"):
            s.command(command)
        self.assertEqual(s.frames, [query])
        s.device({"cmd": "06 01", "body": "00 08 00 00 ff"})
        for command in ("level 2", "strength 0", "strength 6", "strength invalid"):
            s.command(command)
        self.assertEqual(s.frames, [query])

    def test_ambient_level_inverts_case_slider(self):
        s = Session(self.UUID)
        for slider, level in ((1, 5), (2, 4), (3, 3), (4, 2), (5, 1)):
            with self.subTest(slider=slider, level=level):
                body = bytes([0x01, slider, 0x00, 0x00, 0xFF])
                s.receive(inbound((0x06, 0x01), body))
                self.assertEqual(s.lines[-1]["level"], level)
                s.command(f"level {level}")
                self.assertEqual(s.frames[-1], bridge_module.make_packet(
                    bridge_module.CMD_SOUND_MODES_SET, body))

    def state(self):
        body = bytearray(state_payload(165, 71, self.DECOY))
        body[125:130] = bytes(self.BLOCK)
        return bytes(body)

    def test_block_comes_from_125_not_the_decoy_at_71(self):
        s = Session(self.UUID)
        s.receive(inbound((0x01, 0x01), self.state()))
        self.assertEqual(s.lines[-1]["mode"], "ambient")
        self.assertEqual(s.frames, [bridge_module.make_packet(
            bridge_module.CMD_SOUND_MODES_NOTIFY)])

    def test_unsolicited_reply_changes_the_mode(self):
        s = Session(self.UUID)
        s.receive(inbound((0x01, 0x01), self.state()))
        frames = list(s.frames)
        s.receive(inbound((0x06, 0x01), bytes.fromhex("000b0000ff")))
        self.assertEqual(s.lines[-1]["mode"], "anc")
        self.assertEqual(s.frames, frames)

    def test_partial_reply_keeps_the_state_bytes(self):
        s = Session(self.UUID)
        s.receive(inbound((0x01, 0x01), self.state()))
        s.receive(inbound((0x06, 0x01), bytes.fromhex("000b")))
        self.assertEqual(s.lines[-1]["mode"], "anc")
        s.command("set ambient")
        self.assertEqual(s.frames[-1], bridge_module.make_packet(
            bridge_module.CMD_SOUND_MODES_SET,
            bytes([0x01, 0x01, 0x00, 0x00, 0xFF])))

    def test_damaged_reply_is_ignored(self):
        s = Session(self.UUID)
        s.receive(inbound((0x01, 0x01), self.state()))
        frame = bytearray(inbound((0x06, 0x01), bytes.fromhex("000b0000ff")))
        frame[-1] ^= 0xFF
        s.receive(bytes(frame))
        self.assertEqual(s.lines[-1]["mode"], "ambient")
        self.assertIsNone(s.bridge.exit_code)


if __name__ == "__main__":
    unittest.main()
