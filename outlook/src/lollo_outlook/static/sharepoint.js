// The SharePoint form: a link pasted from the address bar becomes the address and the
// site at once, before anything is saved. The same rules as sharepoint_form.py, which
// has the last word and does it alone without this script. Both are tested with
// tests/sharepoint_form_cases.json; change them together.
//
// A link to a page or folder stands for its whole site. That is done only on a paste or
// a drop, with a note next to the field. What is typed by hand is corrected when the
// field is left, but such a link then stays for the server, which asks first: the click
// that leaves the field may be the one on Save.
(function () {
  "use strict";
  var addressField = document.getElementById("sharepoint_address");
  var sitesField = document.getElementById("sharepoint_sites");
  if (!addressField || !sitesField) return;
  // The sites the form was shown with and their address, for the server.
  var shownField = sitesField.form.elements.sharepoint_shown;
  var shownFor = sitesField.form.elements.sharepoint_shown_for;
  var addressNote = document.getElementById("sharepoint-address-note");
  var sitesNote = document.getElementById("sharepoint-sites-note");
  var saved = addressField.getAttribute("data-saved") || "";
  var ONEDRIVE = "-my.sharepoint.com";
  var PASTED = ["insertFromPaste", "insertFromDrop", "insertFromPasteAsQuotation"];

  function tenant(host) {
    var found = /^([a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)\.sharepoint\.com$/.exec(host);
    return found && !/-(my|admin)$/.test(found[1]) ? host : "";
  }
  function siteEntry(text) {
    var found = /^\/(sites|teams|personal)\/([^/\\"%*?#|:\x00-\x1f\x7f-\x9f]+)$/i.exec(text);
    if (!found || found[2].length > 128 || found[2] === "." || found[2] === "..") return "";
    // No invisible character, and no space but a single one between words.
    if (/[\p{Cf}\p{Co}\p{Cs}\p{Cn}]/u.test(found[2]) || found[2] !== found[2].trim().split(/\s+/).join(" ")) return "";
    return "/" + found[1].toLowerCase() + "/" + found[2];
  }
  // {address, site, within, deep}, or null for what is on no tenant's SharePoint.
  function readLink(value) {
    var text = value.trim();
    if (/[\\\x00-\x1f\x7f-\x9f]/.test(text)) return null;
    var found = /^(?:https?:\/\/)?([^/?#]*)([^?#]*)/i.exec(text);
    var host = found[1].toLowerCase();
    var path = found[2];
    var deep = path.length > 1; // more than the host
    var onedrive = host.endsWith(ONEDRIVE);
    var address = "";
    if (text[0] !== "/") {
      address = tenant(onedrive ? host.slice(0, -ONEDRIVE.length) + ".sharepoint.com" : host);
      if (!address) return null;
    }
    var direct = /^\/:[a-z]:\/([a-z])(?=\/)/i.exec(path);
    if (direct) {
      // Any other letter is a sharing link: a code, not a path.
      if (direct[1].toLowerCase() !== "r") return { address: address, site: "", within: false, deep: deep };
      path = path.slice(direct[0].length);
    }
    var segments = path.split("/");
    var site = "";
    if (segments.length > 2) {
      try {
        site = siteEntry("/" + segments[1] + "/" + decodeURIComponent(segments[2]));
        if (site.indexOf(",") >= 0) site = ""; // a comma parts the list's entries
      } catch (e) {
        site = "";
      }
    }
    // /sites/x on the OneDrive host is not the /sites/x the list would mean.
    if (address && site && site.startsWith("/personal/") !== onedrive) site = "";
    return { address: address, site: site, within: !!site && segments.slice(3).some(Boolean), deep: deep };
  }
  // One per line or comma; a comma inside a link is the link's own.
  function entries(text) {
    var out = [];
    text.split(/[\r\n]+/).forEach(function (line) {
      var isLink = /^(?:https?:\/\/|[a-z0-9-]+\.sharepoint\.com)/i.test(line.trim());
      out = out.concat(line.split(isLink ? /,\s*(?=https?:\/\/|\/|[a-z0-9-]+\.sharepoint\.com)/i : ","));
    });
    return out.map(function (entry) { return entry.trim(); }).filter(Boolean);
  }
  function once(list) {
    var seen = {};
    return list.filter(function (entry) {
      var key = "=" + entry.toLowerCase();
      if (seen[key]) return false;
      seen[key] = true;
      return true;
    });
  }
  // `asks`: leave a link to something inside a site as it is.
  function tidy(address, sites, asks) {
    var given = address.trim()[0] === "/" ? null : readLink(address);
    if (given && given.within && asks) return null;
    var kept = given ? given.address : address.trim();
    var listed = []; // each entry, and how it was given
    var elsewhere = [];
    var unnamed = [];
    entries(sites).forEach(function (entry) {
      var site = siteEntry(entry);
      if (site) return listed.push({ entry: site, how: "name" });
      var link = readLink(entry);
      if (!link) return listed.push({ entry: entry, how: "" });
      kept = kept || link.address;
      if (link.address && link.address !== kept) {
        listed.push({ entry: entry, how: "" });
        if (tenant(kept)) elsewhere.push([entry, link.address]);
      } else if (!link.site || (link.within && asks)) {
        listed.push({ entry: entry, how: "" });
        if (link.address && !link.site) unnamed.push(entry);
      } else {
        listed.push({ entry: link.site, how: link.within ? "part" : "link" });
      }
    });
    if (given && given.site) listed.push({ entry: given.site, how: given.within ? "part" : "link" });
    var dropped = [];
    listed = listed.filter(function (item) {
      var from = item.how === "name" && tenant(kept) ? owner[item.entry.toLowerCase()] : "";
      if (!from || from === kept) return true;
      dropped.push({ site: item.entry, from: from });
      return false;
    });
    function named(site) {
      return listed.some(function (item) {
        return (item.how === "name" || item.how === "link") && item.entry.toLowerCase() === site.toLowerCase();
      });
    }
    return {
      address: kept,
      listed: listed,
      whole: once(listed.filter(function (item) { return item.how === "part" && !named(item.entry); }).map(entryOf)),
      dropped: dropped,
      elsewhere: elsewhere,
      unnamed: unnamed,
      given: given
    };
  }
  function entryOf(item) {
    return item.entry;
  }

  // Which address each listed site is on, as far as it is known, by its lowercase name.
  // A site that a link gave has lost its host in the list, so with another address it is
  // taken out, and put back when its own address returns.
  var owner = Object.create(null);
  var away = Object.create(null);
  shownField.value.split(/[\r\n]+/).forEach(function (site) {
    if (site && shownFor.value) owner[site.toLowerCase()] = shownFor.value;
  });
  // The sites a link to a page or folder stands for, named until the form is saved.
  var widened = [];

  // Both fields as tidy() has them. A field that needs nothing is not touched, so the
  // cursor and the browser's undo stay as they are.
  function correct(asks) {
    var result = tidy(addressField.value, sitesField.value, asks);
    if (!result) return null;
    var known = tenant(result.address);
    result.dropped.forEach(function (gone) {
      (away[gone.from] = away[gone.from] || []).push(gone.site);
      delete owner[gone.site.toLowerCase()];
    });
    result.listed.forEach(function (item) {
      if (item.how === "link" || item.how === "part") owner[item.entry.toLowerCase()] = known;
    });
    result.whole.forEach(function (site) { widened.push({ site: site, on: known }); });
    var back = (known && away[known]) || [];
    delete away[known];
    back.forEach(function (site) { owner[site.toLowerCase()] = known; });
    var sites = once(back.concat(result.listed.map(entryOf)));
    if (addressField.value !== result.address) addressField.value = result.address;
    if (entries(sitesField.value).join("\n") !== sites.join("\n")) sitesField.value = sites.join("\n");
    if (known) {
      shownFor.value = known;
      shownField.value = sites.filter(function (site) { return owner[site.toLowerCase()] === known; }).join("\n");
    }
    return result;
  }
  function short(text) {
    return text.length > 80 ? text.slice(0, 77) + "..." : text;
  }
  function aboutWidened() {
    var now = entries(sitesField.value).map(function (site) { return site.toLowerCase(); });
    var sites = once(widened.filter(function (one) {
      var name = one.site.toLowerCase();
      return now.indexOf(name) >= 0 && (owner[name] || "") === one.on;
    }).map(function (one) { return one.site; }));
    if (!sites.length) return "";
    return "Added " + sites.join(", ") + ". Agents may read all of " + (sites.length > 1 ? "them" : "it") +
      ", not only the page or folder in the link.";
  }
  function explain(result, fromAddress, wasEmpty) {
    var about = [];
    var given = fromAddress ? result.given : null;
    if (given && given.site) about.push("Only the name is kept here. The site " + given.site + " is in the list below.");
    else if (given && given.deep) {
      about.push("Only the name is kept here. The link doesn't say which site it is: add the site below.");
    }
    if (!fromAddress && wasEmpty && tenant(result.address)) about.push("Taken from the link below.");
    if (saved && tenant(result.address) && result.address !== saved) about.push("Saving this signs out of " + saved + ".");
    if (result.dropped.length) about.push("The sites on " + result.dropped[0].from + " were taken out of the list.");
    addressNote.textContent = about.join(" ");

    about = [aboutWidened()];
    if (result.elsewhere.length) {
      about.push(short(result.elsewhere[0][0]) + " is on " + result.elsewhere[0][1] + ", not on " + result.address +
        ". Only sites on your own SharePoint address can be listed.");
    }
    if (result.unnamed.length) {
      about.push(short(result.unnamed[0]) + " doesn't say which site it is. Open the site and copy the address from there.");
    }
    sitesNote.textContent = about.filter(Boolean).join(" ");
  }

  [addressField, sitesField].forEach(function (field) {
    field.addEventListener("input", function (e) {
      if (PASTED.indexOf(e.inputType) < 0) {
        if (field === addressField) addressNote.textContent = "";
        else sitesNote.textContent = aboutWidened();
        return;
      }
      var wasEmpty = !addressField.value.trim();
      explain(correct(false), field === addressField, wasEmpty);
    });
    // No note here: it would move the Save button from under the click.
    field.addEventListener("change", function () { correct(true); });
  });
})();
