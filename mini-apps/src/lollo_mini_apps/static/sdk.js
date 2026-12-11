/* The lollo SDK, inlined into every app document (mini-apps/README.md).
   The app runs with an opaque origin and a policy that blocks its requests
   (not every channel: mini-apps/README.md, "Never claim"); its one way to its data
   is this object, which asks the shell, its parent page, by postMessage. The
   shell checks every call and makes it with the signed-in person's rights.

     lollo.whoami()                         -> {email, role, version, draft, preview}
     lollo.store("shared" | "mine")         -> a store:
       .list(collection)                    -> [{id, rev, value}]
       .get(collection, id)                 -> {id, rev, value} or null
       .add(collection, value)              -> {id, rev, value}  (a new id)
       .put(collection, id, value, rev)     -> {id, rev, value}  (rev: null to create)
       .delete(collection, id, rev)
     lollo.onRefresh(fn)                    -> fn() when the person comes back to the tab

   A failed call rejects with an Error whose .kind is denied, missing,
   conflict, limit or invalid; a conflict carries .current, the record as it
   is now (null: deleted). */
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
