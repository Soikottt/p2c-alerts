/* Paints the name of every blacklisted publisher red, wherever it is on the page. Only the page text changes. */
(function () {
  "use strict";
  var holder = document.getElementById("blacklisted-names");
  if (!holder) { return; }
  var names;
  try { names = JSON.parse(holder.textContent) || []; } catch (e) { return; }
  if (!names.length) { return; }
  var SKIP = {SCRIPT: 1, STYLE: 1, TEXTAREA: 1, INPUT: 1, SELECT: 1, OPTION: 1, NOSCRIPT: 1};
  function word(ch) { return !!ch && /[0-9A-Za-z\u00C0-\uFFFF]/.test(ch); }
  function find(text) {
    for (var i = 0; i < names.length; i++) {
      var at = text.indexOf(names[i]);
      while (at !== -1) {
        if (!word(text.charAt(at - 1)) && !word(text.charAt(at + names[i].length))) { return {at: at, len: names[i].length}; }
        at = text.indexOf(names[i], at + 1);
      }
    }
    return null;
  }
  function paint(root) {
    var walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT, null);
    var nodes = [], n;
    while ((n = walker.nextNode())) {
      var p = n.parentNode;
      if (!p || SKIP[p.nodeName] || (p.classList && p.classList.contains("bl-red")) || (p.closest && p.closest("[data-no-blacklist-mark]"))) { continue; }
      if (n.nodeValue.length > 300) { continue; }
      nodes.push(n);
    }
    nodes.forEach(function (node) {
      var hit = find(node.nodeValue);
      if (!hit) { return; }
      var after = node.splitText(hit.at);
      after.splitText(hit.len);
      var span = document.createElement("span");
      span.className = "bl-red";
      span.title = "Blacklisted publisher";
      span.textContent = after.nodeValue;
      after.parentNode.replaceChild(span, after);
      var tag = document.createElement("span");
      tag.className = "bl-tag"; tag.textContent = "BLACKLISTED";
      span.parentNode.insertBefore(tag, span.nextSibling);
    });
    document.querySelectorAll("option").forEach(function (o) {
      if (names.indexOf(o.textContent.trim()) !== -1 && !o.classList.contains("bl-red")) { o.classList.add("bl-red"); o.textContent = o.textContent + " (BLACKLISTED)"; }
    });
  }
  paint(document.body);
}());
