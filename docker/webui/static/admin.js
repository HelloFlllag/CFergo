// CFergo MCP 管理后台前端辅助：复制到剪贴板、删除确认、状态轮询
(function () {
  "use strict";

  function copyText(text, btn) {
    function done(ok) {
      if (!btn) return;
      var old = btn.textContent;
      btn.textContent = ok ? "已复制" : "复制失败";
      setTimeout(function () { btn.textContent = old; }, 1400);
    }
    if (navigator.clipboard && window.isSecureContext) {
      navigator.clipboard.writeText(text).then(function () { done(true); }, function () { fallback(text, done); });
    } else {
      fallback(text, done);
    }
  }

  function fallback(text, done) {
    try {
      var ta = document.createElement("textarea");
      ta.value = text;
      ta.style.position = "fixed";
      ta.style.opacity = "0";
      document.body.appendChild(ta);
      ta.select();
      var ok = document.execCommand("copy");
      document.body.removeChild(ta);
      done(ok);
    } catch (e) {
      done(false);
    }
  }

  document.addEventListener("click", function (ev) {
    var btn = ev.target.closest("[data-copy]");
    if (btn) {
      ev.preventDefault();
      copyText(btn.getAttribute("data-copy") || "", btn);
    }
  });

  document.addEventListener("submit", function (ev) {
    var form = ev.target;
    if (form && form.matches && form.matches("form[data-confirm]")) {
      if (!window.confirm(form.getAttribute("data-confirm") || "确定执行该操作？")) {
        ev.preventDefault();
      }
    }
  });

  // 概览页轮询 MCP 运行状态
  var statusEl = document.getElementById("mcp-status");
  if (statusEl) {
    setInterval(function () {
      fetch("/api/status", { credentials: "same-origin" })
        .then(function (r) { return r.ok ? r.json() : null; })
        .then(function (data) {
          if (!data || !data.mcp) return;
          var ready = !!data.mcp.ready;
          var running = !!data.mcp.running;
          statusEl.textContent = ready ? "运行中" : (running ? "启动中 / 未就绪" : "已停止");
          var dot = statusEl.parentNode && statusEl.parentNode.querySelector(".dot");
          if (dot) {
            dot.classList.remove("ok", "warn", "bad");
            dot.classList.add(ready ? "ok" : (running ? "warn" : "bad"));
          }
        })
        .catch(function () {});
    }, 5000);
  }
})();
