"""Fast Pair reference sessions: actual owner frames plus labelled fault cases.

Real nonblocking pipes exercise partial reads, glued messages and EOF. No
Bluetooth, D-Bus, radio, wall-clock timers or outside processes are used.
"""
import os
import unittest
from unittest.mock import patch

from tests import canonical, harness

reader = harness.load_bridge('gfps-reader')


class FastPair(unittest.TestCase):
    def setUp(self):
        self.lines = []
        self.glib = harness.FakeGLib()
        for name, value in [('emit', self.lines.append), ('GLib', self.glib)]:
            p = patch.object(reader, name, value)
            p.start()
            self.addCleanup(p.stop)

    def stream(self, brand):
        incoming, outgoing = os.pipe()
        state = reader.State(canonical.MODELS[brand]['address'])
        r = reader.Reader(incoming, state)
        self.addCleanup(r.close, 'test complete')
        self.addCleanup(os.close, outgoing)
        return r, outgoing

    def send(self, r, fd, data):
        os.write(fd, data)
        self.assertTrue(r.on_io(r.fd, self.glib.IO_IN))

    def test_owner_battery_frames_name_only_the_parts_that_exist(self):
        for brand in ('sony', 'jbl'):
            with self.subTest(brand=brand):
                r, fd = self.stream(brand)
                self.send(r, fd, canonical.frame(brand, 'gfps', 'battery'))
                line = self.lines[-1]
                self.assertEqual(line['address'], canonical.MODELS[brand]['address'])
                self.assertTrue(line['stream'])
                if brand == 'sony':
                    self.assertEqual((line['single'], line['battery'], line['left'], line['right'], line['case']),
                                     (True, 39, -1, -1, -1))
                else:
                    self.assertEqual((line['single'], line['battery'], line['left'], line['right'], line['case']),
                                     (False, -1, 70, 80, 67))
                self.assertFalse(any(line[k] for k in ('batteryCharging', 'leftCharging', 'rightCharging', 'caseCharging')))

    def test_every_split_point_waits_for_the_complete_recorded_frame(self):
        for brand in ('sony', 'jbl'):
            frame = canonical.frame(brand, 'gfps', 'battery')
            for split in range(1, len(frame)):
                with self.subTest(brand=brand, split=split):
                    r, fd = self.stream(brand)
                    before = len(self.lines)
                    self.send(r, fd, frame[:split])
                    self.assertEqual(len(self.lines), before)
                    self.send(r, fd, frame[split:])
                    self.assertEqual(len(self.lines), before + 1)
                    self.assertEqual(r.buffer, b'')

    def test_glued_model_ble_and_battery_frames_keep_all_fields(self):
        for brand in ('sony', 'jbl'):
            r, fd = self.stream(brand)
            self.send(r, fd, b''.join(canonical.frame(brand, 'gfps', key) for key in ('model', 'ble', 'battery')))
            line = self.lines[-1]
            self.assertEqual(line['modelId'], 'f42ffc' if brand == 'sony' else '71f20a')
            self.assertEqual(line['bleAddress'], 'CA:D0:19:9C:8C:D3' if brand == 'sony' else '64:3B:E9:EB:E3:0B')
            self.assertEqual(r.buffer, b'')

    def test_one_device_error_or_reading_cannot_overwrite_the_other(self):
        sony, sf = self.stream('sony')
        jbl, jf = self.stream('jbl')
        self.send(sony, sf, canonical.frame('sony', 'gfps', 'battery'))
        self.send(jbl, jf, canonical.frame('jbl', 'gfps', 'battery'))
        before = dict(jbl.state.values)
        sony.close('link lost')
        self.assertEqual(jbl.state.values, before)
        self.assertTrue(jbl.alive)
        self.assertEqual(self.lines[-1]['address'], canonical.MODELS['sony']['address'])

    def test_duplicate_is_quiet_but_refresh_reannounces_identical_battery(self):
        r, fd = self.stream('jbl')
        battery = canonical.frame('jbl', 'gfps', 'battery')
        self.send(r, fd, battery)
        self.send(r, fd, battery)
        self.assertEqual(len(self.lines), 1)
        r.state.announce_again()
        self.send(r, fd, canonical.frame('jbl', 'gfps', 'model'))
        self.assertTrue(r.state.repeat)
        self.send(r, fd, battery)
        self.assertEqual(len(self.lines), 3)
        self.assertFalse(r.state.repeat)
        self.send(r, fd, battery)
        self.assertEqual(len(self.lines), 3)

    def test_reconnected_stream_clears_error_and_reuses_retained_reading(self):
        r, fd = self.stream('sony')
        self.send(r, fd, canonical.frame('sony', 'gfps', 'battery'))
        r.state.stream_down('lost')
        r.state.stream_down('lost')
        self.assertEqual(len(self.lines), 2)
        r.state.stream_up()
        r.state.announce_again()
        self.send(r, fd, canonical.frame('sony', 'gfps', 'battery'))
        self.assertEqual(len(self.lines), 3)
        self.assertTrue(self.lines[-1]['stream'])
        self.assertNotIn('error', self.lines[-1])
        self.assertEqual(self.lines[-1]['battery'], 39)

    def test_hangup_reads_final_battery_before_closing_once(self):
        r, fd = self.stream('jbl')
        closed = []
        r.on_close = lambda: closed.append(True)
        os.write(fd, canonical.frame('jbl', 'gfps', 'battery'))
        self.assertFalse(r.on_io(r.fd, self.glib.IO_IN | self.glib.IO_HUP))
        self.assertEqual(self.lines[0]['case'], 67)
        self.assertFalse(self.lines[1]['stream'])
        self.assertFalse(r.alive)
        self.assertIsNone(r.watch)
        r.close('again')
        self.assertEqual(closed, [True])
        self.assertEqual(len(self.lines), 2)

    def test_truncated_message_at_eof_never_becomes_a_reading(self):
        # Synthetic damage: remove the last byte from the owner's frame.
        r, fd = self.stream('sony')
        os.write(fd, canonical.frame('sony', 'gfps', 'battery')[:-1])
        r.on_io(r.fd, self.glib.IO_HUP)
        self.assertEqual(len(self.lines), 1)
        self.assertFalse(self.lines[0]['stream'])
        self.assertNotIn('battery', self.lines[0])

    def test_synthetic_unknown_groups_and_invalid_lengths_are_ignored(self):
        r, fd = self.stream('jbl')
        for data in ('04 03 00 01 64', '03 03 00 00', '03 03 00 02 64 64',
                     '03 03 00 04 64 64 64 64', '03 02 00 05 01 02 03 04 05'):
            self.send(r, fd, bytes.fromhex(data))
        self.assertEqual(self.lines, [])
        self.send(r, fd, canonical.frame('jbl', 'gfps', 'battery'))
        self.assertEqual(self.lines[-1]['left'], 70)

    def test_a_byte_above_100_is_not_a_level(self):
        # 0xFE is the only battery byte a Redmi Buds 5 sent in one session
        # (docs/captures/redmi-buds-5-fastpair.txt); the spec's levels are 0-100
        # and 0x7F is unknown. The neighbours around the boundary are synthetic.
        for byte in (0xfe, 0x7e, 101, 0xe5):
            self.assertEqual(reader.component(byte), (-1, False), hex(byte))
        self.assertEqual(reader.component(100), (100, False))
        self.assertEqual(reader.component(0x80 | 100), (100, True))
        self.assertEqual(reader.component(0x80 | 101), (-1, False))

    def test_a_single_battery_byte_above_100_is_unreported_not_126_percent(self):
        r, fd = self.stream('jbl')
        self.send(r, fd, bytes.fromhex('03 03 00 01 fe'))
        last = self.lines[-1]
        self.assertTrue(last['single'])
        self.assertEqual((last['battery'], last['batteryCharging']), (-1, False))

    def test_the_two_byte_battery_a_redmi_buds_5_sent_is_not_read(self):
        # Real frame from docs/captures/redmi-buds-5-fastpair.txt: `94 94`, which
        # would read as 20% charging on both buds while the app showed 65 / 65.
        # The reader reads one byte or three, so it says nothing.
        r, fd = self.stream('jbl')
        before = list(self.lines)
        self.send(r, fd, bytes.fromhex('03 03 00 02 94 94'))
        self.assertEqual(self.lines, before)

    def test_synthetic_charging_and_unknown_components(self):
        # Protocol boundary inputs; not claims about what these owners captured.
        for byte, expected in [(0, (0, False)), (100, (100, False)),
                               (0x80, (0, True)), (0xe4, (100, True)),
                               (0x7f, (-1, False)), (0xff, (-1, False))]:
            self.assertEqual(reader.component(byte), expected)
        r, fd = self.stream('jbl')
        self.send(r, fd, bytes.fromhex('03 03 00 03 ff e4 7f'))
        self.assertEqual((self.lines[-1]['left'], self.lines[-1]['right'], self.lines[-1]['case']), (-1, 100, -1))
        self.assertTrue(self.lines[-1]['rightCharging'])


