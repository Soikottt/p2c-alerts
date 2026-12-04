/* Column chooser for every table: tick the columns you want, the choice is remembered in this browser. No data leaves the page. */
(function () {
  "use strict";
  var PREFIX = "p2c.cols.";

  function load(key) {
    try { var v = JSON.parse(window.localStorage.getItem(key) || "[]"); return Array.isArray(v) ? v : []; } catch (e) { return []; }
  }
  function save(key, hidden) {
    try { if (hidden.length) { window.localStorage.setItem(key, JSON.stringify(hidden)); } else { window.localStorage.removeItem(key); } } catch (e) { /* private window: the choice just lasts until the page closes */ }
  }
  function hasChoice(key) {
    try { return window.localStorage.getItem(key) !== null; } catch (e) { return false; }
  }
  function loadWidths(key) {
    try { var v = JSON.parse(window.localStorage.getItem(key) || "{}"); return v && typeof v === "object" && !Array.isArray(v) ? v : {}; } catch (e) { return {}; }
  }
  function saveWidths(key, widths) {
    try { if (Object.keys(widths).length) { window.localStorage.setItem(key, JSON.stringify(widths)); } else { window.localStorage.removeItem(key); } } catch (e) { /* just not remembered */ }
  }
  function el(tag, cls, text) {
    var node = document.createElement(tag);
    if (cls) { node.className = cls; }
    if (text !== undefined) { node.textContent = text; }
    return node;
  }

  function setup(table, number) {
    var head = table.tHead && table.tHead.rows[0];
    if (!head || head.cells.length < 3) { return; }
    var names = [];
    var seen = {};
    for (var i = 0; i < head.cells.length; i += 1) {
      if (head.cells[i].colSpan > 1) { return; }
      var name = (head.cells[i].textContent || "").replace(/\s+/g, " ").trim() || ("Column " + (i + 1));
      if (seen[name]) { name += " (" + (i + 1) + ")"; }
      seen[name] = true;
      names.push(name);
    }
    var key = PREFIX + window.location.pathname + "." + number + "." + names.join("|").slice(0, 200);
    var saved = load(key).filter(function (n) { return names.indexOf(n) !== -1; });
    var widthKey = key + ".w";
    var widths = loadWidths(widthKey);
    var explicit = saved.length > 0 || hasChoice(key) || Object.keys(widths).length > 0;       // the person chose: then we never hide anything by ourselves
    var hidden = saved.slice();
    var auto = false;                                          // true while the page hid columns only to make the table fit

    var wrap = table.closest(".tablewrap") || table;
    var bar = el("div", "colbar");
    var button = el("button", "btn small", "Columns");
    button.type = "button";
    button.setAttribute("aria-expanded", "false");
    var menu = el("div", "colmenu");
    menu.hidden = true;
    menu.setAttribute("role", "group");
    menu.setAttribute("aria-label", "Choose the columns of this table");
    var boxes = [];
    names.forEach(function (n) {
      var label = el("label", "check");
      var box = document.createElement("input");
      box.type = "checkbox";
      box.addEventListener("change", function () { collect(); });
      label.appendChild(box);
      label.appendChild(el("span", "", n));
      menu.appendChild(label);
      boxes.push(box);
    });
    var actions = el("div", "colactions");
    var all = el("button", "btn small", "Show all");
    all.type = "button";
    all.addEventListener("click", function () { boxes.forEach(function (b) { b.checked = true; }); collect(); });
    actions.appendChild(all);
    menu.appendChild(actions);
    bar.appendChild(button);
    bar.appendChild(menu);
    var reset = el("button", "btn small", "Reset widths");
    reset.type = "button";
    reset.hidden = true;
    bar.appendChild(reset);
    var note = el("p", "muted small colnote");
    note.hidden = true;
    bar.appendChild(note);
    wrap.parentNode.insertBefore(bar, wrap);

    function apply() {
      var rows = table.rows;
      for (var r = 0; r < rows.length; r += 1) {
        var cells = rows[r].cells;
        if (cells.length !== names.length) { continue; }
        for (var c = 0; c < cells.length; c += 1) {
          if (hidden.indexOf(names[c]) !== -1) { cells[c].classList.add("colhide"); } else { cells[c].classList.remove("colhide"); }
        }
      }
      boxes.forEach(function (b, idx) { b.checked = hidden.indexOf(names[idx]) === -1; b.disabled = b.checked && hidden.length === names.length - 1; });
      button.textContent = hidden.length ? "Columns (" + hidden.length + " hidden)" : "Columns";
      button.classList.toggle("on", hidden.length > 0);
    }
    function collect() {
      hidden = names.filter(function (n, idx) { return !boxes[idx].checked; });
      if (hidden.length === names.length) { hidden.pop(); }      // at least one column stays
      explicit = true;
      auto = false;
      note.hidden = true;
      save(key, hidden);
      apply();
      applyWidths();
    }
    function overflows() { return wrap.scrollWidth > wrap.clientWidth + 1; }
    function fit() {
      // Only on a computer-size screen, and only when the person has not chosen columns: make the table fit without sideways scrolling.
      if (explicit || window.innerWidth < 761) { return; }
      table.classList.remove("dense");
      hidden = [];
      apply();
      if (!overflows()) { return; }
      table.classList.add("dense");
      var order = [];
      for (var k = names.length - 1; k >= 1; k -= 1) { order.push(names[k]); }     // from the right; the first column stays
      while (overflows() && order.length) {
        hidden.push(order.shift());
        apply();
      }
      auto = hidden.length > 0;
      if (auto) {
        note.textContent = hidden.length + " column" + (hidden.length > 1 ? "s are" : " is") + " hidden so the table fits your screen. Click Columns to choose the ones you want.";
        note.hidden = false;
      }
    }
    // ---- drag the right edge of a heading to change the width of a column (desktop only; remembered in this browser)
    var grips = [];
    function applyWidths() {
      var any = false;
      for (var i = 0; i < head.cells.length; i += 1) {
        var cell = head.cells[i];
        var w = widths[names[i]];
        if (w && window.innerWidth >= 761) { cell.style.width = w + "px"; cell.style.minWidth = w + "px"; cell.style.maxWidth = w + "px"; any = true; }
        else { cell.style.width = ""; cell.style.minWidth = ""; cell.style.maxWidth = ""; }
      }
      if (any) {
        var total = 0;
        for (var j = 0; j < head.cells.length; j += 1) { if (hidden.indexOf(names[j]) === -1) { total += widths[names[j]] || head.cells[j].offsetWidth; } }
        table.style.width = total + "px";
        table.style.tableLayout = "fixed";
      } else { table.style.width = ""; table.style.tableLayout = ""; }
      table.classList.toggle("resized", any);
      reset.hidden = !any;
    }
    function startDrag(index, event) {
      if (window.innerWidth < 761) { return; }
      event.preventDefault();
      event.stopPropagation();
      for (var i = 0; i < head.cells.length; i += 1) {                 // freeze every visible column at its present width first
        if (hidden.indexOf(names[i]) === -1 && !widths[names[i]]) { widths[names[i]] = Math.max(48, head.cells[i].offsetWidth); }
      }
      var startX = event.clientX;
      var startW = widths[names[index]] || head.cells[index].offsetWidth;
      var grip = grips[index];
      grip.classList.add("on");
      try { grip.setPointerCapture(event.pointerId); } catch (e) { /* older browser: the move still works over the heading */ }
      function move(e) {
        widths[names[index]] = Math.min(900, Math.max(48, Math.round(startW + e.clientX - startX)));
        applyWidths();
      }
      function stop() {
        grip.classList.remove("on");
        grip.removeEventListener("pointermove", move);
        grip.removeEventListener("pointerup", stop);
        grip.removeEventListener("pointercancel", stop);
        explicit = true;
        auto = false;
        note.hidden = true;
        saveWidths(widthKey, widths);
      }
      grip.addEventListener("pointermove", move);
      grip.addEventListener("pointerup", stop);
      grip.addEventListener("pointercancel", stop);
    }
    function clearWidths() {
      widths = {};
      saveWidths(widthKey, widths);
      applyWidths();
    }
    table.classList.add("resizable");
    for (var g = 0; g < head.cells.length; g += 1) {
      (function (index) {
        var grip = el("span", "colgrip");
        grip.setAttribute("role", "separator");
        grip.setAttribute("aria-label", "Drag to change the width of " + names[index] + ". Double-click to reset all widths.");
        grip.title = "Drag to change the width. Double-click to reset.";
        grip.addEventListener("pointerdown", function (e) { startDrag(index, e); });
        grip.addEventListener("dblclick", clearWidths);
        grip.addEventListener("click", function (e) { e.stopPropagation(); });
        head.cells[index].appendChild(grip);
        grips.push(grip);
      }(g));
    }
    reset.addEventListener("click", clearWidths);
    button.addEventListener("click", function (e) {
      e.stopPropagation();
      menu.hidden = !menu.hidden;
      button.setAttribute("aria-expanded", menu.hidden ? "false" : "true");
    });
    menu.addEventListener("click", function (e) { e.stopPropagation(); });
    document.addEventListener("click", function () { menu.hidden = true; button.setAttribute("aria-expanded", "false"); });
    document.addEventListener("keydown", function (e) {
      if (e.key === "Escape" && !menu.hidden) { menu.hidden = true; button.setAttribute("aria-expanded", "false"); button.focus(); }
    });
    apply();
    applyWidths();
    fit();
    var timer = null;
    window.addEventListener("resize", function () {
      window.clearTimeout(timer);
      timer = window.setTimeout(function () { applyWidths(); if (!explicit) { fit(); } }, 200);
    });
  }

  var tables = document.querySelectorAll(".tablewrap table, table[data-columns]");
  for (var t = 0; t < tables.length; t += 1) { setup(tables[t], t); }
}());
