# The bridge contract

A bridge is one process that holds one link to one device and mirrors its
listening mode — or, where the device has none, its battery. Fourteen exist — `jbl-bridge`, `sony-bridge`, `samsung-bridge`,
`nothing-bridge`, `xiaomi-bridge`, `soundcore-bridge`, `oppo-bridge`, `bose-bridge`, `tozo-bridge`, `huawei-bridge`, `redmi-bridge`, `earfun-bridge`, `airoha-bridge`, `skullcandy-bridge` — and the shell does not
care which is running: they all print the same lines, read the same commands
and end the same four ways. This file is that contract, written once. A
bridge's docstring says what is particular to its protocol and points here
for the rest.

Which bridge a device gets, and what it is started with, is the device's row
in `BACKENDS` in `Model.js`. `DeviceFollower.qml` starts it, feeds it stdin,
reads its stdout line by line and acts on its exit code.

## Command line

```
<brand>-bridge <args as the BACKENDS row lists them>
<brand>-bridge -h | --help          # usage on stdout, exit 0
```

The Classic-channel bridges take the device's Bluetooth address. `sony-bridge`
takes the MDR UUID to register after it and the name the headset reports after
that. `nothing-bridge` takes the reported name after the address to select
its model-specific RFCOMM channel; omitting the name retains channel 15.
`redmi-bridge` takes the reported name the same way, optionally: without it
the bridge is the Redmi Buds 5's, and the Buds 3 Pro's row passes it.
`jbl-bridge` takes the BLE address the Fast Pair stream announced and the
Fast Pair model id. A bridge validates its arguments before doing anything
else: an address that is not one is exit 4 with an error line, never a string
handed to BlueZ or a child process.

## stdout: one JSON object per line

Every line is the device's whole state as the bridge knows it, and a line goes
out on every change — the first reading, a mode the user set, a mode the
device changed on its own. Flush after every line. Keys:

