// Pure helpers for the Buds widget: which BlueZ device the widget follows, and
// how its battery level turns into text and glyphs. Kept out of Panel.qml so
// the picking rules can be read (and reasoned about) on their own.

var LEVEL_GLYPHS = [
  "\u{f007a}", "\u{f007b}", "\u{f007c}", "\u{f007d}", "\u{f007e}",
  "\u{f007f}", "\u{f0080}", "\u{f0081}", "\u{f0082}", "\u{f0079}"
]

var CHARGING_GLYPHS = [
  "\u{f089c}", "\u{f0086}", "\u{f0087}", "\u{f0088}", "\u{f089d}",
  "\u{f0089}", "\u{f089e}", "\u{f008a}", "\u{f008b}", "\u{f0085}"
]

var HEADPHONES_GLYPH = "\u{f02cb}"

// The bar's mark for a set with a left and a right earbud: Material Design
// Icons' earbuds, from the bar's own font like the glyphs above.
var EARBUDS_GLYPH = "\u{f184f}"
// The glyph is not symmetrical: in its 832 font units of ink the left bud ends
// at 332 and the right one starts at 375. The meter splits there, in the gap,
// not at half the width, or a sliver of the right bud would show the left
// bud's level.
var EARBUDS_GAP = 353.5 / 832

// battery-unknown, a battery with a question mark. Not battery-alert, which is a
// battery with an exclamation mark and says "act on this"; a component that has
// stopped reporting is unknown, not urgent. Not the empty outline either, which
// would claim a level of zero.
var UNKNOWN_GLYPH = "\u{f0091}"

function str(value) {
  return String(value === undefined || value === null ? "" : value)
}

// `omarchy bar set <id> <key> <value>` writes a JSON string unless it is given
// --json, so a widget setting can arrive as "false" or "20" rather than as false
// or 20. A non-empty string is truthy in QML, which would silently invert a
// boolean setting; coerce instead of trusting the type.
function asBool(value, fallback) {
  if (value === undefined || value === null || value === "") return fallback
  if (typeof value === "boolean") return value
  if (typeof value === "number") return value !== 0
  var text = str(value).trim().toLowerCase()
  if (text === "false" || text === "0" || text === "no" || text === "off") return false
  if (text === "true" || text === "1" || text === "yes" || text === "on") return true
  return fallback
}

// Same string-shaped settings as asBool, so a value padded with spaces by hand
// must not read as 0: Number(" ") is 0, which would silently mean "never warn".
function asInt(value, fallback) {
  if (value === undefined || value === null) return fallback
  if (typeof value === "number") return isFinite(value) ? Math.round(value) : fallback
  var text = str(value).trim()
  if (text === "") return fallback
  var number = Number(text)
  return isFinite(number) ? Math.round(number) : fallback
}

// Qt Text defaults to AutoText, which renders anything tag-shaped as rich
// text — and a device names itself, so a crafted name could smuggle <img>
// markup into the panel title, the tooltip or a notification and make the
// shell load a resource of the attacker's choosing. Every string a device
// authored passes through here on its way to a Text; the angle brackets are
// swapped for lookalikes so the string can never read as markup.
function plainText(value) {
  return str(value).replace(/</g, "\u2039").replace(/>/g, "\u203a")
}

// device.name is the writable BlueZ Alias and device.deviceName the read-only
// name the device reports; the user-set alias is preferred deliberately, so
// renaming the buds in the Bluetooth panel renames them in the bar too.
function deviceLabel(device) {
  if (!device) return ""
  var name = plainText(device.name).trim()
  if (name) return name
  var reported = plainText(device.deviceName).trim()
  if (reported) return reported
  return str(device.address)
}

// BlueZ sets Icon from the device class. Earbuds and headsets land on
// audio-headset / audio-headphones; the name check catches the ones that
// arrive with a bare audio-card or no icon at all.
function isAudioDevice(device) {
  if (!device) return false
  if (str(device.icon).toLowerCase().indexOf("audio") !== -1) return true
  var name = deviceLabel(device).toLowerCase()
  return name.indexOf("buds") !== -1
    || name.indexOf("headphone") !== -1
    || name.indexOf("headset") !== -1
    || name.indexOf("airpod") !== -1
}

function matchesFilter(device, filter) {
  var needle = str(filter).trim().toLowerCase()
  if (!needle) return isAudioDevice(device)
  var haystack = (deviceLabel(device) + " " + str(device.address)).toLowerCase()
  return haystack.indexOf(needle) !== -1
}

// Connected beats everything, then a reported battery, then being audio at all.
// `preferAddress` is the set that was connected last and only breaks ties, so a
// device that is connected now always outranks the one you used before. A
// paired-but-disconnected match still beats nothing, so the popup can name the
// earbuds it is waiting for.
function score(device, preferAddress) {
  var points = 0
  if (device.connected) points += 16
  if (device.batteryAvailable) points += 4
  if (isAudioDevice(device)) points += 2
  if (preferAddress && str(device.address).toUpperCase() === str(preferAddress).toUpperCase())
    points += 1
  return points
}

// Every device the widget would consider, best first. The order is the one the
// bar draws its icons in and the one the panel walks with , and . — score
// decides it, and two devices on the same score are ordered by name so the
// icons keep their places between one reading and the next. The list index is
// the last tie-break, because a sort that is not total moves icons about for no
// reason a person can see.
function rankDevices(devices, filter, preferAddress) {
  var list = devices || []
  var rows = []
  for (var i = 0; i < list.length; i++) {
    var device = list[i]
    if (!device) continue
    if (!device.paired && !device.connected) continue
    if (!matchesFilter(device, filter)) continue
    rows.push({
      device: device,
      points: score(device, preferAddress),
      label: deviceLabel(device).toLowerCase(),
      index: i
    })
  }
  rows.sort(function (a, b) {
    if (a.points !== b.points) return b.points - a.points
    if (a.label !== b.label) return a.label < b.label ? -1 : 1
    return a.index - b.index
  })
  var out = []
  for (var j = 0; j < rows.length; j++) out.push(rows[j].device)
  return out
}

function pickDevice(devices, filter, preferAddress) {
  var ranked = rankDevices(devices, filter, preferAddress)
  return ranked.length > 0 ? ranked[0] : null
}

