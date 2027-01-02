/* The lollo SDK, inlined into every app document (mini-apps/README.md).
   The app runs with an opaque origin and a policy that blocks its requests
   (not every channel: mini-apps/README.md, "Never claim"); its one way to its data
   is this object, which asks the shell, its parent page, by postMessage. The
   shell checks every call and makes it with the signed-in person's rights.

     lollo.whoami()                         -> {email, role, version, draft, preview}
     lollo.store("shared" | "mine" | "each")  -> a store:
       .list(collection)                    -> [{id, rev, value}]
       .get(collection, id)                 -> {id, rev, value} or null
       .add(collection, value)              -> {id, rev, value}  (a new id)
       .put(collection, id, value, rev)     -> {id, rev, value}  (rev: null to create)
       .delete(collection, id, rev)
     lollo.onRefresh(fn)                    -> fn() when the person comes back to the tab

   "shared" is one set for the app; "mine" is each person's own, private to
   them; "each" is each person's own, read by everyone who can open the app and
   written only by its author. Every "each" record also carries .by, its
   author's email, set by the service: an app can't choose or change it. On
   "each", list returns every person's records; get, add, put and delete act on
   the caller's own only.

   A failed call rejects with an Error whose .kind is denied, missing,
   conflict, limit or invalid; a conflict carries .current, the record as it
   is now (null: deleted).

   It also replaces alert, confirm (false) and prompt (null), which the
   sandbox ignores, and shows them and every uncaught error or unhandled
   rejection in a banner inside the app's frame (mini-apps/app-errors). */
(function () {
  "use strict";
  var pending = {};
  var next = 1;
  var refreshers = [];

  function call(name, args) {
    return new Promise(function (resolve, reject) {
      var id = next++;
      pending[id] = { resolve: resolve, reject: reject };
      window.parent.postMessage({ lollo: 1, id: id, call: name, args: args || {} }, "*");
    });
  }

  window.addEventListener("message", function (event) {
    if (event.source !== window.parent) return;
    var msg = event.data;
    if (!msg || msg.lollo !== 1) return;
    if (msg.event === "refresh") {
      refreshers.slice().forEach(function (fn) {
        try {
          fn();
        } catch (e) {
          setTimeout(function () {
            throw e;
          });
        }
      });
      return;
    }
    var p = pending[msg.id];
    if (!p) return;
    delete pending[msg.id];
    if (msg.ok) {
      p.resolve(msg.result);
    } else {
      var info = msg.error || {};
      var err = new Error(info.message || "the call failed");
      err.kind = info.kind || "invalid";
      if ("current" in info) err.current = info.current;
      p.reject(err);
    }
  });

  function store(scope) {
    return {
      list: function (collection) {
        return call("list", { scope: scope, collection: collection });
      },
      get: function (collection, id) {
        return call("get", { scope: scope, collection: collection, id: id });
      },
      add: function (collection, value) {
        return call("put", { scope: scope, collection: collection, id: null, value: value, rev: null });
      },
      put: function (collection, id, value, rev) {
        return call("put", {
          scope: scope,
          collection: collection,
          id: id,
          value: value,
          rev: rev === undefined ? null : rev,
        });
      },
      delete: function (collection, id, rev) {
        return call("delete", { scope: scope, collection: collection, id: id, rev: rev });
      },
    };
  }

  // -- What goes wrong, shown in the app (mini-apps/app-errors) -----------------
  // The sandbox has no allow-modals, so the browser ignores alert, confirm and
  // prompt, and an uncaught error shows only in a console nobody opens. The
  // SDK shows both in a banner drawn here, in the app's own frame, never in
  // the shell: whatever an app writes stays under the shell's label that an
  // agent made it. A debugging aid for honest apps, not a boundary: an app can
  // remove the banner or replace these handlers.
  var MAX_LINES = 3;
  var MAX_TEXT = 300;
  var lines = [];
  var banner = null;
  var list = null;

  function textOf(x) {
    try {
      var s = typeof x === "string" ? x : String(x);
      return s.length > MAX_TEXT ? s.slice(0, MAX_TEXT - 3) + "..." : s;
    } catch (e) {
      return "(a value that cannot be shown)";
    }
  }

  function describe(e) {
    try {
      if (e && typeof e === "object") {
        var message = typeof e.message === "string" ? e.message : textOf(e);
        if (typeof e.kind === "string") return e.kind + ": " + message;
        return typeof e.name === "string" && e.name ? e.name + ": " + message : message;
      }
    } catch (ignored) {
      // a getter that throws: fall through
    }
    return textOf(e);
  }

  function element(doc, tag, css) {
    var el = doc.createElement(tag);
    el.style.cssText = "all:initial;" + css;
    return el;
  }

  function build(doc) {
    banner = element(
      doc,
      "div",
      "position:fixed;left:8px;right:8px;bottom:8px;z-index:2147483647;display:block;box-sizing:border-box;" +
        "max-height:40vh;overflow:auto;padding:8px 36px 8px 12px;border-radius:8px;background:#7f1d1d;" +
        "color:#fff;font:13px/1.4 system-ui,sans-serif"
    );
    banner.setAttribute("role", "status");
    list = element(doc, "div", "display:block;font:inherit;color:inherit");
    var close = element(
      doc,
      "button",
      "position:absolute;top:4px;right:6px;padding:4px 8px;cursor:pointer;color:#fff;font:18px/1 system-ui,sans-serif"
    );
    close.setAttribute("type", "button");
    close.setAttribute("aria-label", "Close");
    close.textContent = "×";
    close.addEventListener("click", function () {
      lines = [];
      banner.style.display = "none";
    });
    banner.appendChild(list);
    banner.appendChild(close);
  }

  function show(message) {
    try {
      var doc = window.document;
      if (!doc || !doc.documentElement) return;
      lines.push(textOf(message));
      if (lines.length > MAX_LINES) lines = lines.slice(lines.length - MAX_LINES);
      if (!banner) build(doc);
      // On <html>, not <body>: an app that rewrites its body keeps the banner.
      if (!doc.documentElement.contains(banner)) doc.documentElement.appendChild(banner);
      while (list.firstChild) list.removeChild(list.firstChild);
      lines.forEach(function (line) {
        var row = element(doc, "div", "display:block;margin:2px 0;font:inherit;color:inherit;white-space:pre-wrap;word-break:break-word;user-select:text");
        row.textContent = line;
        list.appendChild(row);
      });
      banner.style.display = "block";
    } catch (e) {
      // Never throw from here: an error in an error handler would come back.
    }
  }

  window.addEventListener("error", function (event) {
    var e = event && event.error;
    show("Error: " + describe(e !== undefined && e !== null ? e : event && event.message));
  });
  window.addEventListener("unhandledrejection", function (event) {
    show("Error: " + describe(event && event.reason));
  });
  window.alert = function (message) {
    show("Message: " + textOf(message === undefined ? "" : message));
  };
  window.confirm = function (message) {
    show(
      'This app asked to confirm "' + textOf(message === undefined ? "" : message) +
        "\", but apps can't show confirmations, so the answer was no."
    );
    return false;
  };
  window.prompt = function (message) {
    show(
      'This app asked "' + textOf(message === undefined ? "" : message) +
        "\", but apps can't ask questions in a pop-up, so it got no answer."
    );
    return null;
  };

  window.lollo = Object.freeze({
    whoami: function () {
      return call("whoami");
    },
    store: store,
    onRefresh: function (fn) {
      if (typeof fn === "function") refreshers.push(fn);
    },
  });
})();
