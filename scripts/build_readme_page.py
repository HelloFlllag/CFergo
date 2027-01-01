# -*- coding: utf-8 -*-
"""Build the bots.lvlv.asia README docs page from README.md.

Usage: python scripts/_build_readme_page.py
Outputs: site/readme/index.html, site/readme/readme.css, site/readme/readme.js
Also copies the 4 missing screenshots into site/assets/.
"""
import re
import shutil
from pathlib import Path

import markdown

ROOT = Path(__file__).resolve().parents[1]
SITE = ROOT / "site"
DOCS = SITE / "readme"
README = ROOT / "README.md"

HEADER = """<header class="site-header">
  <div class="container header-inner">
    <a class="brand" href="../" aria-label="CFergo 首页">
      <img src="../assets/icon.svg" width="32" height="32" alt="">
      <span>CFergo</span>
    </a>
    <nav class="nav" aria-label="主导航">
      <a href="../#features">功能</a>
      <a href="../#screenshots">截图</a>
      <a href="../#mcp">MCP</a>
      <a href="../#docker">Docker</a>
      <a href="../#download">下载</a>
      <a href="./" aria-current="page" class="active">详细文档</a>
      <a href="../timeline/">时间线</a>
    </nav>
    <div class="header-actions">
      <button class="icon-btn" id="theme-toggle" type="button" aria-label="切换主题" title="切换主题">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/></svg>
      </button>
      <a class="icon-btn" href="https://github.com/HelloFlllag/CFergo" target="_blank" rel="noopener" aria-label="GitHub 仓库" title="GitHub 仓库">
        <svg viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d="M12 2a10 10 0 0 0-3.16 19.49c.5.09.68-.22.68-.48v-1.7c-2.78.6-3.37-1.34-3.37-1.34-.45-1.16-1.11-1.47-1.11-1.47-.91-.62.07-.61.07-.61 1 .07 1.53 1.03 1.53 1.03.9 1.53 2.34 1.09 2.91.83.09-.65.35-1.09.63-1.34-2.22-.25-4.56-1.11-4.56-4.95 0-1.09.39-1.98 1.03-2.68-.1-.25-.45-1.27.1-2.65 0 0 .84-.27 2.75 1.02a9.6 9.6 0 0 1 5 0c1.91-1.29 2.75-1.02 2.75-1.02.55 1.38.2 2.4.1 2.65.64.7 1.03 1.59 1.03 2.68 0 3.85-2.34 4.7-4.57 4.95.36.31.68.92.68 1.85v2.74c0 .27.18.58.69.48A10 10 0 0 0 12 2z"/></svg>
      </a>
    </div>
  </div>
</header>"""

FOOTER = """<footer class="site-footer">
  <div class="container footer-inner">
    <p><strong>CFergo</strong> · CTF 编解码 / 密码学工具箱</p>
    <p class="footer-links">
      <a href="../">项目主页</a>
      <a href="../timeline/">时间线</a>
      <a href="../sitemap/">站点地图</a>
      <a href="https://github.com/HelloFlllag/CFergo" target="_blank" rel="noopener">GitHub</a>
      <a href="https://github.com/HelloFlllag/CFergo/issues" target="_blank" rel="noopener">Issues</a>
      <a href="https://github.com/HelloFlllag/CFergo/releases" target="_blank" rel="noopener">Releases</a>
    </p>
    <p class="footer-note">Apache License 2.0 · 仅用于 CTF 竞赛、授权安全测试与教学研究</p>
  </div>
</footer>"""

