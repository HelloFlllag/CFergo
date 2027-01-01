(function () {
  "use strict";

  var SELECTOR = ".shot img, .shot-frame img, .markdown-body img, .gallery img";
  var imgs = Array.prototype.slice.call(document.querySelectorAll(SELECTOR));
  if (!imgs.length) return;

  var overlay = null;
  var overlayImg = null;
  var lastFocus = null;

  function build() {
    overlay = document.createElement("div");
    overlay.className = "lightbox";
    overlay.setAttribute("role", "dialog");
    overlay.setAttribute("aria-modal", "true");
    overlay.setAttribute("aria-label", "图片预览");
    overlay.innerHTML = '<button class="lightbox-close" type="button" aria-label="关闭预览">×</button>' +
      '<img class="lightbox-img" alt="">';
    document.body.appendChild(overlay);
    overlayImg = overlay.querySelector(".lightbox-img");

    overlay.addEventListener("click", function (ev) {
      if (ev.target === overlayImg) {
        overlay.classList.toggle("zoomed");
        return;
      }
      close();
    });
  }

  function open(src, alt) {
    if (!overlay) build();
    overlayImg.src = src;
    overlayImg.alt = alt || "";
    overlay.classList.remove("zoomed");
    overlay.classList.add("open");
    document.body.classList.add("lightbox-open");
    lastFocus = document.activeElement;
    overlay.querySelector(".lightbox-close").focus();
  }

  function close() {
    if (!overlay) return;
    overlay.classList.remove("open", "zoomed");
    document.body.classList.remove("lightbox-open");
    if (lastFocus && lastFocus.focus) lastFocus.focus();
  }

  document.addEventListener("keydown", function (ev) {
    if (ev.key === "Escape" && overlay && overlay.classList.contains("open")) close();
  });

  imgs.forEach(function (img) {
    img.classList.add("zoomable");
    img.setAttribute("role", "button");
    img.setAttribute("tabindex", "0");
    if (!img.getAttribute("aria-label")) {
      img.setAttribute("aria-label", (img.alt ? img.alt + "，" : "") + "点击放大查看");
    }
    img.addEventListener("click", function () {
      open(img.currentSrc || img.src, img.alt);
    });
    img.addEventListener("keydown", function (ev) {
      if (ev.key === "Enter" || ev.key === " ") {
        ev.preventDefault();
        open(img.currentSrc || img.src, img.alt);
      }
    });
  });
})();
