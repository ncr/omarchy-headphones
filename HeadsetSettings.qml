import QtQuick
import qs.Commons
import qs.Commons as Commons
import qs.Ui

// What a headset lets you set beyond its listening mode: the equalizer in
// view, the rest folded under "More settings". Every row follows what the
// headset last answered; a control asks, and moves once the answer is in.
//
// `settings` is the object of the same name in the bridge's line (BRIDGE.md).
// A key the bridge does not send is a row that is not drawn, so a device with
// no settings draws nothing at all.
Column {
  id: root

  property var settings: ({})
  property color foreground: Commons.Color.foreground
  property color dim: Qt.darker(foreground, 1.55)
  property string fontFamily: Style.font.family
  property bool expanded: false

  // One line for the bridge's stdin.
  signal command(string line)

  readonly property var data_: settings && typeof settings === "object" ? settings : ({})
  readonly property string eq: typeof data_.eq === "string" ? data_.eq : ""
  readonly property bool hasMore: hasVoiceAware || hasAutoOff || hasBalance
    || hasVideo || hasPrompts || hasSafeSound
  readonly property bool hasVoiceAware: isObject(data_.voiceAware)
  readonly property bool hasAutoOff: isObject(data_.autoOff)
  readonly property bool hasBalance: isObject(data_.balance) && typeof data_.balance.level === "number"
  readonly property bool hasVideo: typeof data_.smartAudio === "string"
  readonly property bool hasPrompts: typeof data_.voicePrompts === "boolean"
  readonly property bool hasSafeSound: typeof data_.safeSound === "boolean"

  readonly property int rowHeight: Style.space(28)

  // Off is the switch, so the grid holds only the sounds: six, two even rows.
  readonly property var presets: [
    { value: "studio", label: "Studio" },
    { value: "bass", label: "Bass" },
    { value: "extreme_bass", label: "Extreme bass" },
    { value: "club", label: "Club" },
    { value: "vocal", label: "Vocal" },
    { value: "jazz", label: "Jazz" }
  ]
  // What the switch brings back: the sound that was on before it went off.
  property string lastPreset: "studio"
  onEqChanged: if (presetIndex(eq) >= 0) lastPreset = eq

  function isObject(value) { return !!value && typeof value === "object" }

  function presetIndex(value) {
    for (var i = 0; i < presets.length; i++)
      if (presets[i].value === value) return i
    return -1
  }

  function toggleEq() {
    if (eq !== "") root.command("eq " + (eq === "off" ? lastPreset : "off"))
  }

  function nextPreset() {
    if (eq !== "") root.command("eq " + presets[(presetIndex(eq) + 1) % presets.length].value)
  }

  visible: eq !== "" || hasMore
  spacing: Style.space(12)

  // ---- The equalizer.
  Column {
    width: parent.width
    visible: root.eq !== ""
    spacing: Style.space(10)

    Item {
      width: parent.width
      implicitHeight: eqSwitch.trackHeight

      PanelSectionHeader {
        text: "EQUALIZER"
        topPadding: 0
        foreground: root.foreground
        fontFamily: root.fontFamily
        anchors.verticalCenter: parent.verticalCenter
      }

      ToggleSwitch {
        id: eqSwitch
        checked: root.eq !== "off"
        trackHeight: Style.space(18)
        foreground: root.foreground
        accent: Commons.Color.accent
        anchors.right: parent.right
        anchors.rightMargin: -cursorPad
        anchors.verticalCenter: parent.verticalCenter
        onToggled: root.toggleEq()
      }
    }

    EqLadder {
      visible: Array.isArray(root.data_.eqCurve) && root.data_.eqCurve.length === 10
      gains: visible ? root.data_.eqCurve : []
    }

    Grid {
      id: presetGrid
      width: parent.width
      columns: 3
      spacing: Style.spacing.md

      Repeater {
        model: root.presets
        Button {
          required property var modelData
          required property int index
          // Whole pixels, with the last column still ending on the panel's edge.
          readonly property int column: index % presetGrid.columns
          readonly property real step: (presetGrid.width + presetGrid.spacing) / presetGrid.columns
          width: Math.round(step * (column + 1)) - Math.round(step * column) - presetGrid.spacing
          horizontalPadding: Style.space(4)
          text: modelData.label
          selected: modelData.value === root.eq
          bordered: true
          foreground: root.foreground
          background: Commons.Color.background
          accent: Commons.Color.accent
          fontFamily: root.fontFamily
          fontSize: Style.font.bodySmall
          onClicked: root.command("eq " + modelData.value)
        }
      }
    }
  }

  // ---- The rest: set once and forgotten, so one line until it is asked for.
  Column {
    width: parent.width
    visible: root.hasMore

    PanelSeparator {
      visible: root.eq !== ""
      foreground: root.foreground
    }

    // The room the panel leaves above a separator, given below this one too.
    Item {
      width: 1
      height: root.spacing
      visible: root.eq !== ""
    }

    Item {
      width: parent.width
      implicitHeight: root.rowHeight

      Label { text: "More settings" }

      Text {
        text: "󰅀"
        color: root.dim
        font.family: root.fontFamily
        font.pixelSize: Style.font.body
        anchors.right: parent.right
        anchors.verticalCenter: parent.verticalCenter
        rotation: root.expanded ? 180 : 0
        Behavior on rotation {
          NumberAnimation { duration: Style.duration(180); easing.type: Easing.OutCubic }
        }
      }

      MouseArea {
        anchors.fill: parent
        cursorShape: Qt.PointingHandCursor
        onClicked: root.expanded = !root.expanded
      }
    }

    Item {
      width: parent.width
      clip: true
      implicitHeight: root.expanded ? rows.implicitHeight : 0
      height: implicitHeight
      visible: height > 0
      Behavior on implicitHeight {
        NumberAnimation { duration: Style.duration(180); easing.type: Easing.OutCubic }
      }

      Column {
        id: rows
        width: parent.width

        StepRow {
          visible: root.hasVoiceAware
          label: "VoiceAware"
          options: [
            { value: "off", label: "Off" },
            { value: "1", label: "Low" },
            { value: "2", label: "Mid" },
            { value: "3", label: "High" }
          ]
          value: root.hasVoiceAware && root.data_.voiceAware.on
            ? String(root.data_.voiceAware.level) : "off"
          onPicked: function(value) { root.command("voiceaware " + value) }
        }

        StepRow {
          visible: root.hasAutoOff
          label: "Power off after"
          options: [
            { value: "30", label: "30 min" },
            { value: "60", label: "1 h" },
            { value: "120", label: "2 h" },
            { value: "off", label: "Never" }
          ]
          value: root.hasAutoOff && root.data_.autoOff.on
            ? String(root.data_.autoOff.minutes) : "off"
          // A time set in the vendor's app that is not one of ours.
          otherLabel: root.hasAutoOff ? String(root.data_.autoOff.minutes) + " min" : ""
          onPicked: function(value) { root.command("autooff " + value) }
        }

        BalanceRow {
          visible: root.hasBalance
          reported: root.hasBalance && root.data_.balance.on ? root.data_.balance.level - 100 : 0
          onPicked: function(offset) {
            root.command(offset === 0 ? "balance off" : "balance " + (100 + offset))
          }
        }

        SwitchRow {
          visible: root.hasVideo
          label: "Video mode"
          checked: root.data_.smartAudio === "video"
          onToggled: root.command("smartaudio " + (checked ? "normal" : "video"))
        }

        SwitchRow {
          visible: root.hasPrompts
          label: "Voice prompts"
          checked: root.data_.voicePrompts === true
          onToggled: root.command("voiceprompts " + (checked ? "off" : "on"))
        }

        SwitchRow {
          visible: root.hasSafeSound
          label: "SafeSound"
          checked: root.data_.safeSound === true
          onToggled: root.command("safesound " + (checked ? "off" : "on"))
        }
      }
    }
  }

  component Label: Text {
    textFormat: Text.PlainText
    color: root.foreground
    font.family: root.fontFamily
    font.pixelSize: Style.font.body
    anchors.verticalCenter: parent ? parent.verticalCenter : undefined
  }

  component SwitchRow: Item {
    id: switchRow
    property string label: ""
    property bool checked: false
    signal toggled()

    width: parent ? parent.width : 0
    implicitHeight: root.rowHeight

    Label { text: switchRow.label }

    ToggleSwitch {
      checked: switchRow.checked
      trackHeight: Style.space(18)
      foreground: root.foreground
      accent: Commons.Color.accent
      anchors.right: parent.right
      // The ring around the track is room for a cursor, not part of the edge.
      anchors.rightMargin: -cursorPad
      anchors.verticalCenter: parent.verticalCenter
      onToggled: switchRow.toggled()
    }
  }

  // One line: the name, and the value between two arrows. The value keeps one
  // width, so the arrows stay under the hand from one press to the next.
  component StepRow: Item {
    id: stepRow
    property string label: ""
    property var options: []
    property string value: ""
    property string otherLabel: ""
    signal picked(string value)

    readonly property int current: {
      for (var i = 0; i < options.length; i++)
        if (options[i].value === value) return i
      return -1
    }

    function step(delta) {
      var next = current < 0 ? 0 : current + delta
      if (next >= 0 && next < options.length) picked(options[next].value)
    }

    width: parent ? parent.width : 0
    implicitHeight: root.rowHeight

    Label { text: stepRow.label }

    Row {
      anchors.right: parent.right
      anchors.rightMargin: -Style.space(6)
      anchors.verticalCenter: parent.verticalCenter

      Arrow {
        text: "󰅁"
        enabled: stepRow.current !== 0
        onClicked: stepRow.step(-1)
      }

      Label {
        width: Style.space(76)
        horizontalAlignment: Text.AlignHCenter
        text: stepRow.current < 0 ? stepRow.otherLabel : stepRow.options[stepRow.current].label
      }

      Arrow {
        text: "󰅂"
        enabled: stepRow.current !== stepRow.options.length - 1
        onClicked: stepRow.step(1)
      }
    }
  }

  component Arrow: Item {
    id: arrow
    property alias text: glyph.text
    signal clicked()

    width: Style.space(24)
    height: root.rowHeight
    opacity: enabled ? 1 : 0.35

    Text {
      id: glyph
      anchors.centerIn: parent
      color: arrowMouse.containsMouse ? root.foreground : root.dim
      font.family: root.fontFamily
      font.pixelSize: Style.font.body
    }

    MouseArea {
      id: arrowMouse
      anchors.fill: parent
      hoverEnabled: true
      cursorShape: Qt.PointingHandCursor
      onClicked: arrow.clicked()
    }
  }

  // Balance has no "more" end, so the line fills from the middle.
  component BalanceRow: Item {
    id: balance
    property int reported: 0
    readonly property int reach: 16
    signal picked(int offset)

    // Where the hand put it, until the headset answers or three seconds pass.
    property int asked: 0
    property bool waiting: false
    readonly property int offset: waiting ? asked : reported
    onReportedChanged: if (!mouse.pressed && !send.running) waiting = false

    function ask(value) {
      asked = Math.max(-reach, Math.min(reach, Math.round(value)))
      waiting = true
      send.restart()
      giveUp.restart()
    }

    width: parent ? parent.width : 0
    implicitHeight: root.rowHeight

    Timer { id: send; interval: 150; onTriggered: balance.picked(balance.asked) }
    Timer {
      id: giveUp
      interval: 3000
      onTriggered: if (mouse.pressed) restart(); else balance.waiting = false
    }

    Label { text: "Balance" }

    Row {
      anchors.right: parent.right
      anchors.verticalCenter: parent.verticalCenter
      spacing: Style.space(8)

      Label {
        text: "L"
        color: balance.offset < 0 ? root.foreground : root.dim
        font.pixelSize: Style.font.bodySmall
      }

      Item {
        id: slider
        width: Style.space(150)
        height: root.rowHeight
        anchors.verticalCenter: parent.verticalCenter

        readonly property real middle: width / 2
        readonly property real travel: middle - knob.width / 2
        readonly property real knobAt: middle + balance.offset / balance.reach * travel

        Rectangle {
          width: parent.width
          height: Style.space(4)
          radius: height / 2
          anchors.verticalCenter: parent.verticalCenter
          color: Style.selectedFillFor(root.foreground, Commons.Color.accent)
        }
        Rectangle {
          x: Math.min(slider.middle, slider.knobAt)
          width: Math.abs(slider.knobAt - slider.middle)
          height: Style.space(4)
          anchors.verticalCenter: parent.verticalCenter
          color: root.foreground
        }
        Rectangle {
          x: Math.round(slider.middle - width / 2)
          width: Math.max(1, Style.space(1))
          height: Style.space(10)
          anchors.verticalCenter: parent.verticalCenter
          color: root.dim
        }
        Rectangle {
          id: knob
          x: slider.knobAt - width / 2
          width: Style.space(14)
          height: width
          radius: width / 2
          anchors.verticalCenter: parent.verticalCenter
          color: root.foreground
          border.width: Style.space(2)
          border.color: Commons.Color.popups.background
        }

        MouseArea {
          id: mouse
          anchors.fill: parent
          cursorShape: Qt.PointingHandCursor
          function at(x) {
            var value = (x - slider.middle) / slider.travel * balance.reach
            // The centre is the one place worth hitting exactly.
            return Math.abs(value) < 1.5 ? 0 : value
          }
          onPressed: function(event) { balance.ask(at(event.x)) }
          onPositionChanged: function(event) { if (pressed) balance.ask(at(event.x)) }
          onWheel: function(event) {
            if (event.angleDelta.y !== 0)
              balance.ask(balance.offset + (event.angleDelta.y > 0 ? 1 : -1))
          }
        }
      }

      Label {
        text: "R"
        color: balance.offset > 0 ? root.foreground : root.dim
        font.pixelSize: Style.font.bodySmall
      }
    }
  }

  // The curve the headset reports, as the ladder on a hi-fi equalizer: ten
  // bands from 32 Hz to 16 kHz, a cell per decibel, six up and three down. A
  // half decibel is a half-lit cell; anything past the ends fills to the end.
  component EqLadder: Item {
    id: ladder
    property var gains: []
    readonly property int above: 6
    readonly property int below: 3
    readonly property int cell: Style.space(4)
    readonly property int gap: Style.space(2)
    readonly property int columnGap: Style.spacing.md
    readonly property real slot: (width + columnGap) / 10

    width: parent ? parent.width : 0
    implicitHeight: (above + below) * (cell + gap) + gap

    Repeater {
      model: 10
      Item {
        id: band
        required property int index
        property real gain: Number(ladder.gains[index]) || 0
        Behavior on gain {
          NumberAnimation { duration: Style.duration(260); easing.type: Easing.OutCubic }
        }

        x: Math.round(ladder.slot * index)
        width: Math.round(ladder.slot * (index + 1)) - x - ladder.columnGap
        height: ladder.implicitHeight

        Repeater {
          model: ladder.above + ladder.below
          Rectangle {
            required property int index
            readonly property bool up: index < ladder.above
            // How far this cell is from the middle: 1 is the one next to it.
            readonly property int rank: up ? ladder.above - index : index - ladder.above + 1
            readonly property real lit: Math.max(0, Math.min(1, (up ? band.gain : -band.gain) - rank + 1))

            y: index * (ladder.cell + ladder.gap) + (up ? 0 : ladder.gap)
            width: band.width
            height: ladder.cell
            color: Style.normalFillFor(root.foreground, Commons.Color.accent)

            Rectangle {
              anchors.fill: parent
              color: Style.selectedFillFor(root.foreground, Commons.Color.accent)
              opacity: 0.55
            }
            Rectangle {
              anchors.fill: parent
              color: Commons.Color.accent
              opacity: parent.lit
            }
          }
        }
      }
    }
  }
}