// The addresses the service follows, best first: every connected match, because
// two headsets on one desk are two sets of earbuds and not a competition. With
// nothing connected it falls back to the one device that would have been picked
// — a paired match, most likely the set used last — so the widget can still
// name the earbuds it is waiting for rather than vanishing between them.
function followedAddresses(devices, filter, preferAddress) {
  var ranked = rankDevices(devices, filter, preferAddress)
  var out = []
  for (var i = 0; i < ranked.length; i++)
    if (ranked[i].connected) out.push(str(ranked[i].address))
  if (out.length === 0 && ranked.length > 0) out.push(str(ranked[0].address))
  return out
}

// The device behind an address, which is how a follower stays pinned to the one
// set it was made for: it never re-picks, it looks its own address up again.
// Case-insensitively, because an address that came back from a helper is not
// guaranteed to be cased the way BlueZ writes it.
//
// A machine with two Bluetooth adapters lists the same earbuds once per adapter,
// the one it is connected through and the one it is merely paired with. The
// connected one is the device: asking for the first would, in whichever order
// BlueZ happened to list them, read "not connected" off a pair that is playing.
function deviceByAddress(devices, address) {
  var wanted = str(address).trim().toUpperCase()
  if (wanted === "") return null
  var list = devices || []
  var found = null
  for (var i = 0; i < list.length; i++) {
    if (!list[i] || str(list[i].address).toUpperCase() !== wanted) continue
    if (list[i].connected === true) return list[i]
    if (found === null) found = list[i]
  }
  return found
}

// The followers in the order the bar draws them: connected first, then the set
// used last, then by name, then by the order they were made. Same rule as
// rankDevices, over the followers themselves — they carry connected, address
// and name, which is all the order needs, and asking them rather than their
// devices keeps the panel from having to reach through to BlueZ.
function sortFollowers(followers, preferAddress) {
  var list = followers || []
  var wanted = str(preferAddress).toUpperCase()
  var rows = []
  for (var i = 0; i < list.length; i++) {
    var follower = list[i]
    if (!follower) continue
    var points = 0
    if (follower.connected) points += 16
    if (wanted && str(follower.address).toUpperCase() === wanted) points += 1
    rows.push({
      follower: follower,
      points: points,
      label: str(follower.name).toLowerCase(),
      index: i
    })
  }
  rows.sort(function (a, b) {
    if (a.points !== b.points) return b.points - a.points
    if (a.label !== b.label) return a.label < b.label ? -1 : 1
    return a.index - b.index
  })
  var out = []
  for (var j = 0; j < rows.length; j++) out.push(rows[j].follower)
  return out
}

// Which followed device an IPC caller meant, as an index into the list, and -1
// for a word that names none of them. A substring of the name or the address,
// case-insensitively, the same rule the deviceMatch setting uses — anyone who
// can pin the widget to "jbl" can ask "jbl" for its battery. Nothing named is
// the first device, which is what every no-argument call answers for.
function findByWhich(followers, which) {
  var list = followers || []
  var needle = str(which).trim().toLowerCase()
  if (needle === "") return list.length > 0 ? 0 : -1
  for (var i = 0; i < list.length; i++) {
    var follower = list[i]
    if (!follower) continue
    // Name, address, or the mode backend ("sony", "jbl"): a Sony headset calls
    // itself "WH-CH720N", so the brand a person types is in the backend, not
    // the name.
    var haystack = (str(follower.name) + " " + str(follower.address) + " " + str(follower.controlBackend)).toLowerCase()
    if (haystack.indexOf(needle) !== -1) return i
  }
  return -1
}

// -1 means "no number to show": either nothing is connected or BlueZ has no
// Battery1 for it. Callers must not paint a 0% meter for an unknown level.
function batteryLevel(device) {
  if (!device || !device.connected || !device.batteryAvailable) return -1
  var level = Math.round(Number(device.battery) * 100)
  if (!isFinite(level)) return -1
  return Math.max(0, Math.min(100, level))
}

function levelGlyph(level, charging) {
  // Total guard: undefined and NaN both fail every comparison, so a bare
  // `level < 0` would let them through and index the ramp with NaN.
  if (typeof level !== "number" || !isFinite(level) || level < 0) return ""
  var index = Math.max(0, Math.min(9, Math.floor(level / 10)))
  return charging ? CHARGING_GLYPHS[index] : LEVEL_GLYPHS[index]
}

// A whole number inside a range, for a dial that is stepped off whatever the
// device last said: a step at either end must stop there rather than ask for a
// figure the device has no room for. Anything that is not a number lands on
// `low`, because a dial with nothing to move is at its bottom, not anywhere
// else — callers that must tell "no number" from a real zero check first.
function clamp(value, low, high) {
  var number = Math.round(Number(value))
  if (!isFinite(number)) return low
  return Math.max(low, Math.min(high, number))
}

// The earbud that will die first is the number worth carrying in the bar; a
// bud sitting in the case reports nothing and must not drag it to zero.
function lowestBud(left, right) {
  if (left >= 0 && right >= 0) return Math.min(left, right)
  if (left >= 0) return left
  if (right >= 0) return right
  return -1
}

// Where the meter's two halves are, in whole pixels of a mark `width` by
// `height`. Headphones: the square split down the middle, as it always was.
// Earbuds: split in the glyph's gap, and only the rows its ink covers, so a
// level that fills one row fills one row of ink; `ink` is the glyph's ink box
// in the mark's coordinates ({x, y, width, height}).
function markRegions(width, height, ink, earbuds) {
  // A glyph whose ink measured empty gets the plain half split, not a region
  // of no rows that the meter's full rule would draw as full at any level.
  if (!earbuds || !ink || !(ink.width > 0 && ink.height > 0)) {
    var half = Math.round(width / 2)
    return { left: { x: 0, y: 0, width: half, height: height },
             right: { x: half, y: 0, width: width - half, height: height } }
  }
  var split = Math.round(ink.x + ink.width * EARBUDS_GAP)
  var top = Math.round(ink.y)
  // Floor, not round: the ink's last row is only the stems' anti-aliased tips
  // (the box is measured at 100 px and scaled, the baseline snaps), and a
  // one-row floor that lands there lights nothing anyone can see. The fill
  // window still runs on to the mark's bottom, so that row lights with the rest.
  var rows = Math.floor(ink.y + ink.height) - top
  return { left: { x: 0, y: top, width: split, height: rows },
           right: { x: split, y: top, width: width - split, height: rows } }
}