class FollowerLifecycle(unittest.TestCase):
    def setUp(self):
        p = patch.object(reader, 'GLib', harness.FakeGLib())
        p.start(); self.addCleanup(p.stop)
        p = patch.object(reader, 'emit', lambda _: None)
        p.start(); self.addCleanup(p.stop)
        self.f = reader.Follower(None, canonical.MODELS['sony']['address'])
        self.calls = []
        calls = self.calls
        class Device:
            def ConnectProfile(self, uuid, **kwargs): calls.append(('connect', uuid, kwargs))
            def DisconnectProfile(self, uuid, **kwargs): calls.append(('disconnect', uuid, kwargs))
        self.f.device = Device()

    def test_retry_waits_for_disconnect_reply_before_connecting(self):
        self.f.supervise()
        self.assertEqual([x[0] for x in self.calls], ['connect'])
        self.f.supervise()
        self.assertEqual(len(self.calls), 1)
        self.f.calling = False
        self.f.supervise()
        self.assertEqual([x[0] for x in self.calls], ['connect', 'disconnect'])
        self.calls[-1][2]['reply_handler']()
        self.assertEqual([x[0] for x in self.calls], ['connect', 'disconnect', 'connect'])

    def test_refresh_is_quiet_preserves_reading_and_cycles_only_its_profile(self):
        self.f.state.values['battery'] = 39
        self.f.refresh()
        self.assertTrue(self.f.state.repeat)
        self.assertEqual(self.f.state.values['battery'], 39)
        self.assertFalse(self.f.state.quiet)
        self.assertEqual([x[0] for x in self.calls], ['disconnect'])
        self.calls[-1][2]['error_handler'](None)
        self.assertEqual([x[0] for x in self.calls], ['disconnect', 'connect'])

    def test_unfollowed_device_cannot_be_reconnected_by_old_timers(self):
        self.f.drop()
        before = list(self.calls)
        self.f.supervise(); self.f.refresh()
        self.assertEqual(self.calls, before)
        self.assertTrue(self.f.state.quiet)


