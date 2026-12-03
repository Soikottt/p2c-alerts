/* Live search: every letter narrows the list at once, like Ctrl+F. No data leaves the page. */
(function () {
  "use strict";
  function norm(text) { return (text || "").toLowerCase().replace(/\s+/g, " ").trim(); }
  function setup(box) {
    var area = document.querySelector(box.getAttribute("data-live-filter"));
    var counter = document.querySelector(box.getAttribute("data-live-count") || "#none");
    if (!area) { return; }
    function run() {
      var words = norm(box.value).split(" ").filter(Boolean);
      var items = area.querySelectorAll("[data-filter-text]");
      var shown = 0;
      items.forEach(function (item) {
        var text = norm(item.getAttribute("data-filter-text"));
        var ok = words.every(function (w) { return text.indexOf(w) !== -1; });
        if (ok) { item.removeAttribute("data-filter-hidden"); shown += 1; } else { item.setAttribute("data-filter-hidden", "1"); }
      });
      area.querySelectorAll("fieldset").forEach(function (group) {
        var any = group.querySelector("[data-filter-text]:not([data-filter-hidden])");
        if (any || !words.length) { group.removeAttribute("data-filter-empty"); } else { group.setAttribute("data-filter-empty", "1"); }
      });
      if (counter) { counter.textContent = words.length ? (shown + " of " + items.length + " shown" + (shown ? "" : " - nothing matches")) : ""; }
    }
    box.addEventListener("input", run);
    box.addEventListener("search", run);
    box.addEventListener("keydown", function (e) { if (e.key === "Enter") { e.preventDefault(); } });   // Enter must not save the form
    run();
  }
  document.querySelectorAll("input[data-live-filter]").forEach(setup);
}());
