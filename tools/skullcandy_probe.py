#!/usr/bin/python3
"""Probe Skullcandy headphones over SPP (Bragi BOS AT) and log every byte.

Usage:
    tools/skullcandy_probe.py [--listen SECONDS] [--cycle MODE[,MODE...]]
                              [--redact-sn] <address>

Opens standard SPP (`00001101-0000-1000-8000-00805f9b34fb`) through BlueZ
(a Profile1 registration, as skullcandy-bridge does), queries device info
(`AT.DEVINFO?`), audio state (`AT.UIAUDIO?`), and exact battery
(`AT.SYSINFO=battery`), and prints timestamps with raw hex and ASCII for every
TX and RX chunk (preserving partial and coalesced reads).

By default the probe only reads. With `--cycle`:
  - Initial mode is read first; if unknown, the probe aborts with exit 3
    without sending any write command.
  - Mode changes are audible.
  - Initial mode is restored in a `finally` block and verified by readback.
    If restoration fails (link dropped, device disagreed), the probe prints
    `RESTORE FAILED` and exits 2.

Switch `useModeControl` off first if skullcandy-bridge is already holding SPP.

Exit codes: 0 done, 1 link/setup error, 2 restoration failed, 3 initial state unknown.
"""
import argparse
import os
import re
import select
import sys
import time

PROFILE_PATH = "/io/github/ncr/omaphones/skullcandy_probe"
SPP_UUID = "00001101-0000-1000-8000-00805f9b34fb"
ADDRESS = re.compile(r"^([0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}$")

EXIT_OK = 0
EXIT_LINK = 1
EXIT_NOT_RESTORED = 2
EXIT_NO_INITIAL = 3

VALID_MODES = ("off", "anc", "ambient")
REPLY_TIMEOUT = 2.0
SETTLE = 0.35


def parse_devinfo(lines):
    info = {}
    for line in lines:
        s = line.strip()
        if ":" in s and not s.startswith(".DEVINFO"):
            k, v = s.split(":", 1)
            info[k.strip().lower()] = v.strip()
    return info or None


def parse_battery(lines):
    for line in lines:
        m = re.match(r"^(?:\.SYSINFO:\s*)?local:\s*(-?\d+)\s*$", line.strip())
        if m:
            val = int(m.group(1))
            if 0 <= val <= 100:
                return val
            return None
    return None


def parse_uiaudio(lines):
    anc = None
    transparency = None
    for line in lines:
        s = line.strip().lower()
        if s == "anc: on":
            anc = True
        elif s == "anc: off":
            anc = False
        elif s == "transparency: on":
            transparency = True
        elif s == "transparency: off":
            transparency = False
    if anc is None or transparency is None:
        return None
    if anc and transparency:
        return None
    if anc:
        return "anc"
    if transparency:
        return "ambient"
    return "off"


def mode_commands(current, target):
    """AT command sequence to transition between modes."""
    if target == "anc":
        return ["AT.UIAUDIO=anc,on"]
    if target == "ambient":
        return ["AT.UIAUDIO=transparency,on"]
    if target == "off":
        if current == "anc":
            return ["AT.UIAUDIO=anc,off"]
        if current == "ambient":
            return ["AT.UIAUDIO=transparency,off"]
        return ["AT.UIAUDIO=anc,off", "AT.UIAUDIO=transparency,off"]
    return []


def format_rx_ascii(data):
    return repr(data.decode("utf-8", "replace"))


