(function () {
  "use strict";

  function copyText(text) {
    if (navigator.clipboard && window.isSecureContext) {
      return navigator.clipboard.writeText(text);
    }
    return new Promise(function (resolve, reject) {
      try {
        var area = document.createElement("textarea");
        area.value = text;
        area.style.position = "fixed";
        area.style.opacity = "0";
        document.body.appendChild(area);
        area.select();
        var ok = document.execCommand("copy");
        document.body.removeChild(area);
        ok ? resolve() : reject(new Error("copy failed"));
      } catch (error) {
        reject(error);
      }
    });
  }

  document.addEventListener("click", function (event) {
    var button = event.target.closest("[data-copy]");
    if (!button) return;
    event.preventDefault();
    copyText(button.getAttribute("data-copy") || "").then(function () {
      var old = button.textContent;
      button.textContent = "已复制";
      window.setTimeout(function () { button.textContent = old; }, 1400);
    }).catch(function () {
      var old = button.textContent;
      button.textContent = "复制失败";
      window.setTimeout(function () { button.textContent = old; }, 1400);
    });
  });

  // 主题切换：跟随系统 -> 浅色 -> 深色 -> 跟随系统
  var themeBtn = document.getElementById("theme-toggle");
  var themeRoot = document.documentElement;
  var THEME_KEY = "cfergo-theme";
  var themeMode = "auto";
  try {
    var savedTheme = localStorage.getItem(THEME_KEY);
    if (savedTheme === "light" || savedTheme === "dark") themeMode = savedTheme;
  } catch (e) { /* ignore */ }

  function applyTheme(mode) {
    if (mode === "light" || mode === "dark") {
      themeRoot.setAttribute("data-theme", mode);
    } else {
      themeRoot.removeAttribute("data-theme");
    }
    try { localStorage.setItem(THEME_KEY, mode); } catch (e) { /* ignore */ }
    if (themeBtn) {
      var label = mode === "light" ? "浅色" : (mode === "dark" ? "深色" : "跟随系统");
      themeBtn.setAttribute("data-theme-mode", mode);
      themeBtn.setAttribute("aria-label", "切换主题（当前：" + label + "）");
      themeBtn.setAttribute("title", "主题：" + label + "（点击切换）");
    }
  }

  applyTheme(themeMode);
  if (themeBtn) {
    themeBtn.addEventListener("click", function () {
      var order = ["auto", "light", "dark"];
      themeMode = order[(order.indexOf(themeMode) + 1) % order.length];
      applyTheme(themeMode);
    });
  }
})();
