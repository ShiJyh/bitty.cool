// Bitty's tab in Hermes's dashboard: Bitty's console, framed from the
// dashboard's own origin through this plugin's proxy (../plugin_api.py), so
// the dashboard's sign-in is the console's. Plain JavaScript, no build: it
// uses only React from the dashboard's plugin SDK and register().
(function () {
  "use strict";
  var SDK = window.__HERMES_PLUGIN_SDK__;
  var plugins = window.__HERMES_PLUGINS__;
  if (!SDK || !plugins) return;
  var React = SDK.React;
  // the console is built for a dashboard at its host's root
  var prefix = (window.__HERMES_BASE_PATH__ || "").replace(/\/+$/, "");

  function BittyTab() {
    if (prefix) {
      return React.createElement(
        "p",
        { style: { padding: "1rem", maxWidth: "40rem" } },
        "Bitty's tab needs the dashboard at its address's root, not under " +
          prefix +
          ". Open Bitty's console at its own address instead."
      );
    }
    return React.createElement("iframe", {
      src: "/api/plugins/bitty/console/",
      title: "Bitty's console",
      style: { display: "block", width: "100%", height: "calc(100dvh - 4rem)", border: 0 },
    });
  }

  plugins.register("bitty", BittyTab);
})();