// What fills each half of the mark: a headset's one battery both halves, a
// pair each half its own earbud (-1, a bud saying nothing, stays dim), and
// BlueZ's single figure both halves until the earbuds have reported. The bar
// mark and the panel's header draw the same thing from the same rule.
function markLevels(singleLevel, perBud, left, right, bluez) {
  if (singleLevel >= 0) return { left: singleLevel, right: singleLevel }
  if (perBud) return { left: left, right: right }
  return { left: bluez, right: bluez }
}

// How the bar mark is layered. The meter: a dim copy of the mark is the outline,
// and a bright copy fills each half from the bottom with its earbud's level.
// Solid (the solidIcon setting): the one mark, whole, in its tint, so the
// colour alone says "fine", "low" or "away". Only a real true switches; the
// setting is coerced with asBool before it gets here.
function markLayers(solid) {
  return solid === true ? { dimOpacity: 1, fill: false } : { dimOpacity: 0.5, fill: true }
}

function barText(level, showPercentage) {
  if (level < 0 || !showPercentage) return HEADPHONES_GLYPH
  return HEADPHONES_GLYPH + " " + level + "%"
}

function percentLabel(level) {
  return level < 0 ? "—" : level + "%"
}

// A headset that reports one battery for the whole set, and the figure it
// reported. -1 for a set with per-earbud levels, and for a single set that has
// said nothing yet, so every caller can ask one question instead of two.
function singleLevel(state) {
  if (!state || state.single !== true) return -1
  var value = state.singleLevel
  return typeof value === "number" && value >= 0 ? value : -1
}

function statusLine(state) {
  if (!state.hasDevice) return "no headphones paired"
  if (!state.connected) return "not connected"
  // The levels sit in the rows right under this line, so the line does not
  // repeat them. What it adds is what the rows do not say on their own: whether
  // anything is charging, and whether the device has reported a battery at all.
  var known = singleLevel(state) >= 0 || state.left >= 0 || state.right >= 0 || state.level >= 0
  if (!known) return "connected · battery not reported"
  return state.charging ? "connected · charging" : "connected"
}

function tooltip(state) {
  if (!state.hasDevice) return "No headphones paired"
  if (!state.connected) return state.name + " · not connected"
  if (singleLevel(state) >= 0) return state.name + " · " + singleLevel(state) + "%"
  var parts = []
  if (state.left >= 0) parts.push("L " + state.left + "%")
  if (state.right >= 0) parts.push("R " + state.right + "%")
  if (state.caseLevel >= 0) parts.push("case " + state.caseLevel + "%")
  // With neither bud reporting, the whole-set level is what the bar shows, so it
  // has to lead here as well; a case-only tooltip otherwise names a number the
  // bar never mentions and contradicts statusLine.
  if (state.left < 0 && state.right < 0 && state.level >= 0)
    parts.unshift(state.level + "%")
  if (parts.length > 0) return state.name + " · " + parts.join(" · ")
  if (state.level >= 0) return state.name + " · " + state.level + "%"
  return state.name + " · battery unknown"
}

function lowBatteryBody(state) {
  if (singleLevel(state) >= 0) return singleLevel(state) + "% left"
  var parts = []
  if (state.left >= 0) parts.push("L " + state.left + "%")
  if (state.right >= 0) parts.push("R " + state.right + "%")
  if (parts.length > 0) return parts.join(" · ") + " left"
  if (state.level >= 0) return state.level + "% left"
  return "battery low"
}

// What a helper that died without explaining itself said on stderr, reduced to
// the one line worth putting in a panel: the last non-empty one, which for a
// Python traceback is the exception rather than the frames above it. Trimmed to
// something that fits, because a panel is not a log.
function shortError(text, fallback) {
  var lines = str(text).split("\n")
  for (var i = lines.length - 1; i >= 0; i--) {
    var line = lines[i].replace(/^\s+|\s+$/g, "")
    if (line === "") continue
    line = plainText(line)
    return line.length > 160 ? line.substring(0, 157) + "…" : line
  }
  return fallback
}

// One JSON line from gfps-reader into the shape the panel binds to. Absent keys
// keep their previous value: the reader resends its whole values dict on every
// change, and only the three-key error line it writes when the stream goes down
// ({address, stream, error}) lacks modelId and firmware, which must survive it.
// Anything that is not a JSON object — junk, a bare number, an array whose
// indices would merge in as keys "0", "1" — leaves the state untouched.
//
// `address` merges in like any other key rather than being filtered out. It is
// the same address on every line a follower is given — the service routes by it
// before this is reached — so carrying it costs one sticky key and makes a
// dumped `reading` say which device it came from.
function mergeReaderLine(previous, raw) {
  var next = {}
  for (var key in previous) next[key] = previous[key]
  var parsed = null
  try {
    parsed = JSON.parse(String(raw || "").trim() || "{}")
  } catch (e) {
    return next
  }
  if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) return next
  for (var incoming in parsed) next[incoming] = parsed[incoming]
  return next
}

// Which device a reader line is about, uppercase, or "" for one that is about
// the reader itself. One gfps-reader serves every followed device — BlueZ hands
// out one Message Stream registration for the whole system, so it has to — and
// `address` is how a line finds its follower. A line without one is a failure
// of the process rather than of a channel (a missing python module, a
// registration refused), which is every device's problem and no device's line.
// Junk parses to "" as well: an unroutable line and an unparseable one need the
// same treatment, and the merge below already ignores both.
function readerLineAddress(raw) {
  var parsed = null
  try {
    parsed = JSON.parse(String(raw || "").trim() || "{}")
  } catch (e) {
    return ""
  }
  if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) return ""
  if (typeof parsed.address !== "string") return ""
  return parsed.address.trim().toUpperCase()
}

// The addresses to start the one reader for: the followers whose device is
// connected. A follower for a device in its case is kept so the widget can name
// what it is waiting for, but it has no channel to open — and asking BlueZ for
// one would connect the earbuds behind their owner's back.
function readerAddresses(followers) {
  var list = followers || []
  var out = []
  for (var i = 0; i < list.length; i++) {
    var follower = list[i]
    if (!follower || !follower.connected) continue
    var address = str(follower.address).trim().toUpperCase()
    if (address !== "" && out.indexOf(address) === -1) out.push(address)
  }
  return out
}

