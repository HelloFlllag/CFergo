# -*- coding: utf-8 -*-
"""Build the bots.lvlv.asia timeline page from CHANGELOG.md.

Usage: python scripts/build_timeline_page.py
Outputs: site/timeline/index.html, site/timeline/timeline.css
"""
import html
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SITE = ROOT / "site"
OUT = SITE / "timeline"
CHANGELOG = ROOT / "CHANGELOG.md"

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
      <a href="../readme/">详细文档</a>
      <a href="./" aria-current="page" class="active">时间线</a>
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
      <a href="../readme/">详细文档</a>
      <a href="../sitemap/">站点地图</a>
      <a href="https://github.com/HelloFlllag/CFergo" target="_blank" rel="noopener">GitHub</a>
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
<title>CFergo 时间线 · 版本更新日志</title>
<meta name="description" content="CFergo 版本时间线：从 v1.0.0 初始版本、v1.0.1 工程化迭代、项目更名 CFergo 到 v1.1.0 Docker 容器与 Web 管理后台，以及正在开发中的 MCP 调用轨迹、记住我 30 天、自定义头像与详细文档页。">
<meta name="msvalidate.01" content="F7CA22EB1F8858D477DB4A4266AC983A">
<meta name="robots" content="index, follow, max-image-preview:large">
<meta name="keywords" content="CFergo, 时间线, 更新日志, CHANGELOG, 版本记录, CTF 工具箱">
<meta name="author" content="HelloFlllag">
<link rel="canonical" href="https://bots.lvlv.asia/timeline/">
<meta name="theme-color" content="#f2f2f7" media="(prefers-color-scheme: light)">
<meta name="theme-color" content="#000000" media="(prefers-color-scheme: dark)">
<meta property="og:type" content="article">
<meta property="og:locale" content="zh_CN">
<meta property="og:site_name" content="CFergo">
<meta property="og:title" content="CFergo 时间线 · 版本更新日志">
<meta property="og:description" content="CFergo 版本时间线：v1.0.0 → v1.0.1 → 项目更名 → v1.1.0 → 未发布。">
<meta property="og:url" content="https://bots.lvlv.asia/timeline/">
<link rel="icon" type="image/svg+xml" href="../assets/icon.svg?v=20270101d">
<link rel="icon" href="../assets/favicon.ico?v=20270101d" sizes="any">
<link rel="apple-touch-icon" href="../assets/apple-touch-icon.png">
<script src="../assets/theme.js"></script>
<link rel="stylesheet" href="../styles.css?v=20270101g">
<link rel="stylesheet" href="timeline.css?v=20270101e">
</head>
<body class="tl-body">
<a class="skip-link" href="#main">跳到主要内容</a>
{header}
<main id="main" class="container">
  <header class="tl-head">
    <p class="eyebrow">更新日志 · CHANGELOG</p>
    <h1>CFergo 时间线</h1>
    <p class="lead">从 v1.0.0 初始版本到 v1.1.0 Docker 容器与 Web 管理后台，再到正在开发中的 MCP 调用轨迹、记住我 30 天与自定义头像 —— 记录每一次版本演进。</p>
  </header>
  <ol class="tl-list">
{items}
  </ol>
</main>
<section class="comments container" id="comments" aria-labelledby="comments-title">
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
</body>
</html>
"""

CSS = """.tl-body { background-color: transparent; }
.nav a.active { color: var(--accent-text); background: var(--fill-2); font-weight: 600; }

.tl-head { padding: clamp(40px, 6vw, 72px) 0 28px; max-width: 760px; }
.tl-head .lead { margin-top: 14px; }

.tl-list {
  list-style: none;
  margin: 0;
  padding: 0 0 8px;
  position: relative;
}
.tl-list::before {
  content: "";
  position: absolute;
  left: 11px;
  top: 8px;
  bottom: 8px;
  width: 2px;
  background: var(--separator);
  border-radius: 2px;
}
.tl-item {
  position: relative;
  padding: 0 0 26px 40px;
}
.tl-dot {
  position: absolute;
  left: 0;
  top: 6px;
  width: 24px;
  height: 24px;
  border-radius: 50%;
  background: var(--bg-cell);
  border: 2px solid var(--separator);
  display: flex;
  align-items: center;
  justify-content: center;
}
.tl-dot::after {
  content: "";
  width: 10px;
  height: 10px;
  border-radius: 50%;
  background: var(--accent-fill);
}
.tl-item.current .tl-dot { border-color: var(--accent); box-shadow: 0 0 0 4px color-mix(in srgb, var(--accent) 18%, transparent); }
.tl-item.current .tl-dot::after { background: var(--orange); }