# BlueZ 5.88's own reading of the stream, as the Liberty 5 showed it
# (docs/captures/soundcore-liberty-5-bluez-5.88-batteries.txt).
LIBERTY_5 = '00:7F:1D:71:D4:C6'
LIBERTY_5_PATH = '/org/bluez/hci0/dev_00_7F_1D_71_D4_C6'
SONY = canonical.MODELS['sony']['address']
JBL = canonical.MODELS['jbl']['address']


def bluez_part(identifier, percentage, charging=False, source='Fast Pair Message Stream'):
    props = {'Device': LIBERTY_5_PATH, 'Identifier': identifier, 'Source': source,
             'Charging': charging}
    if percentage is not None:
        props['Percentage'] = percentage
    return LIBERTY_5_PATH + '/battery_' + identifier, {reader.BATTERY_INTERFACE: props}


class BluezOwnStream(unittest.TestCase):
    def setUp(self):
        self.lines = []
        self.glib = harness.FakeGLib()
        self.now = 1000.0
        for name, value in [('emit', self.lines.append), ('GLib', self.glib),
                            ('monotonic', lambda: self.now)]:
            p = patch.object(reader, name, value)
            p.start()
            self.addCleanup(p.stop)
        self.followers = {}
        self.batteries = reader.BluezBatteries(
            lambda address: self.followers[address].bluez_reading() if address in self.followers else None)
        # The registration dropped and made again, recorded; the test answers.
        self.reprobes = []
        self.takeover = reader.Takeover(self.reprobes.append)
        self.calls = []
        self.f = self.follower(LIBERTY_5)

    def follower(self, address):
        f = reader.Follower(None, address, self.batteries, self.takeover)
        self.followers[address] = f
        calls = self.calls
        class Device:
            def ConnectProfile(self, uuid, **kwargs): calls.append(('connect', address, kwargs))
            def DisconnectProfile(self, uuid, **kwargs): calls.append(('disconnect', address, kwargs))
        f.device = Device()
        return f

    def fire(self):
        """Run every timer scheduled so far, as the main loop would."""
        timers, self.glib.timers = self.glib.timers, []
        for _ms, fn, args, _serial in timers:
            fn(*args)

    def answer_disconnects(self):
        for name, _address, kwargs in self.calls:
            if name == 'disconnect' and not kwargs.get('answered'):
                kwargs['answered'] = True
                kwargs['error_handler'](None)

    def socket(self, f):
        incoming, outgoing = os.pipe()
        self.addCleanup(os.close, outgoing)
        f.take_socket(incoming)
        self.addCleanup(lambda: f.reader and f.reader.close('test complete'))
        return outgoing

    def seed(self, *parts, device_battery=True):
        managed = dict(parts)
        if device_battery:
            # The device's own Battery1 has no Identifier: BlueZ's single figure.
            managed[LIBERTY_5_PATH] = {'org.bluez.Device1': {}, reader.BATTERY_INTERFACE: {'Percentage': 100}}
        self.batteries.seed(managed)

    def levels(self, line):
        return tuple(line[k] for k in ('single', 'left', 'right', 'case'))

    def test_the_liberty_5_parts_become_a_three_part_reading(self):
        self.seed(bluez_part('left', 100), bluez_part('right', 100), bluez_part('case', 20))
        line = self.lines[-1]
        self.assertEqual(line['address'], LIBERTY_5)
        self.assertTrue(line['stream'])
        self.assertEqual(self.levels(line), (False, 100, 100, 20))
        self.assertEqual(line['battery'], -1)
        self.assertTrue(self.batteries.reads_stream)

    def test_while_bluez_reads_the_stream_the_channel_is_taken_not_asked_for(self):
        self.seed(bluez_part('left', 100), bluez_part('right', 100), bluez_part('case', 20))
        self.f.supervise()
        self.f.supervise()
        self.assertEqual(self.calls, [])
        self.fire()
        self.assertEqual([x[:2] for x in self.calls], [('disconnect', LIBERTY_5)])
        self.assertEqual(self.reprobes, [])
        self.answer_disconnects()
        self.assertEqual(len(self.reprobes), 1)

    def test_refresh_says_the_same_reading_again_and_takes_the_channel(self):
        self.seed(bluez_part('left', 100), bluez_part('right', 100), bluez_part('case', 20))
        before = len(self.lines)
        self.f.refresh()
        self.assertEqual(len(self.lines), before + 1)
        self.assertEqual(self.levels(self.lines[-1]), (False, 100, 100, 20))
        self.fire()
        self.assertEqual([x[0] for x in self.calls], ['disconnect'])

    def test_a_change_and_an_invalidated_level_reach_the_line(self):
        self.seed(bluez_part('left', 100), bluez_part('right', 100), bluez_part('case', 20))
        case = LIBERTY_5_PATH + '/battery_case'
        self.batteries.properties_changed(reader.BATTERY_INTERFACE, {'Percentage': 21, 'Charging': True}, [], path=case)
        self.assertEqual(self.lines[-1]['case'], 21)
        self.assertTrue(self.lines[-1]['caseCharging'])
        # BlueZ drops both properties when its stream closes. A part going
        # unknown is a line; all of them gone is BlueZ's channel closed, which
        # leaves the last line standing rather than a line with no levels.
        for part in ('left', 'right'):
            self.batteries.properties_changed(reader.BATTERY_INTERFACE, {}, ['Percentage', 'Charging'],
                                              path=LIBERTY_5_PATH + '/battery_' + part)
        self.assertEqual(self.levels(self.lines[-1]), (False, -1, -1, 21))
        before = len(self.lines)
        self.batteries.properties_changed(reader.BATTERY_INTERFACE, {}, ['Percentage', 'Charging'], path=case)
        self.assertEqual(len(self.lines), before)

    def test_parts_added_later_arrive_by_signal(self):
        self.seed()
        self.assertEqual(self.lines, [])
        self.assertFalse(self.batteries.reads_stream)
        self.batteries.interfaces_added(*bluez_part('left', 64))
        self.assertEqual(self.levels(self.lines[-1]), (False, 64, -1, -1))
        self.batteries.interfaces_added(*bluez_part('right', None))
        self.assertEqual(self.levels(self.lines[-1]), (False, 64, -1, -1))

    def test_removed_parts_say_nothing_and_give_the_channel_back_after_bluetoothd_goes(self):
        self.seed(bluez_part('left', 100))
        before = len(self.lines)
        path, interfaces = bluez_part('left', 100)
        self.batteries.interfaces_removed(path, list(interfaces))
        self.assertEqual(len(self.lines), before)
        self.assertIsNone(self.batteries.reading(LIBERTY_5))
        self.batteries.clear()
        self.takeover.clear()
        self.f.supervise()
        self.assertEqual([x[0] for x in self.calls], ['connect'])

    def test_a_channel_of_our_own_wins_over_bluez(self):
        incoming, outgoing = os.pipe()
        self.addCleanup(os.close, outgoing)
        self.f.reader = reader.Reader(incoming, self.f.state)
        self.addCleanup(self.f.reader.close, 'test complete')
        self.seed(bluez_part('left', 100), bluez_part('right', 100), bluez_part('case', 20))
        self.assertEqual(self.lines, [])

    def test_a_part_from_another_source_is_shown_but_does_not_claim_the_stream(self):
        self.seed(bluez_part('left', 50, source='HFP'))
        self.assertEqual(self.lines[-1]['left'], 50)
        self.assertFalse(self.batteries.reads_stream)

    def test_an_error_line_is_followed_by_a_stream_line_even_with_unchanged_levels(self):
        self.seed(bluez_part('left', 100), bluez_part('right', 100), bluez_part('case', 20))
        self.f.state.stream_down('lost')
        self.assertFalse(self.lines[-1]['stream'])
        self.f.bluez_reading()
        self.assertTrue(self.lines[-1]['stream'])
        self.assertNotIn('error', self.lines[-1])

    def test_another_device_or_an_unknown_part_is_not_this_one(self):
        other = '/org/bluez/hci0/dev_78_5E_A2_76_7F_20'
        self.batteries.seed({
            other + '/battery_left': {reader.BATTERY_INTERFACE: {
                'Device': other, 'Identifier': 'left', 'Percentage': 10}},
            LIBERTY_5_PATH + '/battery_x': {reader.BATTERY_INTERFACE: {
                'Device': LIBERTY_5_PATH, 'Identifier': 'stem', 'Percentage': 10}},
        })
        self.assertEqual(self.lines, [])
        self.assertIsNone(self.batteries.reading(LIBERTY_5))

    def test_when_our_own_channel_goes_bluez_takes_over_at_once(self):
        incoming, outgoing = os.pipe()
        self.addCleanup(os.close, outgoing)
        self.seed(bluez_part('left', 100), bluez_part('right', 100), bluez_part('case', 20))
        self.f.take_socket(incoming)
        self.f.reader.close('message stream closed by the device')
        self.assertTrue(self.lines[-1]['stream'])
        self.assertEqual(self.levels(self.lines[-1]), (False, 100, 100, 20))

    # -- taking the channel back (BlueZ 5.88 with Experimental on) ----------

    def send(self, f, fd, data):
        os.write(fd, data)
        f.reader.on_io(f.reader.fd, harness.FakeGLib.IO_IN)

    def test_a_connect_that_brings_no_socket_was_bluez_and_starts_a_takeover(self):
        # The WH-CH720N on 2026-12-14: BlueZ held its channel and published
        # nothing, its battery being one byte, and our ConnectProfile opened
        # BlueZ's channel again rather than ours.
        # The first ask finds BlueZ's channel open and gets the empty success
        # BlueZ gives for a channel already open; the second drops it first.
        sony = self.follower(SONY)
        sony.supervise()
        self.assertEqual([x[:2] for x in self.calls], [('connect', SONY)])
        self.calls[-1][2]['reply_handler']()
        self.assertFalse(self.takeover.bluez)
        self.fire()
        self.assertEqual([x[:2] for x in self.calls][-1], ('disconnect', SONY))
        self.answer_disconnects()
        self.assertEqual(self.calls[-1][:2], ('connect', SONY))
        self.calls[-1][2]['reply_handler']()
        self.assertTrue(self.takeover.bluez)
        self.fire()
        self.assertEqual(self.calls[-1][:2], ('disconnect', SONY))
        self.answer_disconnects()
        self.assertEqual(len(self.reprobes), 1)

    def test_an_empty_success_for_a_channel_already_open_is_not_bluez(self):
        # Before 5.88 too, a channel BlueZ counts as open — one of ours,
        # refused before its device was followed — is answered with a success
        # and no socket. That alone must not switch the reader to takeovers.
        sony = self.follower(SONY)
        sony.supervise()
        self.calls[-1][2]['reply_handler']()
        self.assertFalse(self.takeover.bluez)
        self.fire()
        self.answer_disconnects()
        self.socket(sony)
        self.calls[-1][2]['reply_handler']()
        self.assertFalse(self.takeover.bluez)
        self.assertEqual(self.reprobes, [])

    def test_a_connect_that_brought_our_socket_is_the_bluez_before_5_88(self):
        # BlueZ answers a profile of ours only after our NewConnection has been
        # answered, so the socket is here before the success.
        sony = self.follower(SONY)
        sony.supervise()
        self.socket(sony)
        self.calls[-1][2]['reply_handler']()
        self.assertFalse(self.takeover.bluez)
        self.fire()
        self.assertEqual([x[0] for x in self.calls], ['connect'])
        self.assertEqual(self.reprobes, [])

    def test_one_takeover_serves_every_device_that_wants_one_and_leaves_ours_alone(self):
        self.takeover.bluez = True
        jbl, sony = self.follower(JBL), self.follower(SONY)
        self.socket(self.f)
        for f in (self.f, jbl, sony):
            f.supervise()
        self.fire()
        self.assertEqual(sorted(x[1] for x in self.calls), sorted([JBL, SONY]))
        self.assertTrue(self.f.has_channel())
        self.answer_disconnects()
        self.assertEqual(len(self.reprobes), 1)

    def test_the_jbl_gets_its_ble_address_back_from_the_channel_the_takeover_opens(self):
        self.takeover.bluez = True
        jbl = self.follower(JBL)
        jbl.supervise()
        self.fire()
        self.answer_disconnects()
        self.reprobes.pop()()
        fd = self.socket(jbl)
        self.send(jbl, fd, b''.join(canonical.frame('jbl', 'gfps', key) for key in ('model', 'ble', 'battery')))
        line = self.lines[-1]
        self.assertEqual((line['address'], line['modelId'], line['bleAddress']), (JBL, '71f20a', '64:3B:E9:EB:E3:0B'))
        self.assertEqual(self.levels(line), (False, 70, 80, 67))

    def test_a_device_still_without_a_channel_waits_longer_each_time(self):
        self.takeover.bluez = True
        disconnects = lambda: len([c for c in self.calls if c[0] == 'disconnect'])
        self.f.supervise(); self.fire(); self.answer_disconnects()
        self.reprobes.pop()()
        self.now += 15
        self.f.supervise(); self.fire()
        self.assertEqual(disconnects(), 1)
        self.now += 10
        self.f.supervise(); self.fire()
        self.assertEqual(disconnects(), 2)
        self.answer_disconnects(); self.reprobes.pop()()
        self.assertEqual(self.f.takeover_due - self.now, 2 * reader.TAKEOVER_BACKOFF_FIRST)
        self.socket(self.f)
        self.assertEqual((self.f.takeovers, self.f.takeover_due), (0, 0))

    def test_two_takeovers_are_a_pause_apart_and_never_overlap(self):
        self.takeover.bluez = True
        sony = self.follower(SONY)
        self.f.supervise(); self.fire()
        sony.supervise()
        self.assertEqual(self.takeovers_scheduled(), [])
        self.answer_disconnects()
        self.reprobes.pop()()
        self.assertEqual(self.takeovers_scheduled(), [reader.TAKEOVER_PAUSE * 1000])

    def takeovers_scheduled(self):
        return [t[0] for t in self.glib.timers if t[1] == self.takeover.run]

    def test_the_first_takeover_waits_for_the_device_to_settle_and_wakes_on_time(self):
        # On the WH-CH720N a takeover two seconds after it connected lost to its
        # hands-free profile coming up after it; one at thirty seconds held.
        sony = self.follower(SONY)
        sony.takeover_due = self.now + reader.TAKEOVER_SETTLE
        self.takeover.bluez = True
        sony.supervise()
        self.assertEqual(self.takeovers_scheduled(), [])
        self.assertEqual([t[0] for t in self.glib.timers], [reader.TAKEOVER_SETTLE * 1000 + 100])
        self.now += reader.TAKEOVER_SETTLE
        self.fire()
        self.assertEqual(self.takeovers_scheduled(), [0])

    def test_a_refresh_cycles_our_own_channel_without_a_word_in_between(self):
        self.seed(bluez_part('left', 100), bluez_part('right', 100), bluez_part('case', 20))
        battery = bytes([3, 3, 0, 3, 90, 90, 20])
        fd = self.socket(self.f)
        self.send(self.f, fd, battery)
        before = len(self.lines)
        self.f.refresh()
        self.fire()
        self.assertFalse(self.f.has_channel())
        self.assertEqual([x[0] for x in self.calls], ['disconnect'])
        # BlueZ's parts going unknown as its channel is dropped is the takeover
        # itself, not news.
        for part in ('left', 'right', 'case'):
            self.batteries.properties_changed(reader.BATTERY_INTERFACE, {}, ['Percentage', 'Charging'],
                                              path=LIBERTY_5_PATH + '/battery_' + part)
        self.assertEqual(len(self.lines), before)
        self.answer_disconnects()
        self.reprobes.pop()()
        # A refresh is not an outage: no wait is added for the next takeover.
        self.assertEqual(self.f.takeovers, 0)
        fd = self.socket(self.f)
        self.send(self.f, fd, battery)
        self.assertEqual(len(self.lines), before + 1)
        self.assertEqual(self.levels(self.lines[-1]), (False, 90, 90, 20))

    def test_our_channel_closing_leaves_the_error_not_bluez_empty_parts(self):
        # BlueZ keeps its parts, levels unknown, once the takeover dropped its
        # channel; when the earbuds later close ours, those are no reading.
        self.seed(bluez_part('left', None), bluez_part('right', None), bluez_part('case', None))
        fd = self.socket(self.f)
        self.send(self.f, fd, bytes([3, 3, 0, 3, 90, 90, 20]))
        self.f.reader.close('message stream closed by the device')
        self.assertEqual(self.lines[-1], {'address': LIBERTY_5, 'stream': False,
                                          'error': 'message stream closed by the device'})
        self.now += 60
        self.f.supervise()
        self.assertFalse(self.lines[-1]['stream'])

    def test_a_takeover_that_does_not_hold_twice_is_reported(self):
        self.takeover.bluez = True
        sony = self.follower(SONY)
        for _ in range(2):
            self.now = max(self.now, sony.takeover_due) + 1
            sony.supervise(); self.fire(); self.answer_disconnects()
            self.reprobes.pop()()
        self.assertEqual(self.lines[-1], {'address': SONY, 'stream': False,
                                          'error': 'cannot take the message stream back from BlueZ'})

    def test_a_refresh_without_a_channel_keeps_the_wait_a_failed_takeover_set(self):
        self.takeover.bluez = True
        self.f.supervise(); self.fire(); self.answer_disconnects(); self.reprobes.pop()()
        self.now += reader.TAKEOVER_PAUSE + 1
        self.f.refresh(); self.fire()
        self.assertEqual(len([c for c in self.calls if c[0] == 'disconnect']), 1)
        self.assertEqual(self.f.takeovers, 1)

    def test_refreshes_cycle_our_channel_no_more_than_every_thirty_seconds(self):
        self.takeover.bluez = True
        cycles = lambda: len(self.reprobes) + len([t for t in self.glib.timers if t[1] == self.takeover.run])
        self.socket(self.f)
        self.f.refresh(); self.fire(); self.answer_disconnects(); self.reprobes.pop()()
        self.socket(self.f)
        self.now += reader.TAKEOVER_PAUSE + 1
        self.f.refresh()
        self.assertEqual(cycles(), 0)
        self.now += reader.TAKEOVER_CYCLE_PAUSE
        self.f.refresh()
        self.assertEqual(cycles(), 1)

    def test_a_headset_with_no_message_stream_is_not_taken_over(self):
        self.takeover.bluez = True
        bose = self.follower('04:52:C7:00:00:01')
        bose.uuids = ['0000110b-0000-1000-8000-00805f9b34fb']
        bose.supervise(); self.fire()
        self.assertEqual(self.calls, [])
        self.assertEqual(self.lines[-1]['error'], 'the device has no Fast Pair message stream')

    def test_an_answer_from_a_bluetoothd_that_has_gone_cannot_end_a_newer_takeover(self):
        self.takeover.bluez = True
        self.f.supervise(); self.fire(); self.answer_disconnects()
        stale = self.reprobes.pop()
        self.takeover.clear()
        self.takeover.bluez = True
        sony = self.follower(SONY)
        sony.supervise(); self.fire()
        self.assertTrue(self.takeover.busy)
        stale()
        self.assertTrue(self.takeover.busy)