// The bridge's record of which Fast Pair model ids answered for their listening
// mode. Unreadable or absent means "never asked", which costs one probe.
function parseSupport(raw) {
  try {
    var parsed = JSON.parse(String(raw || "").trim() || "{}")
    // An array passes `typeof === "object"`, and support[modelId] on one would
    // read as "never asked" by luck rather than by rule; refuse it outright.
    return (parsed && typeof parsed === "object" && !Array.isArray(parsed)) ? parsed : {}
  } catch (e) {
    return {}
  }
}

// 1 answered before, 0 gave up on after repeated silence, -1 not settled yet.
// An entry only reads 0 once the bridge has connected and heard nothing several
// times over, so a single bad connection never retires the feature.
function supportVerdict(support, modelId) {
  if (!modelId) return -1
  var entry = support ? support[modelId] : undefined
  if (!entry || typeof entry !== "object") return -1
  if (entry.supported === true) return 1
  if (entry.supported === false) return 0
  return -1
}

function readerLevel(state, key) {
  var value = state ? state[key] : undefined
  return typeof value === "number" && value >= 0 && value <= 100 ? value : -1
}

// ---- Which helper can control the listening mode of a given device.
//
// Four protocols, decided per device from its SDP record rather than from its
// name: Sony's MDR lives on an RFCOMM channel the headset itself serves, and
// advertising the UUID is the whole claim — a device that lists it speaks it.
// Sony serves two generations on two UUIDs, and both are the same bridge.
// Nothing's NT Link is the same shape: its own UUID in the record, its own
// RFCOMM channel (15 on the earbuds, 28 on the CMF Headphone Pro), carrying
// noise control, battery and low latency.
// Xiaomi Buds 5 Pro (and other QCC sets that advertise CSR GAIA) speak Compact
// GAIA on standard SPP; the GAIA UUID is the claim, SPP is the socket.
// JBL's is a BLE GATT service at an address that rotates and is announced only
// on the Fast Pair Message Stream, so knowing that address is what makes that
// path possible at all.
// Sony serves one of two: the current range answers on the v2 UUID, the older
// one on v1. Both are the same bridge on the same kind of channel, and which of
// them to register is the bridge's second argument.
var SONY_MDR_V2_UUID = "956c7b26-d49a-4ba8-b03f-b17d393cb6e2"
var SONY_MDR_V1_UUID = "96cc203e-5068-46ad-b32d-e316f5e069ba"
var SAMSUNG_SPP_UUID = "2e73a4ad-332d-41fc-90e2-16bef06523f2"
var NOTHING_NT_LINK_UUID = "aeac4a03-dff5-498f-843a-34487cf133eb"
var CSR_GAIA_UUID = "00001100-d102-11e1-9b23-00025b00a5a5"
var SOUNDCORE_UUID_PREFIX = "0cf12d31-fac3-4553-bd80-d6832e7"
var OPPO_HEYMELODY_UUID = "0000079a-d102-11e1-9b23-00025b00a5a5"
var BOSE_BMAP_UUID = "00000000-deca-fade-deca-deafdecacaff"
var BOSE_SPP_UUID = "9b26d8c0-a8ed-440b-95b0-c4714a518bcc"
var REDMI_FD2D_UUID = "0000fd2d-0000-1000-8000-00805f9b34fb"
var AIROHA_RACE_UUID = "00000000-0000-0000-0099-aabbccddeeff"

// The UUIDs `bluetoothctl info <address>` printed, lowercased. That listing
// is what owners capture (docs/captures/*-bluetoothctl.txt) and what the tests
// read the captured records with; the follower itself asks BlueZ directly,
// below. The SDP record is read the way a person would read it:
//
//   \tUUID: Vendor specific           (956c7b26-d49a-4ba8-b03f-b17d393cb6e2)
//
// Everything else in that output — Modalias, Battery Percentage, the name —
// carries no parenthesised UUID and falls out on its own.
function uuidsFromBluetoothctl(text) {
  var out = []
  var lines = str(text).split("\n")
  for (var i = 0; i < lines.length; i++) {
    var found = lines[i].match(/UUID:.*\(([0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12})\)/)
    if (found) out.push(found[1].toLowerCase())
  }
  return out
}

// ---- What the follower asks BlueZ, and when the answer is final.
//
// A device that has just connected for the first time has not been read yet:
// BlueZ signals Connected when the link comes up, and until its SDP search
// finishes, the device's UUIDs property holds only what the device broadcast
// while it was being discovered (its EIR), not its service record. A vendor
// channel is often missing from that list (a soundcore Liberty 5, paired on
// 2026-12-02, was missing its 0cf12d31-… UUID), and with nothing claimed the
// BLE-address row took it and sent JBL frames to Soundcore earbuds until the
// shell restarted. The UUIDs are final once ServicesResolved says the search
// for this connection has finished. A device whose services BlueZ has cached
// already lists them all on connect.
//
// One busctl call reads both, ServicesResolved first: busctl asks for the
// properties in the order given, so a "true" means the UUID list read after
// it is the finished one. In the other order the search could finish between
// the two reads and its partial list would be taken as final.
function uuidProbeCommand(dbusPath) {
  var path = str(dbusPath).trim()
  if (path === "") return []
  return ["/usr/bin/busctl", "--system", "--json=short", "get-property",
          "org.bluez", path, "org.bluez.Device1", "ServicesResolved", "UUIDs"]
}

// What that call printed: one JSON value per line, `{"type":"b","data":true}`
// then `{"type":"as","data":[…]}`. Returns { resolved, uuids } with the UUIDs
// lowercased, or null when the output is not those two lines (a device that is
// gone, BlueZ not running), which tells the caller nothing about the device.
function uuidProbeResult(text) {
  var resolved = null
  var uuids = null
  var lines = str(text).split("\n")
  for (var i = 0; i < lines.length; i++) {
    var line = lines[i].trim()
    if (line === "") continue
    var value
    try { value = JSON.parse(line) } catch (e) { return null }
    if (!value || typeof value !== "object") return null
    if (value.type === "b" && resolved === null) resolved = value.data === true
    else if (value.type === "as" && uuids === null && Array.isArray(value.data)) {
      uuids = []
      for (var j = 0; j < value.data.length; j++) uuids.push(str(value.data[j]).trim().toLowerCase())
    }
  }
  if (resolved === null || uuids === null) return null
  return { resolved: resolved, uuids: uuids }
}

