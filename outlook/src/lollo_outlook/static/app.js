// The sign-in stream (outlook/src/lollo_outlook/stream.py): shows the sign-in
// browser's page on a canvas and sends the person's pointer, wheel, keys and
// text as a closed set of JSON messages. Nothing typed is kept or logged here.
// The stream's WebSocket needs a single-use ticket, fetched with the form token.
(function () {
  "use strict";
  var box = document.getElementById("signin-stream");
  if (!box) return;
  var csrf = document.body.getAttribute("data-csrf") || "";
  var path = box.getAttribute("data-path");
  var canvas = document.getElementById("signin-screen");
  var address = document.getElementById("signin-address");
  var status = document.getElementById("signin-status");
  var field = document.getElementById("signin-text");
  var context = canvas.getContext("2d");
  var ws = null;
  var size = { width: 1280, height: 900 };
  var pendingMove = null;
  var SPECIAL = ["Enter", "Tab", "Backspace", "Delete", "Escape", "ArrowLeft", "ArrowUp", "ArrowRight",
    "ArrowDown", "Home", "End", "PageUp", "PageDown", " "];

  // Line breaks and tabs are never typed as text: a password pasted with its line
  // break would otherwise submit it, or be refused.
  function typed(text) {
    return text.replace(/[\r\n\t]/g, "").slice(0, 1000);
  }
  function say(text) {
    status.textContent = text;
  }
  // Outlook is in, and the picture goes on to Teams or SharePoint.
  function showStep(step) {
    document.querySelectorAll("[data-step]").forEach(function (part) {
      part.hidden = part.getAttribute("data-step").split(" ").indexOf(step) < 0;
    });
  }
  function send(message) {
    if (ws && ws.readyState === 1) ws.send(JSON.stringify(message));
  }
  function mods(e) {
    return (e.altKey ? 1 : 0) | (e.ctrlKey ? 2 : 0) | (e.metaKey ? 4 : 0) | (e.shiftKey ? 8 : 0);
  }
  function viewport() {
    var width = Math.max(320, Math.min(1280, Math.round(box.clientWidth)));
    var height = Math.max(320, Math.min(900, Math.round(window.innerHeight * 0.7)));
    size = { width: width, height: height };
    canvas.width = width;
    canvas.height = height;
    send({ t: "viewport", width: width, height: height });
  }
  function point(e) {
    var rect = canvas.getBoundingClientRect();
    var x = ((e.clientX - rect.left) / rect.width) * size.width;
    var y = ((e.clientY - rect.top) / rect.height) * size.height;
    return { x: Math.max(0, Math.min(size.width, x)), y: Math.max(0, Math.min(size.height, y)) };
  }
  var BUTTONS = ["left", "middle", "right"];

  canvas.addEventListener("pointerdown", function (e) {
    canvas.focus();
    var p = point(e);
    send({ t: "pointer", kind: "down", x: p.x, y: p.y, button: BUTTONS[e.button] || "left",
      clicks: Math.max(1, Math.min(3, e.detail || 1)), mods: mods(e) });
    e.preventDefault();
  });
  canvas.addEventListener("pointerup", function (e) {
    var p = point(e);
    send({ t: "pointer", kind: "up", x: p.x, y: p.y, button: BUTTONS[e.button] || "left",
      clicks: Math.max(1, Math.min(3, e.detail || 1)), mods: mods(e) });
    e.preventDefault();
  });
  canvas.addEventListener("pointermove", function (e) {
    if (pendingMove === null) {
      requestAnimationFrame(function () {
        var m = pendingMove;
        pendingMove = null;
        if (m) send(m);
      });
    }
    var p = point(e);
    pendingMove = { t: "pointer", kind: "move", x: p.x, y: p.y, button: "none", clicks: 0, mods: mods(e) };
  });
  canvas.addEventListener("contextmenu", function (e) {
    e.preventDefault();
  });
  canvas.addEventListener("wheel", function (e) {
    var p = point(e);
    var dx = Math.max(-2000, Math.min(2000, e.deltaX));
    var dy = Math.max(-2000, Math.min(2000, e.deltaY));
    send({ t: "wheel", x: p.x, y: p.y, dx: dx, dy: dy, mods: mods(e) });
    e.preventDefault();
  }, { passive: false });

  function key(kind, e) {
    if (e.key === "Escape" && kind === "down" && !mods(e)) {
      // Esc leaves the picture, so the keyboard reaches the rest of the page.
      canvas.blur();
      if (field) field.focus();
      e.preventDefault();
      return;
    }
    if (e.isComposing) return;
    if (SPECIAL.indexOf(e.key) >= 0 || e.key.length === 1) {
      send({ t: "key", kind: kind, key: e.key, code: (e.code || "").slice(0, 32), mods: mods(e) });
      e.preventDefault();
    }
  }
  canvas.addEventListener("keydown", function (e) { key("down", e); });
  canvas.addEventListener("keyup", function (e) { if (e.key !== "Escape") key("up", e); });
  canvas.addEventListener("paste", function (e) {
    var text = typed((e.clipboardData && e.clipboardData.getData("text")) || "");
    if (text) send({ t: "text", text: text });
    e.preventDefault();
  });

  // The text field: a phone's keyboard, a password manager's paste, or typing
  // without the picture focused. What is typed goes on, and the field is emptied.
  if (field) {
    field.addEventListener("input", function () {
      var text = typed(field.value);
      field.value = "";
      if (text) send({ t: "text", text: text });
    });
    field.addEventListener("keydown", function (e) {
      if (["Enter", "Backspace", "Tab"].indexOf(e.key) >= 0 && !field.value) {
        if (e.key === "Tab" && !e.altKey) return; // Tab leaves the field, as anywhere
        send({ t: "key", kind: "down", key: e.key, code: e.code || "", mods: mods(e) });
        send({ t: "key", kind: "up", key: e.key, code: e.code || "", mods: mods(e) });
        e.preventDefault();
      }
    });
  }

  function draw(data) {
    createImageBitmap(new Blob([data], { type: "image/jpeg" })).then(function (bitmap) {
      if (canvas.width !== bitmap.width || canvas.height !== bitmap.height) {
        canvas.width = bitmap.width;
        canvas.height = bitmap.height;
      }
      context.drawImage(bitmap, 0, 0);
      bitmap.close();
    }).catch(function () {});
  }

  function open(ticket, wsPath) {
    ws = new WebSocket("wss://" + location.host + wsPath + "?ticket=" + encodeURIComponent(ticket));
    ws.binaryType = "arraybuffer";
    ws.onopen = function () {
      say("");
      viewport();
    };
    ws.onmessage = function (event) {
      if (typeof event.data !== "string") {
        draw(event.data);
        return;
      }
      var message;
      try {
        message = JSON.parse(event.data);
      } catch (e) {
        return;
      }
      if (message.type === "address") address.textContent = message.url || "(none yet)";
      else if (message.type === "step") showStep(message.step);
      else if (message.type === "note") say(message.text || "");
      else if (message.type === "end") {
        say("The sign-in has ended. Reloading…");
        location.reload();
      }
    };
    ws.onclose = function () {
      ws = null;
      say("The picture closed. Reload the page to see the sign-in again.");
    };
  }

  fetch(path + "/ticket", {
    method: "POST",
    credentials: "same-origin",
    headers: { "content-type": "application/json", "x-csrf-token": csrf },
    body: "{}"
  })
    .then(function (response) {
      return response.json().then(function (body) {
        return { ok: response.ok, body: body };
      });
    })
    .then(function (result) {
      if (!result.ok) {
        say(result.body.error || "The sign-in can't be shown.");
        setTimeout(function () { location.reload(); }, 3000);
        return;
      }
      open(result.body.ticket, result.body.path);
    })
    .catch(function () {
      say("Could not reach the server. Reload the page to try again.");
    });

  var resizing = null;
  window.addEventListener("resize", function () {
    clearTimeout(resizing);
    resizing = setTimeout(viewport, 300);
  });
})();