class Probe:
    """Line-buffered Bragi AT conversation over an io with write() and read()."""

    def __init__(self, io, out, clock=time.monotonic, redact_sn=False):
        self.io = io
        self.out = out
        self.clock = clock
        self.start = clock()
        self.redact_sn = redact_sn
        self.buffer = bytearray()
        self.closed = False

    def say(self, text):
        self.out("%7.3fs %s" % (self.clock() - self.start, text))

    def _display_bytes(self, data):
        if self.redact_sn:
            text = data.decode("utf-8", "replace")
            redacted = re.sub(r"(sn:\s*)([^\r\n]+)", r"\1<REDACTED>", text)
            if redacted != text:
                enc = redacted.encode("utf-8")
                return enc.hex(" "), repr(redacted) + " [sn redacted]"
        return data.hex(" "), format_rx_ascii(data)

    def send_raw(self, cmd):
        wire = (cmd + "\r\n").encode("ascii")
        if self.closed:
            self.say("not sent, link closed: %s" % cmd)
            return False
        self.say("TX  %s  | %r" % (wire.hex(" "), wire.decode("ascii")))
        try:
            self.io.write(wire)
            return True
        except OSError as error:
            self.closed = True
            self.say("write failed: %s" % error)
            return False

    def query(self, cmd, timeout=REPLY_TIMEOUT):
        """Send one AT command and collect lines until OK or ERROR.

        Preserves any trailing bytes left in self.buffer after the terminator.
        Returns (status, lines) where status is 'OK', 'ERROR', or None on timeout/close.
        """
        if not self.send_raw(cmd):
            return None, []
        lines = []
        deadline = self.clock() + timeout
        while not self.closed:
            while b"\n" in self.buffer:
                raw_line, rest = self.buffer.split(b"\n", 1)
                self.buffer = bytearray(rest)
                text = raw_line.rstrip(b"\r").decode("utf-8", "replace")
                if self.redact_sn:
                    text = re.sub(r"(sn:\s*)(.+)", r"\1<REDACTED>", text)
                stripped = text.strip()
                if not stripped:
                    continue
                if stripped.startswith("Sink Status:"):
                    self.say("    async %r" % stripped)
                    continue
                if stripped == "OK":
                    return "OK", lines
                if stripped == "ERROR":
                    return "ERROR", lines
                lines.append(text)
            remaining = deadline - self.clock()
            if remaining <= 0:
                self.say("    timeout waiting for reply to %s" % cmd)
                return None, lines
            data = self.io.read(remaining)
            if data is None:
                self.closed = True
                self.say("link closed")
                return None, lines
            if not data:
                continue
            hx, asc = self._display_bytes(data)
            self.say("RX  %s  | %s" % (hx, asc))
            self.buffer += data
        return None, lines

    def listen(self, seconds):
        deadline = self.clock() + seconds
        while not self.closed:
            remaining = deadline - self.clock()
            if remaining <= 0:
                break
            data = self.io.read(remaining)
            if data is None:
                self.closed = True
                self.say("link closed")
                break
            if not data:
                continue
            hx, asc = self._display_bytes(data)
            self.say("RX  %s  | %s" % (hx, asc))
            self.buffer += data
            while b"\n" in self.buffer:
                raw_line, rest = self.buffer.split(b"\n", 1)
                self.buffer = bytearray(rest)
                stripped = raw_line.rstrip(b"\r").decode("utf-8", "replace").strip()
                if stripped:
                    self.say("    unsolicited %r" % stripped)

    def read_mode(self):
        status, lines = self.query("AT.UIAUDIO?")
        if status != "OK":
            return None
        mode = parse_uiaudio(lines)
        self.say("    parsed mode=%s" % mode)
        return mode

    def read_battery(self):
        status, lines = self.query("AT.SYSINFO=battery")
        if status != "OK":
            return None
        bat = parse_battery(lines)
        self.say("    parsed battery=%s" % bat)
        return bat

    def set_mode(self, current, target):
        cmds = mode_commands(current, target)
        for cmd in cmds:
            status, _ = self.query(cmd)
            if status != "OK":
                self.say("    command %s returned %s" % (cmd, status))
                return False, None
        self.listen(SETTLE)
        actual = self.read_mode()
        ok = actual == target and not self.closed
        self.say("    set mode %s -> actual=%s (%s)" % (target, actual, "ok" if ok else "MISMATCH"))
        return ok, actual


def run(io, modes, listen, out, clock=time.monotonic, redact_sn=False):
    probe = Probe(io, out, clock=clock, redact_sn=redact_sn)
    st, lines = probe.query("AT.DEVINFO?")
    if st == "OK":
        info = parse_devinfo(lines) or {}
        if redact_sn and "sn" in info:
            info["sn"] = "<REDACTED>"
        probe.say("    parsed devinfo=%s" % info)
    initial_mode = probe.read_mode()
    probe.read_battery()

    if probe.closed:
        return EXIT_LINK

    if not modes:
        if listen > 0:
            probe.say("== listening %.1fs for unsolicited traffic ==" % listen)
            probe.listen(listen)
        return EXIT_LINK if probe.closed else EXIT_OK

    if initial_mode is None:
        probe.say("initial mode unknown; aborting writes")
        return EXIT_NO_INITIAL

    exit_code = EXIT_OK
    current_mode = initial_mode
    try:
        probe.say("== cycling modes: %s (initial=%s) ==" % (",".join(modes), initial_mode))
        for target in modes:
            ok, actual = probe.set_mode(current_mode, target)
            if actual is not None:
                current_mode = actual
            if not ok:
                exit_code = EXIT_LINK if probe.closed else exit_code
            if probe.closed:
                break
        if listen > 0 and not probe.closed:
            probe.say("== listening %.1fs for unsolicited traffic ==" % listen)
            probe.listen(listen)
    finally:
        restored = True
        probe.say("== restoring mode to %s ==" % initial_mode)
        if probe.closed:
            restored = False
        else:
            ok, actual = probe.set_mode(current_mode, initial_mode)
            restored = ok and actual == initial_mode
        if not restored:
            probe.say("RESTORE FAILED: check headset mode manually")
            exit_code = EXIT_NOT_RESTORED
    return exit_code


