(function () {
  "use strict";
  var el = document.getElementById("tcomment");
  if (!el) return;
  if (typeof window.twikoo === "undefined") {
    el.innerHTML = '<p class="comments-fallback">评论组件加载失败，请刷新页面重试。</p>';
    return;
  }
  window.twikoo.init({
    envId: "https://bots.lvlv.asia/twikoo",
    el: "#tcomment",
    lang: "zh-CN",
    path: location.pathname
  });
})();
