/* The shell's script (mini-apps/isolation): the app frame's only channel.
   It answers messages from its own frame alone, for the SDK's fixed calls,
   and makes each call to the service itself, same origin, with the form
   token the page carries. The frame has an opaque origin, so its messages say
   "null" and the check is on the window they come from. If the frame loads a
   second time (the app navigated it, perhaps to another site), the shell
   removes it and answers nothing more. */
(function (root) {
  "use strict";
  var CALLS = { whoami: 1, list: 1, get: 1, put: 1, delete: 1 };
  var ARGS = ["scope", "collection", "id", "value", "rev"];

  // check MESSAGE -> the call to make, or null when the shell must ignore it
  function check(msg) {
    if (!msg || typeof msg !== "object" || msg.lollo !== 1) return null;
    if (typeof msg.id !== "number" || !isFinite(msg.id)) return null;
    if (typeof msg.call !== "string" || !Object.prototype.hasOwnProperty.call(CALLS, msg.call)) return null;
    var args = {};
    var given = msg.args && typeof msg.args === "object" ? msg.args : {};
    ARGS.forEach(function (k) {
      if (Object.prototype.hasOwnProperty.call(given, k)) args[k] = given[k];
    });
    return { id: msg.id, call: msg.call, args: args };
  }

  // reply ERROR-OR-RESULT -> the message the frame gets
  function reply(id, ok, payload) {
    return ok ? { lollo: 1, id: id, ok: true, result: payload } : { lollo: 1, id: id, ok: false, error: payload };
  }

  function start(doc, win, fetchFn) {
    var main = doc.getElementById("shell");
    var placeholder = doc.getElementById("app");
    if (!main || !placeholder || !placeholder.parentNode) return null;
    var api = main.getAttribute("data-api");
    var token = main.getAttribute("data-csrf");
    var loads = 0;
    var gone = false;
    // The page's frame has no src. Its copy (same sandbox, title and referrer
    // policy) gets one only once its load listener is on, so the document's
    // own load is always the first one counted, however late this script runs.
    var frame = placeholder.cloneNode(false);
    frame.removeAttribute("data-src");

    function stop(message) {
      gone = true;
      if (frame.parentNode) frame.parentNode.removeChild(frame);
      var note = doc.getElementById("stopped");
      if (note) {
        note.textContent = message;
        note.hidden = false;
      }
    }

    frame.addEventListener("load", function () {
      loads += 1;
      if (loads > 1) stop("This app left its page, so it was closed. Reload to open it again.");
    });
    frame.setAttribute("src", placeholder.getAttribute("data-src"));
    placeholder.parentNode.replaceChild(frame, placeholder);

    function send(msg) {
      if (!gone && frame.contentWindow) frame.contentWindow.postMessage(msg, "*");
    }

    win.addEventListener("message", function (event) {
      if (gone || event.source !== frame.contentWindow) return;
      var c = check(event.data);
      if (!c) return;
      fetchFn(api, {
        method: "POST",
        credentials: "same-origin",
        headers: { "content-type": "application/json", "x-lollo-csrf": token },
        body: JSON.stringify({ call: c.call, args: c.args }),
      })
        .then(function (r) {
          return r.json().then(
            function (body) {
              return { status: r.status, body: body };
            },
            function () {
              return { status: r.status, body: null };
            }
          );
        })
        .then(function (res) {
          if (res.status === 200 && res.body && "result" in res.body) {
            send(reply(c.id, true, res.body.result));
          } else {
            var err = (res.body && res.body.error) || {
              kind: res.status === 403 ? "denied" : "invalid",
              message: "the service refused the call; reload the page",
            };
            send(reply(c.id, false, err));
          }
        })
        .catch(function () {
          send(reply(c.id, false, { kind: "invalid", message: "the service could not be reached" }));
        });
    });

    function refresh() {
      if (doc.visibilityState === "visible") send({ lollo: 1, event: "refresh" });
    }
    win.addEventListener("focus", refresh);
    doc.addEventListener("visibilitychange", refresh);
    return { stop: stop };
  }

  var api = { check: check, reply: reply, start: start };
  if (typeof module !== "undefined" && module.exports) {
    module.exports = api;
  } else if (root && root.document) {
    start(root.document, root, root.fetch.bind(root));
  }
})(typeof window !== "undefined" ? window : null);
