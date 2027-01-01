(function () {
  "use strict";
  var links = Array.prototype.slice.call(document.querySelectorAll(".docs-side .toc a[href^='#']"));
  if (!links.length) return;
  var byId = {};
  links.forEach(function (a) {
    var id = decodeURIComponent(a.getAttribute("href").slice(1));
    byId[id] = a;
  });
  var headings = Array.prototype.slice.call(document.querySelectorAll(".markdown-body h2[id], .markdown-body h3[id]"));
  if (!headings.length) return;

  function setCurrent(id) {
    links.forEach(function (a) { a.classList.remove("current"); a.removeAttribute("aria-current"); });
    var a = byId[id];
    if (a) { a.classList.add("current"); a.setAttribute("aria-current", "location"); }
  }

  var visible = {};
  var observer = new IntersectionObserver(function (entries) {
    entries.forEach(function (entry) {
      visible[entry.target.id] = entry.isIntersecting;
    });
    for (var i = 0; i < headings.length; i++) {
      if (visible[headings[i].id]) { setCurrent(headings[i].id); return; }
    }
  }, { rootMargin: "-80px 0px -70% 0px", threshold: 0 });
  headings.forEach(function (h) { observer.observe(h); });

  document.addEventListener("click", function (ev) {
    var a = ev.target.closest && ev.target.closest(".docs-side .toc a[href^='#']");
    if (a) setCurrent(decodeURIComponent(a.getAttribute("href").slice(1)));
  });
})();
