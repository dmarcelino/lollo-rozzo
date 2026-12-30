// Opens the panel a link leads to: /outlook/#planner, or #withheld inside the screening
// panel. The page's addresses and the ones agents give people name an id, which never
// reaches the server; a browser alone doesn't open a <details> for the id on it. Without
// this script every panel opens by hand, and the server opens the one with an error.
(function () {
  "use strict";
  function lead() {
    var id;
    try {
      id = decodeURIComponent(window.location.hash.slice(1));
    } catch (e) {
      return; // no id has this form
    }
    var target = id ? document.getElementById(id) : null;
    if (!target) return;
    for (var at = target; at; at = at.parentElement) {
      if (at.tagName === "DETAILS") at.open = true;
    }
    target.scrollIntoView(); // after opening, which moves it
  }
  window.addEventListener("hashchange", lead);
  lead();
})();