.tl-card {
  background: var(--bg-cell);
  border: 1px solid var(--separator);
  border-radius: var(--radius-lg);
  padding: clamp(18px, 2.6vw, 28px);
}
.tl-meta { display: flex; flex-wrap: wrap; align-items: center; gap: 10px; margin-bottom: 6px; }
.tl-ver {
  display: inline-flex;
  align-items: center;
  min-height: 26px;
  padding: 0 10px;
  border-radius: 999px;
  background: var(--fill-2);
  color: var(--accent-text);
  font-size: 0.8125rem;
  font-weight: 700;
  font-family: var(--font-mono);
}
.tl-item.current .tl-ver { background: color-mix(in srgb, var(--orange) 18%, transparent); color: var(--label); }
.tl-date { color: var(--label-2); font-size: 0.8125rem; }
.tl-card h2 { font-size: clamp(1.25rem, 2.2vw, 1.5rem); line-height: 1.3; margin: 0 0 10px; }
.tl-sec { margin-top: 14px; }
.tl-sec h3 {
  margin: 0 0 6px;
  font-size: 0.8125rem;
  font-weight: 700;
  letter-spacing: 0.06em;
  color: var(--label-3);
}
.tl-sec ul { margin: 0; padding-left: 20px; }
.tl-sec li { margin: 7px 0; color: var(--label-2); font-size: 0.9375rem; line-height: 1.65; }
.tl-sec li strong { color: var(--label); }
.tl-sec code {
  font-family: var(--font-mono);
  font-size: 0.86em;
  background: var(--fill-2);
  padding: 2px 6px;
  border-radius: 6px;
  word-break: break-word;
}
.tl-more { margin: 26px 0 8px; display: flex; flex-wrap: wrap; gap: 10px; }

@media (max-width: 620px) {
  .tl-item { padding-left: 32px; }
  .tl-list::before { left: 9px; }
  .tl-dot { width: 20px; height: 20px; }
  .tl-dot::after { width: 8px; height: 8px; }
  .tl-card { border-radius: var(--radius-md); padding: 16px; }
}
"""


def inline(text: str) -> str:
    """escape + `code` + **bold**"""
    out = html.escape(text)
    out = re.sub(r"`([^`]+)`", r"<code>\1</code>", out)
    out = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", out)
    return out


def parse_changelog(text: str):
    sections = []
    cur = None
    sub = None
    last_bullet = None
    for raw in text.splitlines():
        line = raw.rstrip()
        if line.startswith("## "):
            cur = {"heading": line[3:].strip(), "subs": [], "items": []}
            sections.append(cur)
            sub = None
            last_bullet = None
            continue
        if cur is None:
            continue
        if line.startswith("### "):
            sub = {"title": line[4:].strip(), "items": []}
            cur["subs"].append(sub)
            last_bullet = None
            continue
        if line.startswith("- "):
            item = line[2:].strip()
            target = sub["items"] if sub is not None else cur["items"]
            target.append(item)
            last_bullet = target
            continue
        if line.startswith("  ") and last_bullet:
            last_bullet[-1] += " " + line.strip()
            continue
    return sections


def split_heading(heading: str):
    m = re.match(r"^(v[\d.]+)\s*[—–-]\s*(\d{4}-\d{2}-\d{2})?\s*(.*)$", heading)
    if m:
        return m.group(1), m.group(2) or "", m.group(3).strip()
    if heading == "未发布":
        return "未发布", "", "开发中"
    return heading, "", ""


def main():
    sections = parse_changelog(CHANGELOG.read_text(encoding="utf-8"))
    parts = []
    for idx, sec in enumerate(sections):
        ver, date, title = split_heading(sec["heading"])
        is_current = sec["heading"] == "未发布"
        subs = []
        if sec["subs"]:
            for sub in sec["subs"]:
                lis = "".join(f"<li>{inline(x)}</li>" for x in sub["items"])
                subs.append(f'<section class="tl-sec"><h3>{html.escape(sub["title"])}</h3><ul>{lis}</ul></section>')
        elif sec["items"]:
            lis = "".join(f"<li>{inline(x)}</li>" for x in sec["items"])
            subs.append(f'<section class="tl-sec"><ul>{lis}</ul></section>')
        date_html = f'<time class="tl-date">{html.escape(date)}</time>' if date else ""
        parts.append(
            f'''    <li class="tl-item{" current" if is_current else ""}">
      <span class="tl-dot" aria-hidden="true"></span>
      <div class="tl-card">
        <div class="tl-meta"><span class="tl-ver">{html.escape(ver)}</span>{date_html}</div>
        <h2>{html.escape(title)}</h2>
        {"".join(subs)}
      </div>
    </li>'''
        )
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "index.html").write_text(PAGE.format(header=HEADER, items="\n".join(parts), footer=FOOTER),
                                    encoding="utf-8", newline="\n")
    (OUT / "timeline.css").write_text(CSS, encoding="utf-8", newline="\n")
    print("timeline sections:", len(sections), [s["heading"] for s in sections])


if __name__ == "__main__":
    main()