class FdIO:
    def __init__(self, fd):
        self.fd = fd

    def write(self, data):
        sent = 0
        while sent < len(data):
            sent += os.write(self.fd, data[sent:])

    def read(self, timeout):
        ready, _, _ = select.select([self.fd], [], [], max(0.0, timeout))
        if not ready:
            return b""
        try:
            chunk = os.read(self.fd, 4096)
        except OSError:
            return None
        return None if not chunk else chunk


def open_spp(address):
    import dbus
    import dbus.mainloop.glib
    import dbus.service
    from gi.repository import GLib

    dbus.mainloop.glib.DBusGMainLoop(set_as_default=True)
    bus = dbus.SystemBus()
    objects = dbus.Interface(bus.get_object("org.bluez", "/"),
                             "org.freedesktop.DBus.ObjectManager").GetManagedObjects()
    wanted = address.upper()
    device_path = None
    for path, ifaces in objects.items():
        dev = ifaces.get("org.bluez.Device1")
        if dev and str(dev.get("Address", "")).upper() == wanted:
            device_path = str(path)
            if bool(dev.get("Connected", False)):
                break
    if not device_path:
        raise RuntimeError("no paired device with address %s" % address)

    dev_iface = dbus.Interface(bus.get_object("org.bluez", device_path), "org.bluez.Device1")
    manager = dbus.Interface(bus.get_object("org.bluez", "/org/bluez"), "org.bluez.ProfileManager1")
    loop = GLib.MainLoop()
    got = {"fd": None, "err": None}

    class Profile(dbus.service.Object):
        @dbus.service.method("org.bluez.Profile1", in_signature="", out_signature="")
        def Release(self):
            pass

        @dbus.service.method("org.bluez.Profile1", in_signature="oha{sv}", out_signature="")
        def NewConnection(self, _path, fd, _props):
            got["fd"] = fd.take()
            loop.quit()

        @dbus.service.method("org.bluez.Profile1", in_signature="o", out_signature="")
        def RequestDisconnection(self, _path):
            pass

    profile = Profile(bus, PROFILE_PATH)
    manager.RegisterProfile(PROFILE_PATH, SPP_UUID, {
        "Name": "Omaphones Skullcandy Probe",
        "Role": "client",
        "RequireAuthentication": dbus.Boolean(False),
        "RequireAuthorization": dbus.Boolean(False),
    }, timeout=5)

    timer = GLib.timeout_add(8000, lambda: (got.update(err="timeout"), loop.quit(), False)[-1])
    try:
        dev_iface.ConnectProfile(
            SPP_UUID,
            reply_handler=lambda: None,
            error_handler=lambda err: (got.update(err=str(err)), loop.quit()),
            timeout=10,
        )
        loop.run()
    finally:
        try:
            GLib.source_remove(timer)
        except Exception:
            pass

    def cleanup():
        if got["fd"] is not None:
            try:
                os.close(got["fd"])
            except OSError:
                pass
            got["fd"] = None
        try:
            manager.UnregisterProfile(PROFILE_PATH, timeout=5)
        except Exception:
            pass
        profile.remove_from_connection()

    if got["fd"] is None:
        cleanup()
        raise RuntimeError("cannot open SPP channel: %s" % got["err"])
    return got["fd"], cleanup


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("address", help="Classic Bluetooth address (XX:XX:XX:XX:XX:XX)")
    parser.add_argument("--listen", type=float, default=3.0,
                        help="seconds to listen for unsolicited traffic (default: 3.0)")
    parser.add_argument("--cycle", default="",
                        help="comma-separated modes to cycle (off,anc,ambient)")
    parser.add_argument("--redact-sn", action="store_true",
                        help="redact serial number from AT.DEVINFO? output")
    args = parser.parse_args()

    if not ADDRESS.match(args.address):
        parser.error("not a Bluetooth address: %r" % args.address)
    modes = []
    if args.cycle.strip():
        for part in args.cycle.split(","):
            mode = part.strip().lower()
            if mode not in VALID_MODES:
                parser.error("invalid mode %r (expected off, anc, or ambient)" % mode)
            modes.append(mode)

    try:
        fd, cleanup = open_spp(args.address)
    except Exception as error:
        print("error: %s" % error, file=sys.stderr)
        return EXIT_LINK

    try:
        return run(FdIO(fd), modes, args.listen,
                   lambda line: print(line, flush=True), redact_sn=args.redact_sn)
    except KeyboardInterrupt:
        print("interrupted", file=sys.stderr)
        return EXIT_LINK
    finally:
        cleanup()


if __name__ == "__main__":
    sys.exit(main())