// How often, and for how long, a follower asks again while BlueZ is still
// searching. Twenty tries a second apart: a first pairing finishes its search
// in a few seconds, and a device whose search never finishes is read as it
// stands after that, as it always was.
var UUID_PROBE_INTERVAL_MS = 1000
var UUID_PROBE_ATTEMPTS = 20

// Whether the list from this probe is final: BlueZ says the search for this
// connection is done, or the follower has asked as many times as it will.
function uuidProbeSettled(result, attempts) {
  if (result && result.resolved === true) return true
  return Number(attempts) >= UUID_PROBE_ATTEMPTS
}

// ---- The brands, one row each.
//
// A row says how a device is recognised — the UUIDs in its SDP record, or a
// prefix of one; for JBL a BLE address the Fast Pair stream announced — which
// bridge is run for it, what that bridge takes on its command line, and what
// the panel's Ambient row looks like on it (the dial's range and the name of
// the switch beside it; absent means the Sony shape, 0-20 and Focus on voice).
//
// Order matters. The first row whose claim the device's record carries wins,
// and the BLE-address row comes last because every Fast Pair device has an
// address whether or not it answers a mode query. Sony is first because its
// UUID is the strongest statement a headset makes; a new brand goes where its
// claim cannot take another brand's device — tests/model.test.js pins, for
// every brand, that its own UUIDs still pick it.
//
// Adding a brand is adding a row here and the bridge file the row names; the
// shell reads everything else off the row. tools/check reads the rows too:
// each names a bridge that exists, with a test file and a pin.
//
// The argument names a row lists are filled by bridgeArgs() from what the
// follower knows: "address" is the Classic address, "uuid" the Sony MDR
// generation from bridgeUuid(), "name" the name the headset reports (which
// picks its row in the bridge's MODELS), "bleAddress" and "modelId" the two
// things the Fast Pair stream announces. A bridge that gets one argument
// today keeps getting one unless its model selection needs the reported name.
// Nothing accepts that name optionally; a nameless caller retains channel 15.
// Redmi does too: the Buds 5's row passes no name and the bridge does what it
// always did; the Buds 3 Pro's row passes it.
var BACKENDS = [
  { name: "sony", bridge: "sony-bridge",
    uuids: [SONY_MDR_V2_UUID, SONY_MDR_V1_UUID],
    args: ["address", "uuid", "name"],
    ambient: { min: 0, max: 20, voice: "Focus on voice", command: "voice", key: "Voice" } },
  { name: "samsung", bridge: "samsung-bridge",
    uuids: [SAMSUNG_SPP_UUID], args: ["address"] },
  { name: "nothing", bridge: "nothing-bridge",
    uuids: [NOTHING_NT_LINK_UUID], args: ["address", "name"] },
  { name: "xiaomi", bridge: "xiaomi-bridge",
    uuids: [CSR_GAIA_UUID], args: ["address"] },
  { name: "soundcore", bridge: "soundcore-bridge",
    uuidPrefix: SOUNDCORE_UUID_PREFIX, args: ["address"],
    modeLevelsUuid: SOUNDCORE_UUID_PREFIX + "b3954",
    strength: { min: 1, max: 5 },
    ambient: { min: 1, max: 5, voice: "Wind noise reduction", command: "wind", key: "Wind" } },
  { name: "oppo", bridge: "oppo-bridge",
    uuids: [OPPO_HEYMELODY_UUID], args: ["address"] },
  { name: "bose", bridge: "bose-bridge",
    // BMAP lives on a raw RFCOMM channel, not on a claimed UUID; the two
    // claims are the QC45's actual vendor UUIDs. The first also serves an
    // iAP2-style DETECT channel that is not BMAP — the bridge probes its
    // channel candidates with BMAP itself.
    uuids: [BOSE_BMAP_UUID, BOSE_SPP_UUID], args: ["address"],
    // The custom slots the owner set up, named by the headset (QuietComfort
    // Headphones: "Work").
    customModes: true },
  { name: "tozo", bridge: "tozo-bridge",
    modelNames: ["TOZO NC9 Pro"],
    modelUuids: ["00001101-0000-1000-8000-00805f9b34fb", "0000b610-0000-1000-8000-00805f9b34fb"],
    args: ["address", "name"],
    // The NC9 Pro's three further modes, and the names its own app gives
    // the two it shares with everyone else.
    extraModes: ["wind", "leisure", "adaptive"],
    modeLabels: { off: "Normal", ambient: "Transparency" } },
  { name: "huawei", bridge: "huawei-bridge",
    // Battery only: the FreeBuds SE 2 and SE 3 have no noise control, and their bridge
    // lists no modes. Claimed by its reported name and the plain SPP service
    // its battery channel sits behind, like the TOZO row above.
    modelNames: ["HUAWEI FreeBuds SE 2", "HUAWEI FreeBuds SE 3"],
    modelUuids: ["00001101-0000-1000-8000-00805f9b34fb"],
    args: ["address", "name"] },
  { name: "redmi", bridge: "redmi-bridge",
    // Battery and noise control (Off / ANC / Transparency): the Redmi Buds 5
    // send Fast Pair a model id and no battery frame, so everything comes from
    // the Xiaomi RCSP service on 0xFD2D. Claimed by its reported name and that
    // service, like the two rows above. The Buds 5 Pro are not this: they speak
    // Compact GAIA and are the `xiaomi` row.
    modelNames: ["Redmi Buds 5"],
    modelUuids: [REDMI_FD2D_UUID],
    args: ["address"],
    // Their Fast Pair stream opens and stays empty: the bridge's figures are
    // the battery, and an empty stream must not stand in front of them.
    fastPairWithoutBattery: true,
    // What the Xiaomi Earbuds app calls the second mode.
    modeLabels: { ambient: "Transparency" } },
  { name: "redmi-buds-3-pro", bridge: "redmi-bridge",
    // The same 0xFD2D service and frames as the row above, behind an
    // authentication the Buds 5 are not asked for: the bridge's MODELS row for
    // the reported name does it. A row of its own so that the Buds 5 keep
    // being started with the address alone. The record has no Fast Pair
    // stream; the battery is the bridge's.
    modelNames: ["Redmi Buds 3 Pro"],
    modelUuids: [REDMI_FD2D_UUID],
    args: ["address", "name"],
    modeLabels: { ambient: "Transparency" } },
  { name: "earfun", bridge: "earfun-bridge",
    // Noise control (Off / ANC / Transparency) on plain SPP; the battery is
    // on the Fast Pair stream. The record's own vendor UUIDs (0000eb04-… to
    // 0000eb07-…) are not the channel, so the claim is the reported name and
    // SPP, like the rows above. Before the JBL row: these earbuds announce a
    // BLE address on Fast Pair, which alone would hand them to the JBL bridge.
    modelNames: ["EarFun Air Pro 4"],
    modelUuids: ["00001101-0000-1000-8000-00805f9b34fb"],
    args: ["address", "name"] },
  { name: "airoha", bridge: "airoha-bridge",
    // Off / ANC / Ambient / TalkThru over Airoha RACE on the vendor RFCOMM
    // channel in the record. These earbuds have no excelpoint.com service, so
    // the JBL row below cannot serve them, but they announce a BLE address on
    // Fast Pair and would be handed to it: the row is above it. Claimed by the
    // reported name and that UUID like the rows above — the same UUID on
    // another brand's earbuds is not a claim. The battery stays Fast Pair's.
    modelNames: ["JBL Tour Pro 3"],
    modelUuids: [AIROHA_RACE_UUID],
    args: ["address", "name"],
    // The Ambient dial, 1-7, and no switch beside it: an empty label is a row
    // the panel does not draw.
    ambient: { min: 1, max: 7, voice: "", command: "", key: "" },
    // A numeric ANC strength slider, 1-7, drawn while in ANC.
    strength: { min: 1, max: 7 } },
  { name: "jblrtk", bridge: "jblrtk-bridge",
    // Realtek-based JBL headphones speaking Harman Protocol 3 over BlueZ D-Bus
    // GATT on the Fast Pair BLE address. The Tune 520BT has no ANC/Ambient;
    // its bridge reports exact 1% battery plus EQ, VoiceAware, voice prompts,
    // auto power-off, Smart Audio & Video, L/R balance and SafeSound. Claimed
    // above the JBL row by reported name and SPP UUID so the catch-all never
    // sends TUNE230NC frames to it.
    modelNames: ["JBL Tune 520BT"],
    modelUuids: ["00001101-0000-1000-8000-00805f9b34fb"],
    args: ["bleAddress", "name"],
    waitForBle: true,
    fastPairWithoutBattery: true },
  { name: "jbl", bridge: "jbl-bridge",
    ble: true, args: ["bleAddress", "modelId"] }
]