PAGE = """<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>CFergo 详细文档（README）· CTF 编解码 / 密码学工具箱</title>
<meta name="description" content="CFergo 详细文档：65 个工具的功能概览与清单、密码学 / Web 安全 / Misc 工具明细、工具风险分级、环境要求、安装与运行、Docker 与 Web 管理后台、MCP 服务（17 工具组 / 291 op）、目录结构、配置与已知限制。">
<meta name="msvalidate.01" content="F7CA22EB1F8858D477DB4A4266AC983A">
<meta name="robots" content="index, follow, max-image-preview:large">
<meta name="keywords" content="CFergo, 详细文档, README, CTF 工具箱, 密码学工具, Web 信息收集, MCP 服务, Docker, Web 管理后台">
<meta name="author" content="HelloFlllag">
<link rel="canonical" href="https://bots.lvlv.asia/readme/">
<meta name="theme-color" content="#f2f2f7" media="(prefers-color-scheme: light)">
<meta name="theme-color" content="#000000" media="(prefers-color-scheme: dark)">
<meta property="og:type" content="article">
<meta property="og:locale" content="zh_CN">
<meta property="og:site_name" content="CFergo">
<meta property="og:title" content="CFergo 详细文档（README）">
<meta property="og:description" content="65 个工具的完整清单与说明、MCP 服务（17 工具组 / 291 op）、Docker Web 管理后台、安装与运行、配置与已知限制。">
<meta property="og:url" content="https://bots.lvlv.asia/readme/">
<meta property="og:image" content="https://bots.lvlv.asia/assets/home-dark.png">
<link rel="icon" type="image/svg+xml" href="../assets/icon.svg?v=20270101d">
<link rel="icon" href="../assets/favicon.ico?v=20270101d" sizes="any">
<link rel="apple-touch-icon" href="../assets/apple-touch-icon.png">
<script src="../assets/theme.js"></script>
<link rel="stylesheet" href="../styles.css?v=20270101g">
<link rel="stylesheet" href="readme.css?v=20270101e">
</head>
<body class="docs-body">
<a class="skip-link" href="#main">跳到主要内容</a>
{header}
<div class="docs">
  <aside class="docs-side" aria-label="文档目录">
    <p class="docs-side-title">文档目录</p>
    {toc}
  </aside>
  <main id="main" class="docs-main">
    <article class="markdown-body">
{body}
    </article>
  </main>
</div>
<section class="comments docs-comments" id="comments" aria-labelledby="comments-title">
  <header class="comments-head">
    <h2 id="comments-title">评论</h2>
    <p class="comments-sub">欢迎交流想法、反馈问题或分享使用体验。</p>
  </header>
  <div id="tcomment"></div>
</section>
{footer}
<script src="../app.js?v=20270101b"></script>
<script src="../assets/twikoo.min.js"></script>
<script src="../assets/comments.js"></script>
<script src="../assets/lightbox.js?v=20270101f"></script>
<script src="../assets/live2d-init.js?v=20270101g"></script>
<script src="readme.js?v=20270101c"></script>
</body>
</html>
"""

CSS = """:root {
  --docs-side-w: clamp(220px, 17vw, 300px);
}

.docs-body { background-color: transparent; }

.docs-comments {
  width: 100%;
  margin: 8px 0 56px;
  padding: 0 clamp(16px, 2.5vw, 40px);
  box-sizing: border-box;
}

.nav a.active {
  color: var(--accent-text);
  background: var(--fill-2);
  font-weight: 600;
}

.docs {
  display: grid;
  grid-template-columns: var(--docs-side-w) minmax(0, 1fr);
  gap: clamp(20px, 3vw, 40px);
  align-items: start;
  width: 100%;
  padding: clamp(24px, 3vw, 40px) clamp(16px, 2.5vw, 40px) clamp(48px, 6vw, 80px);
  box-sizing: border-box;
}

/* ---------- 左侧目录 ---------- */
.docs-side {
  position: sticky;
  top: 80px;
  max-height: calc(100vh - 104px);
  overflow-y: auto;
  padding: 16px 14px;
  background: var(--bg-cell);
  border: 1px solid var(--separator);
  border-radius: var(--radius-md);
  font-size: 0.875rem;
  scrollbar-width: thin;
}
.docs-side-title {
  margin: 0 0 8px;
  padding: 0 8px;
  color: var(--label-3);
  font-size: 0.75rem;
  font-weight: 700;
  letter-spacing: 0.06em;
  text-transform: uppercase;
}
.docs-side .toc { padding: 0; margin: 0; }
.docs-side .toc > ul { list-style: none; margin: 0; padding: 0; }
.docs-side .toc ul { list-style: none; margin: 0; padding-left: 12px; }
.docs-side .toc li { margin: 1px 0; }
.docs-side .toc a {
  display: block;
  padding: 6px 8px;
  border-radius: 8px;
  color: var(--label-2);
  line-height: 1.35;
  word-break: break-word;
}
.docs-side .toc a:hover { color: var(--label); background: var(--fill-2); text-decoration: none; }
.docs-side .toc a.current { color: var(--accent-text); background: var(--fill-2); font-weight: 600; }
.docs-side .toc > ul > li > a { color: var(--label); font-weight: 600; }

/* ---------- 正文 ---------- */
.docs-main { min-width: 0; }
.markdown-body {
  background: var(--bg-cell);
  border: 1px solid var(--separator);
  border-radius: var(--radius-lg);
  padding: clamp(20px, 3vw, 44px);
  color: var(--label);
  font-size: 0.9688rem;
  line-height: 1.72;
  overflow-wrap: break-word;
}
.markdown-body > :first-child { margin-top: 0; }
.markdown-body h1 {
  font-size: clamp(1.75rem, 3.2vw, 2.25rem);
  line-height: 1.2;
  margin: 0 0 18px;
  padding-bottom: 14px;
  border-bottom: 1px solid var(--separator);
}
.markdown-body h2 {
  font-size: clamp(1.4rem, 2.6vw, 1.75rem);
  line-height: 1.25;
  margin: 40px 0 14px;
  padding-top: 8px;
  scroll-margin-top: 84px;
}
.markdown-body h3 {
  font-size: 1.1875rem;
  line-height: 1.35;
  margin: 28px 0 10px;
  scroll-margin-top: 84px;
}
.markdown-body h4 {
  font-size: 1.0625rem;
  margin: 22px 0 8px;
  scroll-margin-top: 84px;
}
.markdown-body p { margin: 12px 0; }
.markdown-body a { color: var(--accent-text); }
.markdown-body strong { font-weight: 700; color: var(--label); }
.markdown-body blockquote {
  margin: 16px 0;
  padding: 10px 16px;
  border-left: 3px solid var(--accent);
  background: var(--fill-2);
  border-radius: 0 var(--radius-sm) var(--radius-sm) 0;
  color: var(--label-2);
}
.markdown-body blockquote p { margin: 6px 0; }
.markdown-body ul, .markdown-body ol { margin: 12px 0; padding-left: 24px; }
.markdown-body li { margin: 6px 0; }
.markdown-body li > p { margin: 6px 0; }
.markdown-body hr { margin: 34px 0; border: 0; border-top: 1px solid var(--separator); }
.markdown-body img {
  max-width: 100%;
  height: auto;
  margin: 14px 0;
  border-radius: var(--radius-sm);
  border: 1px solid var(--separator);
  background: var(--bg-2);
}
.markdown-body table {
  display: block;
  width: 100%;
  max-width: 100%;
  overflow-x: auto;
  border-collapse: collapse;
  margin: 16px 0;
  font-size: 0.875rem;
  line-height: 1.55;
}
.markdown-body th, .markdown-body td {
  padding: 9px 12px;
  border: 1px solid var(--separator);
  text-align: left;
  vertical-align: top;
}
.markdown-body th { background: var(--bg-2); font-weight: 600; white-space: nowrap; }
.markdown-body tr:nth-child(even) td { background: color-mix(in srgb, var(--fill-2) 45%, transparent); }
.markdown-body code {
  font-family: var(--font-mono);
  font-size: 0.86em;
  background: var(--fill-2);
  padding: 2px 6px;
  border-radius: 6px;
  word-break: break-word;
}
.markdown-body pre {
  margin: 16px 0;
  padding: 16px 18px;
  overflow-x: auto;
  background: var(--code-bg);
  color: var(--code-ink);
  border-radius: var(--radius-md);
  line-height: 1.6;
  font-size: 0.86rem;
}
.markdown-body pre code {
  background: transparent;
  padding: 0;
  color: inherit;
  word-break: normal;
  font-size: 1em;
}

/* 顶部返回条 */
.docs-back {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  min-height: 44px;
  margin-bottom: 4px;
  color: var(--label-2);
  font-size: 0.875rem;
}
.docs-back:hover { color: var(--label); text-decoration: none; }

@media (max-width: 900px) {
  .docs { grid-template-columns: 1fr; }
  .docs-side {
    position: static;
    max-height: none;
    padding: 12px 10px;
  }
  .docs-side .toc > ul { display: flex; flex-wrap: wrap; gap: 4px; }
  .docs-side .toc ul ul { display: none; }
  .docs-side .toc > ul > li > a { padding: 6px 10px; background: var(--fill-2); border-radius: 999px; }
  .markdown-body { border-radius: var(--radius-md); }
}
@media (max-width: 620px) {
  .markdown-body { font-size: 0.9375rem; padding: 16px; }
  .markdown-body th { white-space: normal; }
}
"""

