/* The formatting editor (made from the Streamlit app's rich_note editor). It writes into the text box marked data-rich. */
(function(){
"use strict";
var source = document.querySelector("textarea[data-rich]");
if (!source) return;
var $ = function(id){ return document.getElementById("rn-" + id); };
var box = document.createElement("div");
box.className = "rn";
box.innerHTML = '<div id="rn-wrap"><div id="rn-toolbar"></div><div id="rn-linkbar"><span>Link address:</span>' +
  '<input id="rn-linkUrl" type="text" placeholder="https://example.com" autocomplete="off">' +
  '<button type="button" class="go" id="rn-linkOk">Apply</button><button type="button" id="rn-linkNo">Cancel</button>' +
  '<span id="rn-linkerr"></span></div><div id="rn-editor" contenteditable="true" spellcheck="true" role="textbox" aria-multiline="true"></div>' +
  '<div id="rn-pal"></div><div id="rn-help"></div></div>';
source.parentNode.insertBefore(box, source.nextSibling);
var ed = $("editor"), toolbar = $("toolbar"), wrap = $("wrap"), pal = $("pal"), help = $("help");
var linkbar = $("linkbar"), linkInput = $("linkUrl"), linkErr = $("linkerr");
var saved = null, linkRange = null, palKind = null, touched = false;
var SIZES = [10, 12, 13, 14, 16, 18, 20, 24, 28, 32, 36, 48];
var COLORS = ["#000000","#434343","#666666","#999999","#cccccc","#ffffff","#d93025","#e8710a",
              "#f9ab00","#188038","#12a4af","#1a73e8","#9334e6","#d01884","#7a5200","#174ea6"];
var BOX_OFF = "☐", BOX_ON = "☑";

/* ---------------------------------------------------------------- keeping the real form field up to date */
function getHTML(){
  var c = ed.cloneNode(true);
  Array.prototype.forEach.call(c.querySelectorAll(".cb"), function(s){ s.replaceWith(document.createTextNode(s.textContent)); });
  var html = c.innerHTML.replace(/​/g, "");
  var text = c.textContent.replace(/[​\s ]/g, "");
  if (!text) return "";
  return '<div data-rn="1">' + html + "</div>";
}
/* The field changes only after the person changed something, so saving without editing keeps the stored text. */
function emit(){ if (touched) source.value = getHTML(); }
function scheduleEmit(){ touched = true; emit(); }

/* ---------------------------------------------------------------- helpers */
function escHtml(s){ return String(s).replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/>/g,"&gt;"); }
function escAttr(s){ return escHtml(s).replace(/"/g,"&quot;"); }
function unwrap(el){ while (el.firstChild) el.parentNode.insertBefore(el.firstChild, el); el.remove(); }
function selInEditor(){ var s = window.getSelection(); return s.rangeCount && ed.contains(s.anchorNode); }

function decorate(root){
  var w = document.createTreeWalker(root, NodeFilter.SHOW_TEXT), nodes = [];
  while (w.nextNode()) nodes.push(w.currentNode);
  nodes.forEach(function(n){
    if (n.parentNode.closest && n.parentNode.closest(".cb")) return;
    if (!/[☐☑]/.test(n.nodeValue)) return;
    var frag = document.createDocumentFragment();
    n.nodeValue.split(/([☐☑])/).forEach(function(p){
      if (!p) return;
      if (p === BOX_OFF || p === BOX_ON){
        var s = document.createElement("span"); s.className = "cb"; s.contentEditable = "false"; s.textContent = p; frag.appendChild(s);
      } else frag.appendChild(document.createTextNode(p));
    });
    n.parentNode.replaceChild(frag, n);
  });
}
function updateEmpty(){
  var text = ed.textContent.replace(/[​\s ]/g, "");
  ed.classList.toggle("empty", !text && !ed.querySelector("li,.cb") && ed.children.length <= 1);
}
function ensureNotEmpty(){
  var h = ed.innerHTML.replace(/\s/g, "");
  if (h === "" || h === "<br>"){ ed.innerHTML = "<div><br></div>"; var r = document.createRange(); r.setStart(ed.firstChild, 0); r.collapse(true);
    var s = window.getSelection(); s.removeAllRanges(); s.addRange(r); }
}
function setContent(html){
  var m = /^\s*<div data-rn="1">([\s\S]*)<\/div>\s*$/.exec(html || "");
  if (m) html = m[1];
  ed.innerHTML = html && html.trim() ? html : "<div><br></div>";
  decorate(ed);
  updateEmpty();
}

/* selection save / restore (toolbar clicks and the link box steal focus) */
document.addEventListener("selectionchange", function(){
  var s = window.getSelection();
  if (s.rangeCount && ed.contains(s.anchorNode)) saved = s.getRangeAt(0).cloneRange();
  updateState();
});
function restore(){
  if (document.activeElement === ed && selInEditor()) return;
  ed.focus();
  if (saved){ var s = window.getSelection(); s.removeAllRanges(); s.addRange(saved); }
}
function afterChange(){ ensureNotEmpty(); updateEmpty(); scheduleEmit(); updateState(); }
function exec(cmd, val, css){
  restore();
  document.execCommand("styleWithCSS", false, !!css);
  var ok = document.execCommand(cmd, false, val);
  document.execCommand("styleWithCSS", false, false);
  afterChange();
  return ok;
}

/* ---------------------------------------------------------------- blocks (indent, headings, clear) */
function topOf(n){
  var s = window.getSelection();
  if (n === ed){ n = ed.childNodes[Math.min(s.anchorOffset, ed.childNodes.length - 1)] || null; }
  while (n && n.parentNode !== ed) n = n.parentNode;
  return n;
}
function ensureBlock(){
  var s = window.getSelection(); if (!s.rangeCount) return;
  var t = topOf(s.anchorNode);
  if (!t || t.nodeType === 3 || /^(SPAN|B|I|U|FONT|A|STRIKE|S|STRONG|EM|BR)$/.test(t.nodeName)) document.execCommand("formatBlock", false, "div");
}
function topBlockRange(){
  var s = window.getSelection(); if (!s.rangeCount) return [];
  var r = s.getRangeAt(0), kids = Array.prototype.slice.call(ed.childNodes);
  var a = kids.indexOf(topOf(r.startContainer)), b = kids.indexOf(topOf(r.endContainer));
  if (a < 0 || b < 0) return [];
  return [Math.min(a, b), Math.max(a, b)];
}
function topBlocks(){
  var ix = topBlockRange(); if (!ix.length) return [];
  return Array.prototype.slice.call(ed.childNodes, ix[0], ix[1] + 1).filter(function(n){ return n.nodeType === 1; });
}
function inLi(){
  var s = window.getSelection(); if (!s.rangeCount) return false;
  var n = s.anchorNode; while (n && n !== ed){ if (n.nodeName === "LI") return true; n = n.parentNode; }
  return false;
}
function indent(dir){
  restore();
  if (inLi()){ document.execCommand(dir > 0 ? "indent" : "outdent"); afterChange(); return; }
  ensureBlock();
  topBlocks().forEach(function(b){
    var cur = parseInt(b.style.marginLeft, 10) || 0;
    var nv = Math.max(0, Math.min(300, cur + dir * 30));
    if (nv) b.style.marginLeft = nv + "px"; else b.style.removeProperty("margin-left");
    if (!b.getAttribute("style")) b.removeAttribute("style");
  });
  afterChange();
}
function setBlock(tag){
  restore(); ensureBlock();
  document.execCommand("formatBlock", false, "<" + tag + ">");
  afterChange();
}
function clearFormatting(){
  restore();
  var s = window.getSelection(); if (!s.rangeCount) return;
  ensureBlock();
  var r = s.getRangeAt(0);
  if (r.collapsed){
    var b0 = topOf(r.startContainer);
    if (b0){ r = document.createRange(); r.selectNodeContents(b0); s.removeAllRanges(); s.addRange(r); }
  }
  var ix = topBlockRange();
  document.execCommand("styleWithCSS", false, false);
  document.execCommand("removeFormat");
  document.execCommand("unlink");
  r = s.getRangeAt(0);
  Array.prototype.slice.call(ed.querySelectorAll("span,font,b,i,u,s,strike,strong,em,a")).forEach(function(el){
    if (el.classList.contains("cb")) return;
    if (r.intersectsNode(el)) unwrap(el);
  });
  var kids = Array.prototype.slice.call(ed.childNodes);
  if (ix.length){
    for (var i = ix[0]; i <= ix[1]; i++){
      var k = kids[i]; if (!k || k.nodeType !== 1) continue;
      Array.prototype.forEach.call(k.querySelectorAll("li,div,p,ul,ol"), function(e){ e.removeAttribute("style"); e.removeAttribute("align"); });
      k.removeAttribute("style"); k.removeAttribute("align");
      if (/^H[1-6]$/.test(k.nodeName)){
        var d = document.createElement("div");
        while (k.firstChild) d.appendChild(k.firstChild);
        k.replaceWith(d);
      }
    }
    kids = Array.prototype.slice.call(ed.childNodes);
    var f = kids[ix[0]], l = kids[ix[1]];
    if (f && l){ var nr = document.createRange(); nr.setStart(f, 0); nr.setEnd(l, l.childNodes.length); s.removeAllRanges(); s.addRange(nr); }
  }
  afterChange();
}

/* ---------------------------------------------------------------- font size */
function curPx(){
  var s = window.getSelection(), n = s.focusNode;
  if (n && n.nodeType === 3) n = n.parentNode;
  if (!n || !ed.contains(n)) n = ed;
  return parseFloat(getComputedStyle(n).fontSize) || 14;
}
function stepSize(dir){
  restore();
  var c = curPx(), t;
  if (dir > 0){ t = SIZES.filter(function(x){ return x > c + 0.5; })[0]; if (!t) t = SIZES[SIZES.length - 1]; }
  else { var smaller = SIZES.filter(function(x){ return x < c - 0.5; }); t = smaller.length ? smaller[smaller.length - 1] : SIZES[0]; }
  applyFontSize(t);
}
function applyFontSize(px){
  var s = window.getSelection(); if (!s.rangeCount) return;
  if (s.isCollapsed){
    var sp = document.createElement("span"); sp.style.fontSize = px + "px"; sp.textContent = "​";
    s.getRangeAt(0).insertNode(sp);
    var nr = document.createRange(); nr.setStart(sp.firstChild, 1); nr.collapse(true);
    s.removeAllRanges(); s.addRange(nr); saved = nr.cloneRange();
    afterChange(); return;
  }
  document.execCommand("styleWithCSS", false, false);
  document.execCommand("fontSize", false, "7");
  var made = [];
  Array.prototype.slice.call(ed.querySelectorAll('font[size="7"]')).forEach(function(f){
    var sp2 = document.createElement("span"); sp2.style.fontSize = px + "px";
    while (f.firstChild) sp2.appendChild(f.firstChild);
    f.replaceWith(sp2); made.push(sp2);
    Array.prototype.slice.call(sp2.querySelectorAll("[style]")).forEach(function(x){
      x.style.removeProperty("font-size");
      if (!x.getAttribute("style")){ x.removeAttribute("style"); if (x.nodeName === "SPAN") unwrap(x); }
    });
  });
  if (made.length){
    var r = document.createRange(); r.setStartBefore(made[0]); r.setEndAfter(made[made.length - 1]);
    s.removeAllRanges(); s.addRange(r); saved = r.cloneRange();
  }
  afterChange();
}

/* ---------------------------------------------------------------- colours */
function applyColor(kind, color){
  restore();
  if (kind === "fore"){
    document.execCommand("styleWithCSS", false, false);
    document.execCommand("foreColor", false, color || "#000000");
    $("btn-fore").querySelector("span").style.borderBottomColor = color || "#000000";
  } else {
    document.execCommand("styleWithCSS", false, true);
    document.execCommand("hiliteColor", false, color || "#ffffff");
    document.execCommand("styleWithCSS", false, false);
    if (!color){
      Array.prototype.slice.call(ed.querySelectorAll("[style*='background-color']")).forEach(function(el){
        if (/#fff(fff)?\b|rgb\(255,\s*255,\s*255\)/i.test(el.style.backgroundColor) || el.style.backgroundColor === "white"){
          el.style.removeProperty("background-color");
          if (!el.getAttribute("style")){ el.removeAttribute("style"); if (el.nodeName === "SPAN") unwrap(el); }
        }
      });
    } else $("btn-back").querySelector("span").style.borderBottomColor = color;
  }
  afterChange();
}
function openPalette(kind, btn){
  if (pal.classList.contains("show") && palKind === kind){ pal.classList.remove("show"); return; }
  palKind = kind; help.classList.remove("show");
  var html = '<div class="grid">' + COLORS.map(function(c){ return '<button type="button" class="sw" data-c="' + c + '" style="background:' + c + '" title="' + c + '"></button>'; }).join("") + "</div>" +
    '<div class="row"><button type="button" id="rn-palReset">' + (kind === "fore" ? "Black (reset)" : "No highlight") + '</button>' +
    '<label>Custom: <input type="color" id="rn-palCustom" value="#1a73e8"></label></div>';
  pal.innerHTML = html;
  var b = btn.getBoundingClientRect(), w = wrap.getBoundingClientRect();
  pal.style.left = Math.max(4, Math.min(b.left - w.left, w.width - 220)) + "px";
  pal.style.top = (b.bottom - w.top + 2) + "px";
  pal.classList.add("show");
}
pal.addEventListener("mousedown", function(e){ if (e.target.tagName !== "INPUT") e.preventDefault(); });
pal.addEventListener("click", function(e){
  var t = e.target;
  if (t.classList.contains("sw")){ applyColor(palKind, t.getAttribute("data-c")); pal.classList.remove("show"); }
  else if (t.id === "rn-palReset"){ applyColor(palKind, null); pal.classList.remove("show"); }
});
pal.addEventListener("input", function(e){ if (e.target.id === "rn-palCustom") applyColor(palKind, e.target.value); });
document.addEventListener("mousedown", function(e){
  if (!pal.contains(e.target) && !e.target.closest("#rn-btn-fore,#rn-btn-back")) pal.classList.remove("show");
  if (!help.contains(e.target) && !e.target.closest("#rn-btn-help")) help.classList.remove("show");
});

/* ---------------------------------------------------------------- links (Ctrl+K) */
function openLink(){
  restore();
  var s = window.getSelection();
  linkRange = s.rangeCount ? s.getRangeAt(0).cloneRange() : null;
  var href = "", n = s.anchorNode;
  while (n && n !== ed){ if (n.nodeName === "A"){ href = n.getAttribute("href") || ""; break; } n = n.parentNode; }
  linkErr.textContent = "";
  linkbar.classList.add("show");
  linkInput.value = href;
  linkInput.focus(); linkInput.select();
  sizeToContent();
}
function closeLink(){ linkbar.classList.remove("show"); linkErr.textContent = ""; sizeToContent(); if (linkRange){ saved = linkRange; } restore(); }
function applyLink(){
  var url = linkInput.value.trim();
  if (!url){ closeLink(); return; }
  if (!/^(https?:|mailto:)/i.test(url)){
    if (/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(url)) url = "mailto:" + url;
    else if (/^[a-z][a-z0-9+.-]*:/i.test(url)){ linkErr.textContent = "Only http, https and mailto links are allowed."; return; }
    else url = "https://" + url.replace(/^\/+/, "");
  }
  saved = linkRange; restore();
  var s = window.getSelection();
  if (s.isCollapsed) document.execCommand("insertHTML", false, '<a href="' + escAttr(url) + '">' + escHtml(url.replace(/^mailto:/, "")) + "</a>&nbsp;");
  else document.execCommand("createLink", false, url);
  linkbar.classList.remove("show"); linkErr.textContent = "";
  afterChange();
}
$("linkOk").addEventListener("click", applyLink);
$("linkNo").addEventListener("click", closeLink);
linkInput.addEventListener("keydown", function(e){
  if (e.key === "Enter"){ e.preventDefault(); applyLink(); }
  else if (e.key === "Escape"){ e.preventDefault(); closeLink(); }
});

/* ---------------------------------------------------------------- tick boxes */
function insertCheckbox(){
  restore(); ensureBlock();
  var sel = window.getSelection(); if (!sel.rangeCount) return;
  var r = sel.getRangeAt(0); r.deleteContents();
  var span = document.createElement("span"); span.className = "cb"; span.contentEditable = "false"; span.textContent = BOX_OFF;
  var tail = document.createTextNode("\u00a0");
  r.insertNode(tail); r.insertNode(span);
  var nr = document.createRange(); nr.setStart(tail, 1); nr.collapse(true);
  sel.removeAllRanges(); sel.addRange(nr); saved = nr.cloneRange();
  afterChange();
}
ed.addEventListener("click", function(e){
  var cb = e.target.closest && e.target.closest(".cb");
  if (cb){ cb.textContent = cb.textContent === BOX_OFF ? BOX_ON : BOX_OFF; scheduleEmit(); }
});

/* ---------------------------------------------------------------- paste: keep simple formatting only */
function cleanPaste(html){
  var doc = new DOMParser().parseFromString(html, "text/html");
  var OK = {B:1,STRONG:1,I:1,EM:1,U:1,S:1,STRIKE:1,UL:1,OL:1,LI:1,BR:1,P:1,DIV:1,H1:1,H2:1,H3:1,A:1,SPAN:1,FONT:1};
  function style(el){
    var st = el.style, out = [];
    if (!st) return "";
    if (st.color) out.push("color:" + st.color);
    if (st.backgroundColor && st.backgroundColor !== "transparent") out.push("background-color:" + st.backgroundColor);
    if (st.fontWeight === "bold" || parseInt(st.fontWeight, 10) >= 600) out.push("font-weight:bold");
    if (st.fontStyle === "italic") out.push("font-style:italic");
    var td = st.textDecorationLine || st.textDecoration || "";
    if (/underline/.test(td)) out.push("text-decoration:underline"); else if (/line-through/.test(td)) out.push("text-decoration:line-through");
    if (/^\d+(\.\d+)?px$/.test(st.fontSize)) out.push("font-size:" + st.fontSize);
    if (/^(left|center|right|justify)$/.test(st.textAlign)) out.push("text-align:" + st.textAlign);
    return out.join(";");
  }
  function walk(n){
    if (n.nodeType === 3) return escHtml(n.nodeValue);
    if (n.nodeType !== 1) return "";
    var t = n.nodeName;
    if (t === "SCRIPT" || t === "STYLE" || t === "META" || t === "TITLE" || t === "HEAD") return "";
    var inner = ""; Array.prototype.forEach.call(n.childNodes, function(c){ inner += walk(c); });
    if (!OK[t]) return inner;
    if (t === "BR") return "<br>";
    var st = style(n), tag = t.toLowerCase();
    if (t === "B" && n.style && n.style.fontWeight === "normal") return inner;      /* Google Docs wrapper */
    if (t === "A"){
      var h = n.getAttribute("href") || "";
      return /^(https?:|mailto:)/i.test(h) ? '<a href="' + escAttr(h) + '">' + inner + "</a>" : inner;
    }
    if (t === "SPAN" || t === "FONT") return st ? '<span style="' + st + '">' + inner + "</span>" : inner;
    return "<" + tag + (st ? ' style="' + st + '"' : "") + ">" + inner + "</" + tag + ">";
  }
  return walk(doc.body);
}
ed.addEventListener("paste", function(e){
  e.preventDefault();
  var cd = e.clipboardData || window.clipboardData; if (!cd) return;
  var html = cd.getData("text/html"), txt = cd.getData("text/plain");
  if (html) document.execCommand("insertHTML", false, cleanPaste(html));
  else if (txt) document.execCommand("insertText", false, txt);
  afterChange();
});

/* ---------------------------------------------------------------- keyboard shortcuts */
function is(e, code, keys){ return e.code === code || (keys && keys.indexOf(e.key) >= 0); }
ed.addEventListener("keydown", function(e){
  var mod = e.ctrlKey || e.metaKey, sh = e.shiftKey, alt = e.altKey, handled = true;
  if (mod && !sh && !alt){
    if (e.code === "KeyB") exec("bold");
    else if (e.code === "KeyI") exec("italic");
    else if (e.code === "KeyU") exec("underline");
    else if (e.code === "KeyK") openLink();
    else if (is(e, "BracketRight", ["]"])) indent(1);
    else if (is(e, "BracketLeft", ["["])) indent(-1);
    else if (is(e, "Backslash", ["\\"])) clearFormatting();
    else handled = false;
  } else if (mod && sh && !alt){
    if (is(e, "Digit8", ["*"])) exec("insertUnorderedList");
    else if (is(e, "Digit7", ["&"])) exec("insertOrderedList");
    else if (is(e, "Period", [">"])) stepSize(1);
    else if (is(e, "Comma", ["<"])) stepSize(-1);
    else if (e.code === "KeyL") exec("justifyLeft");
    else if (e.code === "KeyE") exec("justifyCenter");
    else if (e.code === "KeyR") exec("justifyRight");
    else handled = false;
  } else if (alt && sh && !mod){
    if (is(e, "Digit5", ["%"])) exec("strikeThrough"); else handled = false;
  } else handled = false;
  if (handled){ e.preventDefault(); e.stopPropagation(); }
});
ed.addEventListener("input", function(){ ensureNotEmpty(); updateEmpty(); scheduleEmit(); updateState(); });
if (source.form) source.form.addEventListener("submit", emit, true);

/* ---------------------------------------------------------------- toolbar */
function updateState(){
  try {
    if (!selInEditor()) return;
    Array.prototype.forEach.call(toolbar.querySelectorAll("[data-state]"), function(b){
      b.classList.toggle("on", !!document.queryCommandState(b.getAttribute("data-state")));
    });
    var v = (document.queryCommandValue("formatBlock") || "").toLowerCase().replace(/[<>]/g, "");
    $("blk").value = /^h[1-3]$/.test(v) ? v : "div";
  } catch (err) {}
}
var BUTTONS = [
  {sel: true},
  {sep: 1},
  {id: "size-down", label: "A−", title: "Smaller text (Ctrl+Shift+,)", act: function(){ stepSize(-1); }},
  {id: "size-up", label: "A+", title: "Bigger text (Ctrl+Shift+.)", act: function(){ stepSize(1); }},
  {sep: 1},
  {id: "bold", label: "<b>B</b>", title: "Bold (Ctrl+B)", state: "bold", act: function(){ exec("bold"); }},
  {id: "italic", label: "<i>I</i>", title: "Italic (Ctrl+I)", state: "italic", act: function(){ exec("italic"); }},
  {id: "underline", label: "<u>U</u>", title: "Underline (Ctrl+U)", state: "underline", act: function(){ exec("underline"); }},
  {id: "strike", label: "<s>S</s>", title: "Strikethrough (Alt+Shift+5)", state: "strikeThrough", act: function(){ exec("strikeThrough"); }},
  {sep: 1},
  {id: "btn-fore", label: "<span>A</span>", title: "Text colour", act: function(b){ openPalette("fore", b); }},
  {id: "btn-back", label: "<span>H</span>", title: "Highlight colour", act: function(b){ openPalette("back", b); }},
  {sep: 1},
  {id: "ul", label: "&bull;&equiv;", title: "Bulleted list (Ctrl+Shift+8)", state: "insertUnorderedList", act: function(){ exec("insertUnorderedList"); }},
  {id: "ol", label: "1.&equiv;", title: "Numbered list (Ctrl+Shift+7)", state: "insertOrderedList", act: function(){ exec("insertOrderedList"); }},
  {id: "outdent", label: "&#8676;", title: "Indent less (Ctrl+[)", act: function(){ indent(-1); }},
  {id: "indent", label: "&#8677;", title: "Indent more (Ctrl+])", act: function(){ indent(1); }},
  {sep: 1},
  {id: "al", label: "L", title: "Align left (Ctrl+Shift+L)", state: "justifyLeft", act: function(){ exec("justifyLeft"); }},
  {id: "ac", label: "C", title: "Align centre (Ctrl+Shift+E)", state: "justifyCenter", act: function(){ exec("justifyCenter"); }},
  {id: "ar", label: "R", title: "Align right (Ctrl+Shift+R)", state: "justifyRight", act: function(){ exec("justifyRight"); }},
  {sep: 1},
  {id: "link", label: "Link", title: "Insert link (Ctrl+K)", act: function(){ openLink(); }},
  {id: "unlink", label: "Unlink", title: "Remove link", act: function(){ exec("unlink"); }},
  {id: "cb", label: "☐", title: "Tick box (click a box in the text to tick it)", act: function(){ insertCheckbox(); }},
  {id: "clear", label: "Clear", title: "Clear all formatting (Ctrl+\\)", act: function(){ clearFormatting(); }},
  {id: "btn-help", label: "⌨", title: "Keyboard shortcuts", act: function(b){ pal.classList.remove("show"); help.classList.toggle("show"); }}
];
BUTTONS.forEach(function(d){
  if (d.sep){ var s = document.createElement("span"); s.className = "sep"; toolbar.appendChild(s); return; }
  if (d.sel){
    var sel = document.createElement("select"); sel.id = "rn-blk"; sel.title = "Paragraph style";
    [["div","Normal"],["h1","Heading 1"],["h2","Heading 2"],["h3","Heading 3"]].forEach(function(o){
      var op = document.createElement("option"); op.value = o[0]; op.textContent = o[1]; sel.appendChild(op);
    });
    sel.addEventListener("change", function(){ setBlock(sel.value); });
    toolbar.appendChild(sel); return;
  }
  var b = document.createElement("button"); b.type = "button"; b.id = "rn-" + d.id; b.innerHTML = d.label; b.title = d.title;
  if (d.state) b.setAttribute("data-state", d.state);
  b.addEventListener("click", function(){ d.act(b); });
  toolbar.appendChild(b);
});
toolbar.addEventListener("mousedown", function(e){ if (e.target.tagName !== "SELECT" && e.target.tagName !== "OPTION") e.preventDefault(); });
help.innerHTML = [
  ["Bold","Ctrl + B"],["Italic","Ctrl + I"],["Underline","Ctrl + U"],["Insert link","Ctrl + K"],
  ["Bulleted list","Ctrl + Shift + 8"],["Numbered list","Ctrl + Shift + 7"],["Indent more","Ctrl + ]"],["Indent less","Ctrl + ["],
  ["Clear formatting","Ctrl + \\"],["Strikethrough","Alt + Shift + 5"],["Bigger text","Ctrl + Shift + ."],["Smaller text","Ctrl + Shift + ,"],
  ["Align left","Ctrl + Shift + L"],["Align centre","Ctrl + Shift + E"],["Align right","Ctrl + Shift + R"]
].map(function(x){ return "<div><b>" + x[0] + "</b>" + x[1] + "</div>"; }).join("");

/* ---------------------------------------------------------------- start */
function sizeToContent(){ /* the box has its own height; it can be dragged taller */ }
try { document.execCommand("defaultParagraphSeparator", false, "div"); } catch (err) {}
var holder = source.getAttribute("data-shown");
var shown = holder && document.getElementById(holder);
setContent(shown ? shown.innerHTML : source.value);
if (source.getAttribute("data-placeholder")) ed.style.setProperty("--ph", '"' + source.getAttribute("data-placeholder").replace(/["\\\n]/g, " ") + '"');
source.classList.add("rn-source");
/* on a small screen the help box can cover its own button: a tap on the box, or Escape, closes it */
help.addEventListener("click", function(){ help.classList.remove("show"); });
document.addEventListener("keydown", function(e){ if (e.key === "Escape"){ help.classList.remove("show"); pal.classList.remove("show"); } });
var label = document.querySelector("label[for='" + source.id + "']");
if (label){
  label.id = label.id || source.id + "-label";
  ed.setAttribute("aria-labelledby", label.id);
  label.addEventListener("click", function(e){ e.preventDefault(); ed.focus(); });
}
})();