// A row without `ambient` has no dial and no switch: `command` is the word its
// bridge reads for the switch, "" where there is none to write.
var AMBIENT_DEFAULT = { min: 0, max: 20, voice: "Focus on voice", command: "", key: "Voice" }

function backendRow(name) {
  for (var i = 0; i < BACKENDS.length; i++)
    if (BACKENDS[i].name === str(name)) return BACKENDS[i]
  return null
}

function rowClaims(row, id) {
  if (row.uuids && row.uuids.indexOf(id) !== -1) return true
  return !!row.uuidPrefix && id.indexOf(row.uuidPrefix) === 0
}

// The backend to run for this device — a row's name — or "" for a device no
// path can reach. SDP UUIDs win because they come from the device's own
// record; a known BLE address only says the Message Stream is up.
//
// `uuidsSettled` false means the list may still grow (see uuidProbeSettled):
// a UUID already in it is the device's own claim and is acted on, but the
// absence of one is not yet evidence, so the BLE-address row, which takes
// whatever nothing else claimed, waits. Left out, the list counts as final.
function controlBackend(uuids, bleAddress, reportedName, uuidsSettled) {
  var list = uuids || []
  var ids = []
  for (var i = 0; i < list.length; i++) ids.push(str(list[i]).trim().toLowerCase())
  for (var r = 0; r < BACKENDS.length; r++) {
    var row = BACKENDS[r]
    if (row.modelNames && row.modelNames.indexOf(str(reportedName)) !== -1) {
      for (var m = 0; m < row.modelUuids.length; m++)
        if (ids.indexOf(row.modelUuids[m]) !== -1) return row.name
    }
    if (row.ble) {
      if (uuidsSettled !== false && str(bleAddress).trim() !== "") return row.name
      continue
    }
    for (var j = 0; j < ids.length; j++)
      if (rowClaims(row, ids[j])) return row.name
  }
  return ""
}

// The backends whose bridge takes the Classic address and serves the device's
// own channel — everything but JBL, whose bridge dials a BLE address.
var CLASSIC_BACKENDS = []
for (var backendIndex = 0; backendIndex < BACKENDS.length; backendIndex++)
  if (!BACKENDS[backendIndex].ble) CLASSIC_BACKENDS.push(BACKENDS[backendIndex].name)

// True for a backend whose row says its devices open the Fast Pair stream and
// never send a battery on it. Such a stream does not count as one until it
// carries a level; every other row keeps the stream whatever it carries.
function fastPairWithoutBattery(backend) {
  var row = backendRow(backend)
  return !!(row && row.fastPairWithoutBattery)
}

// True for a non-jbl-bridge backend that still dials the BLE address announced
// by Fast Pair (e.g. jbl-rtk).
function needsBleAddress(backend) {
  var row = backendRow(backend)
  return !!(row && row.waitForBle)
}

function isClassicBackend(backend) {
  return CLASSIC_BACKENDS.indexOf(str(backend)) !== -1
}

// The bridge file for a backend, relative to the plugin directory, or "".
function bridgeFor(backend) {
  var row = backendRow(backend)
  return row ? row.bridge : ""
}

// The bridge's command-line arguments, in the row's order, from what the
// follower knows. An unavailable name goes out as "": Sony keeps its old
// frames, Nothing its old channel-15-only connection path.
function bridgeArgs(backend, values) {
  var row = backendRow(backend)
  if (!row) return []
  var known = values || {}
  var out = []
  for (var i = 0; i < row.args.length; i++) out.push(str(known[row.args[i]]))
  return out
}

