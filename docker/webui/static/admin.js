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

  // 账号弹窗：点击头像打开居中的「自定义头像 + 修改密码」表单
  var accountModal = document.getElementById("account-modal");
  if (accountModal) {
    var openAccount = function () {
      accountModal.hidden = false;
      document.body.classList.add("modal-open");
      var first = accountModal.querySelector("input:not([type=hidden])");
      if (first) setTimeout(function () { first.focus(); }, 30);
    };
    var closeAccount = function () {
      accountModal.hidden = true;
      document.body.classList.remove("modal-open");
    };
    document.addEventListener("click", function (ev) {
      if (ev.target.closest && ev.target.closest("[data-account-open]")) {
        ev.preventDefault();
        openAccount();
        return;
      }
      if (ev.target.closest && ev.target.closest("[data-account-close]")) {
        ev.preventDefault();
        closeAccount();
        return;
      }
      if (ev.target === accountModal) closeAccount();
    });
    document.addEventListener("keydown", function (ev) {
      if (ev.key === "Escape" && !accountModal.hidden) closeAccount();
    });
    // 提交前把 next 设为当前页面，操作完成后回到原页面
    accountModal.querySelectorAll("form").forEach(function (form) {
      form.addEventListener("submit", function () {
        var nextInput = form.querySelector('input[name="next"]');
        if (nextInput) nextInput.value = location.pathname + location.search;
      });
    });

    // 头像：选择图片后裁剪为正方形并缩放为 256×256，转为 data URL 随表单提交
    var fileInput = document.getElementById("avatar-file");
    var dataInput = document.getElementById("avatar-data");
    var preview = document.getElementById("avatar-preview");
    var saveBtn = document.getElementById("avatar-save");
    if (fileInput && dataInput && preview && saveBtn) {
      fileInput.addEventListener("change", function () {
        var file = fileInput.files && fileInput.files[0];
        if (!file) return;
        if (!/^image\/(png|jpeg|webp|gif)$/.test(file.type)) {
          window.alert("请选择 PNG / JPG / WebP / GIF 图片");
          fileInput.value = "";
          return;
        }
        var reader = new FileReader();
        reader.onload = function () {
          var img = new Image();
          img.onload = function () {
            var size = 256;
            var canvas = document.createElement("canvas");
            canvas.width = size;
            canvas.height = size;
            var ctx = canvas.getContext("2d");
            var side = Math.min(img.width, img.height);
            var sx = (img.width - side) / 2;
            var sy = (img.height - side) / 2;
            ctx.drawImage(img, sx, sy, side, side, 0, 0, size, size);
            var dataUrl = "";
            try { dataUrl = canvas.toDataURL("image/png"); } catch (e) { dataUrl = ""; }
            if (!dataUrl || dataUrl.indexOf("data:image/png;base64,") !== 0) {
              window.alert("图片处理失败，请换一张图片");
              return;
            }
            dataInput.value = dataUrl;
            preview.innerHTML = "";
            var previewImg = document.createElement("img");
            previewImg.className = "avatar avatar-lg";
            previewImg.alt = "头像预览";
            previewImg.src = dataUrl;
            preview.appendChild(previewImg);
            saveBtn.disabled = false;
          };
          img.onerror = function () {
            window.alert("图片无法解析，请换一张图片");
            fileInput.value = "";
          };
          img.src = reader.result;
        };
        reader.readAsDataURL(file);
      });
    }
  }
})();