| key | type | meaning |
|:--|:--|:--|
| `modes` | bool | required. `true`: the device answered and the row is live. `false`: something is wrong, and `error` says what |
| `error` | string | with `modes: false` — the one sentence the panel shows |
| `mode` | string | `off` · `anc` · `ambient` · `talkthru` — `MODE_ORDER` in `Model.js`, the names every bridge may use; a row in `BACKENDS` may allow more in its `extraModes` (TOZO: `wind`, `leisure`, `adaptive`). On a row with `customModes` (Bose) also `custom<index>`, a slot the owner set up on the device, by its own index (`custom2`), and `other`, a slot the bridge cannot name: no button is lit |
| `available` | list | the modes this device has, from the list above. Absent means all four (the JBL protocol has fixed slots); otherwise list exactly what the device offers |
| `level` | int | the Ambient dial — Sony 0-20, Soundcore 1-5, JBL Tour Pro 3 1-7; the range is the row's `ambient` in `BACKENDS`. Only on a device that has one |
| `voice` | bool | the switch beside the dial — Focus on voice (Sony), wind noise reduction (Soundcore). Only with `level` |
| `worn` | bool | a wear sensor: on the ears or not. Sent only after the device has said; a device that never says never carries the key |
| `strength` | int | a numeric ANC strength while in ANC (JBL Tour Pro 3, 1-7, Soundcore Liberty 4 Pro, 1-5); the range is the row's `strength` in `BACKENDS`. Only on a device that has one |
| `modeLabels` | object | on a row with `customModes`: each `custom<index>` in `available` -> the name the device gives it. A custom mode without one is numbered by the panel ("Custom 1"). Not carried forward by `DeviceFollower.qml`, so send it on every line that lists custom modes |
| `ancLevel` | string | how strong the noise cancelling is: `low` · `mid` · `high` · `adaptive` (Nothing). With `ancLevels` |
| `ancLevels` | list | the strengths this device grades in, from the four above, weakest first |
| `latency` | bool | the low-latency switch (Nothing). Only after the device has answered for it |
| `battery` | object | `{"left", "right", "case", "headset"}` 0-100 for the parts the device reports, `"charging": [names]`, `"caseStale": bool` when the case reading is the last one seen rather than a live one. A fallback for a device with no Fast Pair stream |
| `settings` | object | what the device lets you set beyond its mode (`jblrtk-bridge`), drawn by `HeadsetSettings.qml`. Every key is optional and one that is missing draws nothing: `eq` (`off`, a preset's name or `custom`), `eqCurve` (ten gains in dB, 32 Hz to 16 kHz, as the device answered), `voiceAware` `{on, level 1-3}`, `autoOff` `{on, minutes}`, `smartAudio` (`normal` · `video`, or `other` for a setting neither command makes), `balance` `{on, level 84-116}` with 100 the centre, `voicePrompts` bool, `safeSound` bool. Send the whole object on every line |

Keys a line omits keep their last value in the shell (`applyAncLine` in
`DeviceFollower.qml` carries `available`, `level`, `voice`, `worn`, `strength`,
`ancLevel`, `ancLevels`, `latency`, `battery` and `settings` forward), so a bridge that reports only
what changed is read correctly — but a bridge that reports the whole state is
simpler to pin, and every bridge here does. For the Soundcore Liberty 4 Pro,
`level` and `strength` describe only the current mode, so the follower clears
those fields when absent.

Report what the device said, not what was asked for: after a set, the
device's own answer or notification is the source of truth, and a bridge does
not print the new mode on the strength of having sent it.

## stdin: one command per line

```
set off | set anc | set ambient | set talkthru
level <n>                        # the Ambient dial (Sony, Soundcore, JBL Tour Pro 3)
strength <n>                     # numeric ANC strength, in ANC only (JBL Tour Pro 3, Soundcore Liberty 4 Pro)
level low | mid | high | adaptive  # ANC strength (Nothing); turns ANC on at it
voice on | off
latency on | off
eq off | <preset>                # the rest: jblrtk-bridge, one per key in `settings`
voiceaware off | 1 | 2 | 3
autooff off | 30 | 60 | 120
smartaudio normal | video
balance off | <84..116>
voiceprompts on | off
safesound on | off
```

A command for a mode or a switch the device does not have is ignored — the
panel does not draw a button the bridge did not list, so such a line is a
caller's mistake, not a reason to send a frame. Nothing is sent before the
device has answered for its mode.

## Exit codes

| code | meaning | what the shell does |
|:--|:--|:--|
| `0` | clean stop: SIGTERM or SIGINT, or the widget closed the pipe | restarts after the current pause (10 s at first) |
| `1` | transient: the channel never opened, the handshake went unanswered, the link dropped. Says nothing about the device | doubles the pause (up to 5 min) and restarts; shows the error line |
| `3` | linked but silent: connected, asked, heard nothing. This device speaks the channel but not this part of it | parks the address for the session — no restart, no error shown. `r` in the panel clears it |
| `4` | setup failure: bad arguments, a missing Python module, a missing helper program. About this machine | doubles the pause and restarts; shows the error line |

`jbl-bridge` remembers silent models between sessions, in
`$XDG_STATE_HOME/omaphones/mode-support.json`, and exits 3 for one without
opening a link. The shell does not read that file. A verdict holds only for the
handles it was heard on, so a model that gains a row in `MODELS` is asked again.

A silent device must be exit 3, not 1: exit 1 dials it again every few
seconds all afternoon.

## Lifecycle

- **One holder.** The device's channel carries both the commands and the
  device's own notifications, and BlueZ hands an RFCOMM profile to one
  registrant. One process owns the link; the widget talks to it through the
  pipe.
- **Die with the shell.** `PR_SET_PDEATHSIG` with SIGTERM, armed first thing,
  and `os._exit(0)` if the parent is already gone. An orphaned bridge keeps the
  registration and the channel, and every bridge started afterwards gets
  nothing.
- **A closed pipe is a clean stop.** EOF or EPIPE on stdout is the widget
  going away: exit 0, without a traceback onto the dead pipe.
- **Profile1 registration** (the D-Bus bridges) at
  `/io/github/ncr/omaphones/<brand>`, `Role` `client`, no authorisation,
  `ConnectProfile` made asynchronously with the long timeout BlueZ needs, and
  `br-connection-busy` on the first attempt retried rather than reported.
  `sony-bridge` and `samsung-bridge` are the two to read.
- **Per-model rows.** Where a bridge has to decide something per model — an
  offset, a question to ask — it is a `MODELS` table keyed by something known
  before the first frame goes out (vendor UUID suffix, reported name), with
  `UNKNOWN` for a model nobody has held. A pinned model's row is not edited
  for another model's sake.
- **The system Python.** The first line is `#!/usr/bin/python3`: the modules
  below exist only there, and `env` finds whatever Python the session's PATH
  has first. `tools/check` holds it.
- **No outside dependency.** Omarchy ships `python-dbus`, `python-gobject`
  and `bluez-utils`; a missing one is reported on stdout in the shape above
  and exit 4, never installed.

## Tests

Every bridge has `tests/<brand>_bridge_test.py` on `tests/harness.py`, and
at least one pin under `tests/pins/<brand>/` — the frozen session of one
model: what the device answers, what the bridge writes and prints, frame for
frame. The harness's docstring says how a pin is written. The bridge's only
effects on the world are its writes and its stdout, and a Session captures
both; nothing in the tests touches D-Bus, a socket or a child process.

The canonical owner examples are JBL TUNE230NC TWS and Sony WH-CH720N,
prepared by @ncr. `docs/CANONICAL-TESTS.md` maps their captures, pins, fault
cases, shared battery tests and live integration check. Use that coverage
as the reference for new support, with the new device's own observed frames.


### TOZO NC9 Pro extension

`tozo-bridge <classic-address> <reported-name>` uses BlueZ GATT on the earbuds'
public address. It accepts only its owner's model row. Its optional case link
uses the address reported by the earbuds and validates the reverse association.
Case failure preserves modes and earbud battery; a retained case reading has
`caseStale: true`. Charging state is omitted because no encoding was observed.
The six explicit `available` values are `off`, `anc`, `ambient`, `wind`,
`leisure`, `adaptive`. The three additional names are the `extraModes` of the
`tozo` row in `BACKENDS`, and are accepted and drawn only for a backend whose
row lists them; a missing `available` still means the original four.
Their stdin commands are `set wind`, `set leisure`, `set adaptive`, following
the same device-reported-state rule as the existing commands.


### HUAWEI FreeBuds SE 2 extension

`huawei-bridge <classic-address> <reported-name>` opens RFCOMM channel 1
directly and accepts only its owner's model row. The model has no noise
control: every line is `"modes": true, "available": []` with the `battery`
object, so the panel draws no mode row and every stdin command is ignored
without a frame. Exit 3 means the battery query went unanswered. The
earbuds serve the channel to one client: while a phone's AI Life app holds
it, they refuse the connection, which is exit 1 with an error line saying so.


### EarFun Air Pro 4 extension

`earfun-bridge <classic-address> <reported-name>` opens standard SPP through a
Profile1 and accepts only its owner's model row; a name with no row is exit 4.
It reports the mode only, `available` `off`, `anc`, `ambient`: the battery is
the Fast Pair stream's. The earbuds neither acknowledge a set nor announce a
change, so after a set the bridge asks every second, at most five times, until
they report the mode that was set, and asks again every 10 s besides. Exit 3
means the mode get went unanswered twice.


### Skullcandy Crusher ANC 2 extension

`skullcandy-bridge <classic-address> <reported-name>` opens standard SPP
(`00001101-0000-1000-8000-00805f9b34fb`) through a Profile1 and accepts only
its owner's model row (`"Crusher ANC 2"`). It speaks Bragi BOS AT ASCII
commands terminated by CRLF: `AT.DEVINFO?` authenticates `man: Skullcandy,
Inc.` (a mismatch, `ERROR`, or timeout is exit 3), `AT.UIAUDIO?` reports
`available` `off`, `anc`, `ambient` (shown as `Stay-Aware` via `modeLabels` in
`Model.js`), and `AT.SYSINFO=battery` reports exact 1% headset battery as
`battery: {"headset": N, "charging": []}`. Mode changes (`set anc`,
`set ambient`, `set off`) are confirmed by readback before publishing and
polled every 10 s alongside battery. `latency` is not exposed because
firmware 5.1.0 marks Latency Mode disabled and rejects
`AT.LATENCY=gaming_mode,on|off` with `ERROR`. The `skullcandy` row in
`BACKENDS` sits above `bose` because the Crusher ANC 2 also lists Bose's
vendor UUIDs; matching the reported name together with the Airoha RACE UUID
keeps Bose headsets on `bose-bridge`.


### Soundcore Liberty 4 Pro extension

The A3954 UUID selects the five-byte model row in `soundcore-bridge`.
The bridge reports the mode and, from a complete `06 01` reply, `level` 1–5
while in Ambient or `strength` 1–5 while in ANC when the slider byte is
recognised. Off carries neither. `level <n>` works in Ambient only and
`strength <n>` in ANC only. The case's linear slider runs from maximum
transparency (`01`) through Normal (`06`) to maximum ANC (`0b`). Ambient
reports `level = 6 - slider` and `level <n>` writes `6 - n`, so panel level 5
is most transparent, matching the other Soundcore models. ANC reports
`strength = slider - 6` and `strength <n>` writes `n + 6`. Each writes the
mode and slider together, preserving bytes 2–4 of the latest complete reply,
and asks `06 01` again
before reporting the level. The original `set` commands retain their
mode-only writes. The wind switch is unavailable.


### JBL Tour Pro 3 extension

`airoha-bridge <classic-address> "JBL Tour Pro 3"` opens the vendor RFCOMM
channel `00000000-0000-0000-0099-aabbccddeeff` through a Profile1 and accepts
only its owner's model row; a name with no row is exit 4. It reports the mode
only, `available` `off`, `anc`, `ambient`, `talkthru` and, while in Ambient, a
`level` 1-7 for the panel's dial (`level <n>` sets it, in Ambient only, and the
bridge asks again before printing it), while in ANC a `strength` 1-7 the same way
(`strength <n>`, ANC only), and `worn` once an ear has spoken: the
battery is the Fast Pair stream's. The bridge asks for the mode once when the channel opens and
then follows the earbuds' own notifications, which they send for a set from
here, from the app and from the touch control alike. The first answer is the
only thing that makes the row live; nothing is sent before it. Exit 3 means
the first get went unanswered for 5 s. The `airoha` row in `BACKENDS` sits
above the JBL row, which these earbuds' Fast Pair address would otherwise reach.


### Redmi Buds 3 Pro extension

`redmi-bridge <classic-address> "Redmi Buds 3 Pro"` picks the bridge's
`MODELS` row for its owner's model; another name is exit 4, and no name is the
Redmi Buds 5 as before. The row adds three things to the Buds 5's
conversation. A mutual authentication goes first and nothing else is sent
until both sides have confirmed; an answer to our challenge that does not
match the bridge's own computation is exit 3, as is a handshake left
unfinished when the first-answer timer fires. Each announcement the earbuds
make (`0E`, `F4`) is answered, because they repeat it until it is. And the
battery is also read from their status reports, which carry it with the
charging bit. The line is the Buds 5's: `available` `off`, `anc`, `ambient`
and the `battery` object.