// The hero's rotating lines for this device: all of them where the panel
// shows a mode row, and without the ones about the modes where it does not.
function heroPhrases(all, aboutModes, hasModes) {
  if (hasModes) return all
  var out = []
  for (var i = 0; i < all.length; i++)
    if (aboutModes.indexOf(all[i]) === -1) out.push(all[i])
  return out.length > 0 ? out : all
}

// A device whose level and strength are reported only for its current mode.
function modeScopedLevels(backend, uuids) {
  var row = backendRow(backend)
  return !!(row && row.modeLevelsUuid && (uuids || []).some(function(id) {
    return str(id).trim().toLowerCase() === row.modeLevelsUuid
  }))
}

// The Ambient dial's range and the switch's name on this backend.
function ambientRange(backend) {
  var row = backendRow(backend)
  return row && row.ambient ? row.ambient : AMBIENT_DEFAULT
}

// The ANC strength slider's range on this backend, or null for a row with none.
function strengthRange(backend, uuids) {
  var row = backendRow(backend)
  if (row && row.modeLevelsUuid && !modeScopedLevels(backend, uuids)) return null
  return row && row.strength ? row.strength : null
}

function hasStrengthSlider(backend, uuids) {
  return strengthRange(backend, uuids) !== null
}

// Whether this backend's row has an Ambient dial to write (Sony, Soundcore).
function hasAmbientDial(backend) {
  var row = backendRow(backend)
  return !!(row && row.ambient)
}

// The backend whose bridge dials a BLE address rather than a Classic one.
function isBleBackend(backend) {
  var row = backendRow(backend)
  return !!(row && row.ble)
}

// The service UUID to hand a bridge whose row takes "uuid": the first of the
// row's own UUIDs this device serves, in the row's order, or "" for a row that
// takes none or a device that serves none of them.
function bridgeUuid(backend, uuids) {
  var row = backendRow(backend)
  if (!row || row.args.indexOf("uuid") === -1 || !row.uuids) return ""
  var list = []
  var given = uuids || []
  for (var i = 0; i < given.length; i++) list.push(str(given[i]).trim().toLowerCase())
  for (var j = 0; j < row.uuids.length; j++)
    if (list.indexOf(row.uuids[j]) !== -1) return row.uuids[j]
  return ""
}

// Which Sony MDR UUID to hand the bridge, or "" for a device serving neither.
// v2 wins where a device advertises both: v2 is what every Sony that works
// today was connected on, and a device that serves both is reachable either
// way, so the tested one is the one to keep sending. The order is the Sony
// row's: v2 first.
function sonyUuidFor(uuids) {
  return bridgeUuid("sony", uuids)
}

// The order the panel draws them in, and the names every bridge may use.
var MODE_ORDER = ["off", "anc", "ambient", "talkthru"]

// Every mode button the panel can draw, in the order it draws them, with the
// key that reaches it. The first four are MODE_ORDER; the rest exist only on a
// backend whose row lists them in `extraModes`, and a row's `modeLabels`
// renames a button to what the device's own app calls it.
var MODE_OPTIONS = [
  { value: "off", key: "o", label: "Off", tooltip: "No noise control" },
  { value: "anc", key: "n", label: "ANC", tooltip: "Noise Cancelling" },
  { value: "ambient", key: "a", label: "Ambient", tooltip: "Ambient Aware" },
  { value: "talkthru", key: "t", label: "TalkThru", tooltip: "TalkThru" },
  { value: "wind", key: "w", label: "Wind Noise", tooltip: "Reduce Wind Noise" },
  { value: "leisure", key: "e", label: "Leisure", tooltip: "Leisure Mode" },
  { value: "adaptive", key: "d", label: "Adaptive", tooltip: "Adaptive Mode" }
]

// ---- Modes the owner set up on the device itself.
//
// A Bose headset keeps custom slots after Quiet and Aware (slots 2 and 3 on
// the QC45 and the QuietComfort Headphones) that its owner sets up in the Bose
// app. A bridge on a row with `customModes` offers
// each as "custom<slot>" and reports its name in `modeLabels`; how many there
// are is the device's to say, so they are not in MODE_OPTIONS. They are drawn
// after the fixed modes, in the order the bridge lists them.
var CUSTOM_MODE = /^custom[0-9]+$/

function isCustomMode(name) {
  return CUSTOM_MODE.test(String(name))
}

// Letters a custom mode's key may never take: the panel's own (b v r f g) and
// the ones PanelKeyCatcher keeps for moving, closing and deleting (h j k l x).
var RESERVED_KEYS = "bvrfghjklx"

// The key for a custom mode: the first letter of its name that is neither
// reserved nor taken by a button already drawn, else any free letter, else
// none (the button still works with the mouse). Keys are only live for the
// buttons on screen, so "taken" is just this panel's other buttons.
function customKey(label, taken) {
  var free = function(c) {
    return c >= "a" && c <= "z" && RESERVED_KEYS.indexOf(c) === -1 && taken.indexOf(c) === -1
  }
  var name = String(label).toLowerCase()
  for (var i = 0; i < name.length; i++)
    if (free(name[i])) return name[i]
  for (var code = 97; code <= 122; code++)
    if (free(String.fromCharCode(code))) return String.fromCharCode(code)
  return ""
}

// The names this backend may report: MODE_ORDER, plus its row's extras.
function modeNames(backend) {
  var row = backendRow(backend)
  var extra = row && row.extraModes ? row.extraModes : []
  var out = []
  for (var i = 0; i < MODE_OPTIONS.length; i++) {
    var value = MODE_OPTIONS[i].value
    if (MODE_ORDER.indexOf(value) !== -1 || extra.indexOf(value) !== -1) out.push(value)
  }
  return out
}

// Every name any backend may report — what setMode accepts before the
// follower checks it against the device's own list.
function allModeNames() {
  var out = MODE_ORDER.slice()
  for (var r = 0; r < BACKENDS.length; r++) {
    var extra = BACKENDS[r].extraModes || []
    for (var i = 0; i < extra.length; i++)
      if (out.indexOf(extra[i]) === -1) out.push(extra[i])
  }
  return out
}

