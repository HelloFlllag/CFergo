(function () {
  "use strict";

  // 尊重系统「减少动态效果」偏好
  if (window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;

  var script = document.currentScript;
  if (!script) {
    var scripts = document.getElementsByTagName("script");
    script = scripts[scripts.length - 1];
  }
  var base = (script && script.src ? script.src : "").replace(/live2d-init\.js(\?.*)?$/, "");
  if (!base) return;

  function boot() {
    if (!window.L2Dwidget || typeof window.L2Dwidget.init !== "function") return;
    window.L2Dwidget.init({
      model: {
        jsonPath: base + "live2d/koharu/koharu.model.json",
        scale: 1
      },
      display: {
        position: "right",
        width: 180,
        height: 300,
        hOffset: 0,
        vOffset: 0
      },
      mobile: { show: false, scale: 0.5 },
      react: { opacityDefault: 0.9, opacityOnHover: 0.6 },
      log: false
    });
  }

  if (window.L2Dwidget) {
    boot();
    return;
  }
  var tag = document.createElement("script");
  tag.src = base + "live2d/L2Dwidget.min.js";
  tag.async = true;
  tag.onload = boot;
  document.head.appendChild(tag);
})();