JS = """(function () {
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
"""


def main():
    text = README.read_text(encoding="utf-8")
    # 站内页面：README 图片改为站点 assets 相对路径；docker/README.md 改为 GitHub 链接
    text = text.replace("](docs/screenshots/", "](../assets/")
    text = text.replace(
        "](docker/README.md)",
        "](https://github.com/HelloFlllag/CFergo/blob/main/docker/README.md)",
    )
    md = markdown.Markdown(
        extensions=["tables", "fenced_code", "toc", "attr_list", "sane_lists"],
        extension_configs={"toc": {"toc_depth": "2-3", "permalink": False}},
    )
    body = md.convert(text)
    toc = md.toc
    DOCS.mkdir(parents=True, exist_ok=True)
    (DOCS / "index.html").write_text(
        PAGE.format(header=HEADER, toc=toc, body=body, footer=FOOTER),
        encoding="utf-8", newline="\n",
    )
    (DOCS / "readme.css").write_text(CSS, encoding="utf-8", newline="\n")
    (DOCS / "readme.js").write_text(JS, encoding="utf-8", newline="\n")

    # 补齐站点缺失的 4 张截图
    for name in ("web-tools-light.png", "misc-tools-dark.png", "misc-tools-light.png", "webui-login.png"):
        src = ROOT / "docs" / "screenshots" / name
        dst = SITE / "assets" / name
        if src.exists() and not dst.exists():
            shutil.copy2(src, dst)
            print("copied asset:", name)
    # 校验所有图片引用都存在
    missing = []
    for m in re.finditer(r'<img[^>]+src="([^"]+)"', body):
        src = m.group(1)
        if src.startswith("../assets/"):
            if not (SITE / src[3:]).exists():
                missing.append(src)
    print("missing images:", missing)
    print("toc entries:", toc.count("<a href="), "body chars:", len(body))


if __name__ == "__main__":
    main()
