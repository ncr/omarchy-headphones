pragma Singleton
import QtQuick

// Where the plugin's one service says it exists, for a panel whose bar cannot
// look it up. Omarchy's own bar answers shell.serviceFor(); a replacement bar
// (Station, issue #37) hands its widgets a narrower shell whose serviceFor()
// is always null, and the panel then had nothing to draw.
QtObject {
  property var service: null

  function register(candidate) { service = candidate }
  // Only the registered one may leave: on a reload the new service can arrive
  // before the old one is destroyed.
  function unregister(candidate) { if (service === candidate) service = null }
}