// Which modes to offer for the state the bridge last reported. A line with no
// `available` key is the JBL bridge, which names none and means all four — its
// protocol has one fixed set of slots. The Sony bridge lists what the headset
// has, and an over-ear WH has no TalkThru. Names it does not recognise are
// dropped rather than drawn: a button the device will not take does nothing.
// A missing `available` is always the four, whatever the row's extras.
function modesAvailable(state, backend) {
  var list = state ? state.available : undefined
  if (!list || !Array.isArray(list)) return MODE_ORDER.slice()
  var out = []
  var order = modeNames(backend)
  for (var i = 0; i < order.length; i++)
    if (list.indexOf(order[i]) !== -1) out.push(order[i])
  // The device's own custom modes, on a row that has them, as the bridge
  // listed them, each once.
  var row = backendRow(backend)
  if (row && row.customModes) {
    for (var j = 0; j < list.length; j++)
      if (isCustomMode(list[j]) && out.indexOf(list[j]) === -1) out.push(list[j])
  }
  return out
}

// Whether a mode name could be meant at all — what setMode accepts before the
// follower checks it against the device's own list.
function isModeName(name) {
  return allModeNames().indexOf(String(name)) !== -1 || isCustomMode(name)
}

// ---- How strong the noise cancelling is, on devices that grade it.
//
// Nothing's ANC comes in four strengths — Low, Mid, High and Adaptive — and
// the device stores the strength with the mode: asking for "high" turns ANC on
// at high. The panel draws them as a second row under Off / ANC / Ambient, the
// same way it draws the Sony ambient dial: a detail of one mode, not a mode.
// The order is the panel's, weakest first; a bridge that grades nothing sends
// no `ancLevels`, and that is an empty row rather than a default set, because
// unlike the modes there is no protocol with a fixed set of strengths.
var ANC_LEVEL_ORDER = ["low", "mid", "high", "adaptive"]

function ancLevelsAvailable(state) {
  var list = state ? state.ancLevels : undefined
  if (!list || !Array.isArray(list)) return []
  var out = []
  for (var i = 0; i < ANC_LEVEL_ORDER.length; i++)
    if (list.indexOf(ANC_LEVEL_ORDER[i]) !== -1) out.push(ANC_LEVEL_ORDER[i])
  return out
}

// The strength the bridge last reported, or "" for none it recognises: a
// button lit for a strength this panel cannot name would be a lie.
function ancLevel(state) {
  var value = str(state ? state.ancLevel : "")
  return ANC_LEVEL_ORDER.indexOf(value) !== -1 ? value : ""
}

// ---- Battery from a mode bridge, for a device whose control channel reports
//      it — the Nothing bridge does — as a fallback for a set with no Fast
//      Pair stream, or one with Fast Pair switched off:
//
//        {"battery": {"left": 85, "right": 15, "case": 85, "headset": -1,
//                     "charging": ["left"], "caseStale": false}}
//
//      A component that is not in the object, or that reads as anything but a
//      whole number in range, is -1: not reported.
function bridgeLevel(state, key) {
  var battery = state ? state.battery : undefined
  if (!battery || typeof battery !== "object" || Array.isArray(battery)) return -1
  var value = battery[key]
  if (typeof value !== "number" || !isFinite(value)) return -1
  if (value < 0 || value > 100) return -1
  return Math.round(value)
}

function bridgeCharging(state, key) {
  var battery = state ? state.battery : undefined
  if (!battery || typeof battery !== "object") return false
  var list = battery.charging
  return Array.isArray(list) && list.indexOf(key) !== -1
}

function bridgeCaseStale(state) {
  var battery = state ? state.battery : undefined
  return !!battery && typeof battery === "object" && battery.caseStale === true
}

// The case row while the Fast Pair stream is up: {level, stale}. The stream's
// own figure wins. A closed case makes the stream say "no reading", and then a
// bridge that is up and says itself how fresh its case figure is (a boolean
// caseStale: Nothing / CMF, TOZO, Huawei) fills in, dimmed when it says so. A
// bridge that never says (Samsung, OPPO, Redmi) does not: its figure could be
// one nobody is updating, which must not read as current.
function streamCase(reading, bridgeUp, state) {
  var level = readerLevel(reading, "case")
  if (level >= 0) return { level: level, stale: false }
  var battery = state ? state.battery : undefined
  if (bridgeUp && battery && typeof battery === "object" && !Array.isArray(battery)
      && typeof battery.caseStale === "boolean") {
    var kept = bridgeLevel(state, "case")
    if (kept >= 0) return { level: kept, stale: battery.caseStale }
  }
  return { level: -1, stale: false }
}

// The buttons for the modes this device offers, in drawing order, each under
// the name its row gives it. Custom modes come last, under the name the
// device reported for each (`modeLabels` on the bridge's line), with a key
// picked from that name so two of them never share one.
function modeOptions(available, backend, reported) {
  var row = backendRow(backend)
  var labels = row && row.modeLabels ? row.modeLabels : {}
  var named = reported && typeof reported === "object" ? reported : {}
  var out = []
  var taken = []
  for (var i = 0; i < MODE_OPTIONS.length; i++) {
    var option = MODE_OPTIONS[i]
    if (available.indexOf(option.value) === -1) continue
    out.push({ value: option.value, key: option.key,
               label: labels[option.value] || option.label, tooltip: option.tooltip })
    taken.push(option.key)
  }
  var custom = 0
  for (var j = 0; j < available.length; j++) {
    var value = available[j]
    if (!isCustomMode(value)) continue
    custom++
    // The name is the device's own: plainText, as for device names, because
    // Omarchy's ButtonGroup draws it in Qt's automatic text format.
    var reportedLabel = typeof named[value] === "string" ? plainText(named[value]).trim() : ""
    var label = reportedLabel !== "" ? reportedLabel : "Custom " + custom
    var key = customKey(label, taken)
    if (key !== "") taken.push(key)
    out.push({ value: value, key: key, label: label, tooltip: label + " (custom mode)" })
  }
  return out
}

// The mode buttons as rows: one row up to four, else rows of three, so a
// headset with many custom modes wraps instead of squeezing one long row.
function modeRows(options) {
  if (options.length <= 4) return [options]
  var rows = []
  for (var i = 0; i < options.length; i += 3) rows.push(options.slice(i, i + 3))
  return rows
}
