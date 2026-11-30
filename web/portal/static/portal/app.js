/* Small helpers only. Every page and every link works without this file; it makes them nicer:
   the phone menu, the "/" search key, the slide-in alert panel, reply templates and unsaved notes. */
(function () {
  "use strict";

  function $(selector, root) { return (root || document).querySelector(selector); }

  // ------------------------------------------------------------- phone menu
  function setMenu(open) {
    document.body.classList.toggle("menu-open", open);
    var button = $("[data-menu]");
    if (button) button.setAttribute("aria-expanded", open ? "true" : "false");
  }

  // ------------------------------------------------------------- unsaved notes (kept in this browser tab only)
  var DRAFT = "p2c-draft:";
  function draftKey(id) { return DRAFT + (document.body.getAttribute("data-user") || "") + ":" + id; }
  function store(action) { try { return action(window.sessionStorage); } catch (e) { return null; } }

  function keepDraft(box) {
    var key = draftKey(box.getAttribute("data-draft"));
    store(function (s) { if (box.value.trim()) s.setItem(key, box.value); else s.removeItem(key); });
  }

  function restoreDrafts() {
    document.querySelectorAll("[data-tags^='draft-']").forEach(function (message) {
      var id = message.getAttribute("data-tags").slice(6);
      store(function (s) { s.removeItem(draftKey(id)); });
    });
    document.querySelectorAll("textarea[data-draft]").forEach(function (box) {
      var saved = store(function (s) { return s.getItem(draftKey(box.getAttribute("data-draft"))); });
      if (saved && !box.value) box.value = saved;
    });
  }

  function forgetDrafts() {
    store(function (s) {
      Object.keys(s).forEach(function (key) { if (key.indexOf(DRAFT) === 0) s.removeItem(key); });
    });
  }

  // ------------------------------------------------------------- slide-in panel
  var host = null;
  var openedFrom = location.search;
  var wanted = 0;                       // only the answer to the newest click is shown
  var request = null;

  function alertId(path) {
    var found = path.match(/^\/alerts\/(\d+)\/$/);
    return found ? found[1] : null;
  }

  function markRow(id) {
    document.querySelectorAll("tr[data-alert]").forEach(function (row) {
      row.classList.toggle("selected", row.getAttribute("data-alert") === String(id));
    });
  }

  function currentPanelId() {
    var panel = host && $(".panel", host);
    return panel ? panel.getAttribute("data-id") : null;
  }

  function stopLoading() {
    wanted += 1;
    if (request) request.abort();
    request = null;
  }

  function closePanel() {
    stopLoading();
    var id = currentPanelId();
    host.innerHTML = "";
    host.classList.remove("entering");
    document.body.classList.remove("panel-open");
    document.title = "Alerts · P2C Alert Center";
    markRow(null);
    var link = id && $("a[data-open='" + id + "']");
    if (link) link.focus({ preventScroll: true });
  }

  function loadingPanel(id) {
    host.innerHTML = '<a class="backdrop" data-close href="" tabindex="-1" aria-hidden="true"></a>' +
      '<aside class="panel" role="dialog" aria-label="Alert" aria-busy="true"><div class="panelhead"><div><h2></h2>' +
      '<div class="muted">Loading…</div></div><a class="btn" data-close href="">Close</a></div></aside>';
    $("h2", host).textContent = "A" + id;
    host.querySelectorAll("[data-close]").forEach(function (a) { a.href = host.getAttribute("data-close-url"); });
  }

  function openPanel(id) {
    stopLoading();
    var number = wanted;
    var page = location.href;
    var wasClosed = !$(".panel", host);
    host.classList.toggle("entering", wasClosed);
    if (wasClosed) loadingPanel(id); else $(".panel", host).setAttribute("aria-busy", "true");
    document.body.classList.add("panel-open");
    markRow(id);
    request = new AbortController();
    fetch("/alerts/" + id + "/panel/" + location.search, { credentials: "same-origin", signal: request.signal })
      .then(function (response) {
        // signed out, deleted alert, database problem...: open the real page, which explains it
        if (!response.ok || response.headers.get("X-P2C-Panel") !== "1") throw new Error("not a panel");
        return response.text();
      })
      .then(function (html) {
        if (number !== wanted) return;
        host.classList.remove("entering");
        host.innerHTML = html;
        document.title = "A" + id + " · P2C Alert Center";
        restoreDrafts();
        var title = $("#paneltitle", host);
        if (title) title.focus({ preventScroll: true });
      })
      .catch(function () {
        if (number !== wanted) return;
        location.replace(page);
      });
  }

  function go(url) {
    history.pushState(null, "", url);
  }

  function panelClick(event) {
    if (!host || event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    var close = event.target.closest("a[data-close]");
    if (close) {
      event.preventDefault();
      go(host.getAttribute("data-close-url"));
      closePanel();
      return;
    }
    var link = event.target.closest("a[data-open]");
    if (!link) {
      var row = event.target.closest("tr[data-alert]");
      if (!row || event.target.closest("a, button, input, select, label, summary") || String(window.getSelection())) return;
      link = $("a[data-open]", row);
    }
    if (!link) return;
    event.preventDefault();
    var id = link.getAttribute("data-open");
    if (currentPanelId() !== id || location.pathname !== link.pathname) go(link.getAttribute("href"));
    openPanel(id);
  }

  window.addEventListener("popstate", function () {
    if (!host) return;
    var id = alertId(location.pathname);
    var sameList = location.search === openedFrom || location.search === host.getAttribute("data-query");
    if (!sameList || (!id && location.pathname !== "/alerts/")) { location.reload(); return; }
    if (id) openPanel(id); else closePanel();
  });

  // ------------------------------------------------------------- events
  function typing(element) {
    return element && (element.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(element.tagName));
  }

  document.addEventListener("click", function (event) {
    if (event.defaultPrevented) return;
    if (event.target.closest("[data-menu]")) setMenu(!document.body.classList.contains("menu-open"));
    var views = $(".saveview[open]");
    if (views && !views.contains(event.target)) views.open = false;
    panelClick(event);
  });

  document.addEventListener("keydown", function (event) {
    if (event.key === "/" && !event.ctrlKey && !event.metaKey && !event.altKey && !typing(event.target)) {
      var box = $("#topsearch");
      if (box) {
        event.preventDefault();
        setMenu(false);
        if (currentPanelId() || (host && $(".panel", host))) { go(host.getAttribute("data-close-url")); closePanel(); }
        box.focus();
        box.select();
      }
      return;
    }
    if (event.key !== "Escape") return;
    if (document.body.classList.contains("menu-open")) { setMenu(false); return; }
    var views = $(".saveview[open]");
    if (views) { views.open = false; return; }
    if (host && $(".panel", host)) {
      if (typing(event.target)) { event.target.blur(); return; }
      go(host.getAttribute("data-close-url"));
      closePanel();
    }
  });

  document.addEventListener("input", function (event) {
    if (event.target.matches("textarea[data-draft]")) keepDraft(event.target);
  });

  document.addEventListener("change", function (event) {
    var picker = event.target;
    if (!picker.matches("select[data-templates]")) return;
    var option = picker.options[picker.selectedIndex];
    if (!option || !option.value) return;
    var form = picker.closest("form");
    var box = $("textarea", form);
    var body = option.getAttribute("data-body") || "";
    // replace an empty note or the previous template; never throw away words the person typed
    if (!box.value.trim() || box.value === box.getAttribute("data-filled")) box.value = body;
    else box.value = box.value.replace(/\s+$/, "") + "\n" + body;
    box.setAttribute("data-filled", box.value);
    var status = option.getAttribute("data-status");
    if (status) $("select[name='status']", form).value = status;
    keepDraft(box);
  });

  // one click, one save
  document.addEventListener("submit", function (event) {
    var form = event.target;
    var button = event.submitter;
    var question = (button && button.getAttribute("data-confirm")) || form.getAttribute("data-confirm");
    if (question && !window.confirm(question)) { event.preventDefault(); return; }
    if (form.method !== "post") return;
    if (button && button.getAttribute("formtarget")) return;          // a preview opens in a new tab: this page stays as it is
    if (form.getAttribute("data-sent")) { event.preventDefault(); return; }
    form.setAttribute("data-sent", "1");
    // getAttribute, because a form field called "action" would hide form.action
    if (String(form.getAttribute("action")).indexOf("/logout/") !== -1) forgetDrafts();
    setTimeout(function () {
      form.querySelectorAll("button[type='submit']").forEach(function (b) { b.disabled = true; });
    }, 0);
  });

  window.addEventListener("pageshow", function (event) {
    setMenu(false);
    if (event.persisted) { location.reload(); }          // a page from the Back button cache may be old
  });

  // ------------------------------------------------------------- work queue: count, "select all", show only the fields of the action
  function bulk() {
    var form = $("form[data-bulk]");
    if (!form) return;
    var boxes = form.querySelectorAll("input[name='id']");
    var all = $("[data-selectall]", form);
    var count = 0;
    boxes.forEach(function (box) { if (box.checked) count += 1; });
    $("[data-count]", form).textContent = count + " ticked";
    all.checked = count > 0 && count === boxes.length;
    all.indeterminate = count > 0 && count < boxes.length;
    form.querySelectorAll("[data-needs-js]").forEach(function (e) { e.hidden = false; });
    var action = $("select[name='action']", form).value;
    form.querySelectorAll("[data-for]").forEach(function (part) {
      part.hidden = part.getAttribute("data-for").split(" ").indexOf(action) === -1;
    });
    var many = count > Number(form.getAttribute("data-confirm-above"));
    $("[data-sure]", form).hidden = !many;
    if (!many) $("input[name='sure']", form).checked = false;
    $("[data-apply]", form).textContent = count ? "Apply to " + count + " ticked" : "Apply to ticked alerts";
  }

  document.addEventListener("change", function (event) {
    var form = event.target.closest("form[data-bulk]");
    if (!form) return;
    if (event.target.matches("[data-selectall]")) {
      form.querySelectorAll("input[name='id']").forEach(function (box) { box.checked = event.target.checked; });
    }
    bulk();
  });

  // ------------------------------------------------------------- show only the fields of the chosen repeat
  function repeats() {
    var picker = $("select[data-repeat]");
    if (!picker) return;
    document.querySelectorAll("[data-when]").forEach(function (part) {
      part.hidden = part.getAttribute("data-when") !== picker.value;
    });
  }

  document.addEventListener("change", function (event) {
    if (event.target.matches("select[data-repeat]")) repeats();
  });

  host = $("#panelhost");
  restoreDrafts();
  bulk();
  repeats();
})();
