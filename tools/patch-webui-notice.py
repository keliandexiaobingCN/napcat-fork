#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
patch-webui-notice.py —— 往 WebUI 的 static/index.html 注入「更新说明」弹窗。

样式严格照搬 NapCat WebUI 自带的 HeroUI Modal（index-Bhl_Ql1g.js 里的 hi=to({slots})）：

  wrapper   fixed inset-0 z-50 flex justify-center overflow-x-auto
            items-end  ->  sm:items-center
  backdrop  bg-overlay/30 + backdrop-blur-md(12px) + backdrop-saturate-150
            （这是 HeroUI Modal 内置的 blur 变体，不是自造的）
  base      bg-content1（实心，卡片自身不再叠模糊）
            rounded-large = 14px
            shadow-small  = --heroui-box-shadow-small
            max-w-md = 28rem = 448px
            mx-1 my-1  ->  sm:mx-6 sm:my-16
  header    py-4 px-6 text-large font-semibold   (1.125rem / 1.75rem / 600)
  body      px-6 py-2 gap-3 flex-col
  footer    px-6 py-4 flex-row gap-2 justify-end
  close     absolute top-1 end-1 p-2 rounded-full text-foreground-500

动画（framer-motion qh 的等价实现）：
  enter   opacity 0->1  duration .4s  ease cubic-bezier(.36,.66,.4,1)
          transform: sm 以上 scale(1.03)->1（--scale-exit:103%）
                      sm 以下 translateY(80px)->0（--slide-exit:80px）
          transform duration .6s（原为 spring bounce:0）
  exit    上述两者反向，duration .3s

颜色全部走 WebUI 自己的 CSS 变量（浅/深色自动跟随 html.dark）：
  --heroui-content1 / --heroui-content1-foreground / --heroui-overlay
  --heroui-primary / --heroui-primary-foreground
  --heroui-radius-large / --heroui-radius-medium
  --heroui-font-size-large|medium|small / --heroui-line-height-large|medium|small
  --heroui-box-shadow-small

显示时机：**QQ 登录成功后**才弹。
  轮询 POST /api/QQLogin/GetQQLoginInfo（Authorization: Bearer <localStorage.token>），
  返回 online === true 时挂载；未登录一直不出现。
  调试：URL 带 ?ncnotice=1 立即弹（忽略已读与登录态）。

用法:
  python tools/patch-webui-notice.py <in.html> <out.html> \\
         --version 4.18.50 --title "标题" --line "条目" [--line ...]
"""

import argparse
import sys

ANCHOR = b"</body>"
NOTICE_REV = "5"

CSS = """
<style id="nc-notice-style">
#nc-notice-root{
  position:fixed;inset:0;z-index:2147483646;
  font-family:var(--font-family-base,"Quicksand","Nunito","Inter",-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,"PingFang SC","Microsoft YaHei",sans-serif);
  -webkit-font-smoothing:antialiased;-moz-osx-font-smoothing:grayscale;
  letter-spacing:.02em;
  color:hsl(var(--heroui-content1-foreground,201.82 24.44% 8.82%));
}

/* backdrop —— HeroUI Modal 的 blur 变体 */
#nc-notice-root .nc-backdrop{
  position:absolute;inset:0;
  background:hsl(var(--heroui-overlay,0 0% 0%) / .3);
  -webkit-backdrop-filter:blur(12px) saturate(1.5);
  backdrop-filter:blur(12px) saturate(1.5);
  opacity:0;
  transition:opacity .4s cubic-bezier(.36,.66,.4,1);
}

/* wrapper: items-end  ->  sm:items-center */
#nc-notice-root .nc-wrapper{
  position:absolute;inset:0;
  display:flex;justify-content:center;align-items:flex-end;
  overflow-x:auto;overflow-y:auto;
}
@media (min-width:640px){
  #nc-notice-root .nc-wrapper{align-items:center}
}

/* base */
#nc-notice-root .nc-base{
  position:relative;box-sizing:border-box;
  display:flex;flex-direction:column;
  width:100%;max-width:28rem;            /* max-w-md */
  margin:.25rem;                          /* mx-1 my-1 */
  border-radius:var(--heroui-radius-large,14px);
  background:hsl(var(--heroui-content1,0 0% 100%));
  box-shadow:var(--heroui-box-shadow-small,0 0 5px 0 rgb(0 0 0/.05),0 2px 10px 0 rgb(0 0 0/.2),inset 0 0 1px 0 rgb(255 255 255/.15));
  outline:none;
  opacity:0;transform:translateY(80px);   /* mobile: --slide-exit:80px */
  transition:opacity .4s cubic-bezier(.36,.66,.4,1),
             transform .6s cubic-bezier(.16,.84,.44,1);
  will-change:transform,opacity;
}
@media (min-width:640px){
  #nc-notice-root .nc-base{
    margin:4rem 1.5rem;                   /* sm:mx-6 sm:my-16 */
    transform:scale(1.03);                /* sm: --scale-exit:103% */
  }
}

/* enter */
#nc-notice-root.nc-in .nc-backdrop{opacity:1}
#nc-notice-root.nc-in .nc-base{opacity:1;transform:none}

/* exit */
#nc-notice-root.nc-out .nc-backdrop{opacity:0;transition-duration:.3s}
#nc-notice-root.nc-out .nc-base{opacity:0;transition:opacity .3s cubic-bezier(.36,.66,.4,1),transform .3s cubic-bezier(.36,.66,.4,1)}
@media (max-width:639.98px){
  #nc-notice-root.nc-out .nc-base{transform:translateY(80px)}
}
@media (min-width:640px){
  #nc-notice-root.nc-out .nc-base{transform:scale(1.03)}
}

/* header: py-4 px-6 text-large font-semibold */
#nc-notice-root .nc-header{
  flex:0 0 auto;
  padding:1rem 1.5rem;
  font-size:var(--heroui-font-size-large,1.125rem);
  line-height:var(--heroui-line-height-large,1.75rem);
  font-weight:600;
  padding-right:3.25rem;                  /* 给关闭按钮让位 */
}

/* body: px-6 py-2 gap-3 flex-col */
#nc-notice-root .nc-body{
  display:flex;flex-direction:column;flex:1 1 auto;
  gap:.75rem;padding:.5rem 1.5rem;
  font-size:var(--heroui-font-size-medium,1rem);
  line-height:var(--heroui-line-height-medium,1.5rem);
}
#nc-notice-root .nc-ver{
  font-size:var(--heroui-font-size-small,.875rem);
  line-height:var(--heroui-line-height-small,1.25rem);
  color:hsl(var(--heroui-content1-foreground,201.82 24.44% 8.82%) / .6);
  font-variant-numeric:tabular-nums;word-break:break-all;
}
#nc-notice-root .nc-line{margin:0}
#nc-notice-root .nc-hint{
  margin:0;
  font-size:var(--heroui-font-size-small,.875rem);
  line-height:var(--heroui-line-height-small,1.25rem);
  color:hsl(var(--heroui-content1-foreground,201.82 24.44% 8.82%) / .55);
}

/* footer: px-6 py-4 gap-2 justify-end */
#nc-notice-root .nc-footer{
  display:flex;flex-direction:row;gap:.5rem;flex:0 0 auto;
  padding:1rem 1.5rem;justify-content:flex-end;
}

/* close: absolute top-1 end-1 p-2 rounded-full */
#nc-notice-root .nc-close{
  position:absolute;top:.25rem;right:.25rem;
  display:inline-flex;align-items:center;justify-content:center;
  padding:.5rem;border:0;border-radius:9999px;
  background:transparent;cursor:pointer;
  color:hsl(var(--heroui-content1-foreground,201.82 24.44% 8.82%) / .5);
  transition:background-color .2s ease,color .2s ease;
}
#nc-notice-root .nc-close:hover{
  background:hsl(var(--heroui-content1-foreground,201.82 24.44% 8.82%) / .08);
  color:hsl(var(--heroui-content1-foreground,201.82 24.44% 8.82%) / .8);
}
#nc-notice-root .nc-close svg{display:block;width:1em;height:1em}

/* primary button —— HeroUI 的 hover:opacity-80 */
#nc-notice-root .nc-btn{
  cursor:pointer;border:0;font-family:inherit;font-weight:500;
  padding:.5rem 1rem;
  font-size:var(--heroui-font-size-small,.875rem);
  line-height:var(--heroui-line-height-small,1.25rem);
  border-radius:var(--heroui-radius-medium,12px);
  color:hsl(var(--heroui-primary-foreground,210 40% 98%));
  background:hsl(var(--heroui-primary,217.2 91.2% 59.8%));
  transition:opacity .2s ease;
}
#nc-notice-root .nc-btn:hover{opacity:.8}

@media (prefers-reduced-motion:reduce){
  #nc-notice-root .nc-backdrop,#nc-notice-root .nc-base{transition:none!important}
}
</style>
"""

JS = """
<script id="nc-notice-script">
(function () {
  var VERSION = __VERSION__;
  var REV = "__REV__";
  var KEY = "ncbypass-notice-" + VERSION + "-" + REV;
  var TITLE = __TITLE__;
  var LINES = __LINES__;
  var HINT = "仅提示一次，QQ 登录成功后出现";
  var POLL_MS = 1500;
  var MAX_WAIT_MS = 30 * 60 * 1000;
  var CLOSE_ICON = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M18 6L6 18M6 6l12 12"/></svg>';

  var force = false;
  try { force = new URLSearchParams(location.search).get("ncnotice") === "1"; } catch (e) {}
  if (!force) { try { if (localStorage.getItem(KEY) === "1") return; } catch (e) {} }
  if (!window.fetch) return;

  var started = Date.now();
  var timer = null;
  var shown = false;

  function readToken() {
    try {
      var raw = localStorage.getItem("token");
      return raw ? JSON.parse(raw) : "";
    } catch (e) { return ""; }
  }

  function isOnline(d) {
    return !!(d && d.online === true);
  }

  function probe() {
    var token = readToken();
    if (!token) return;
    fetch("/api/QQLogin/GetQQLoginInfo", {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "Authorization": "Bearer " + token
      },
      body: "{}"
    }).then(function (r) { return r.ok ? r.json() : null; })
      .then(function (j) {
        if (!j || j.code !== 0) return;
        if (isOnline(j.data)) { stop(); show(); }
      })
      .catch(function () {});
  }

  function stop() {
    if (timer) { clearInterval(timer); timer = null; }
  }

  function start() {
    if (shown || timer) return;
    probe();
    timer = setInterval(function () {
      if (Date.now() - started > MAX_WAIT_MS) { stop(); return; }
      probe();
    }, POLL_MS);
  }

  function el(tag, cls, text) {
    var n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text != null) n.textContent = text;
    return n;
  }

  function build() {
    var root = el("div");
    root.id = "nc-notice-root";
    root.setAttribute("data-nc-notice", "1");

    var backdrop = el("div", "nc-backdrop");

    var wrapper = el("div", "nc-wrapper");

    var base = el("div", "nc-base");
    base.setAttribute("role", "dialog");
    base.setAttribute("aria-modal", "true");
    base.setAttribute("aria-label", TITLE);

    var close = el("button", "nc-close");
    close.type = "button";
    close.setAttribute("aria-label", "关闭");
    close.innerHTML = CLOSE_ICON;

    var header = el("div", "nc-header", TITLE);

    var body = el("div", "nc-body");
    body.appendChild(el("div", "nc-ver", VERSION));
    LINES.forEach(function (t) { body.appendChild(el("p", "nc-line", t)); });
    body.appendChild(el("p", "nc-hint", HINT));

    var footer = el("div", "nc-footer");
    var okBtn = el("button", "nc-btn", "知道了");
    okBtn.type = "button";
    footer.appendChild(okBtn);

    base.appendChild(close);
    base.appendChild(header);
    base.appendChild(body);
    base.appendChild(footer);

    wrapper.appendChild(base);
    root.appendChild(backdrop);
    root.appendChild(wrapper);

    function closeModal() {
      if (!force) { try { localStorage.setItem(KEY, "1"); } catch (e) {} }
      document.removeEventListener("keydown", onKey);
      root.classList.remove("nc-in");
      root.classList.add("nc-out");
      setTimeout(function () { root.remove(); }, 320);
    }
    function onKey(ev) { if (ev.key === "Escape") closeModal(); }

    close.addEventListener("click", closeModal);
    okBtn.addEventListener("click", closeModal);
    backdrop.addEventListener("click", closeModal);
    document.addEventListener("keydown", onKey);

    requestAnimationFrame(function () {
      requestAnimationFrame(function () { root.classList.add("nc-in"); });
    });

    return root;
  }

  function show() {
    if (shown) return;
    shown = true;
    function mount() {
      if (!document.body || document.getElementById("nc-notice-root")) return;
      document.body.appendChild(build());
    }
    if (document.readyState === "loading") {
      document.addEventListener("DOMContentLoaded", mount);
    } else {
      mount();
    }
  }

  window.addEventListener("storage", function (e) {
    if (e.key === "token" && e.newValue) probe();
  });

  if (force) {
    show();
    return;
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", start);
  } else {
    start();
  }
})();
</script>
"""


def js_str(s: str) -> str:
    out = ['"']
    for ch in s:
        if ch == '"':
            out.append('\\"')
        elif ch == "\\":
            out.append("\\\\")
        elif ch == "\n":
            out.append("\\n")
        elif ch == "\r":
            out.append("\\r")
        elif ch == "<":
            out.append("\\u003c")
        elif ch == ">":
            out.append("\\u003e")
        elif ch == "&":
            out.append("\\u0026")
        else:
            out.append(ch)
    out.append('"')
    return "".join(out)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("src")
    ap.add_argument("dst")
    ap.add_argument("--version", required=True)
    ap.add_argument("--title", required=True)
    ap.add_argument("--line", action="append", required=True)
    a = ap.parse_args()

    data = open(a.src, "rb").read()
    if b"data-nc-notice" in data:
        sys.exit("ERROR: 该 index.html 已经注入过弹窗")

    n = data.count(ANCHOR)
    if n != 1:
        sys.exit(f"ERROR: 锚点 {ANCHOR!r} 出现 {n} 次（应为 1）")

    lines_js = "[" + ", ".join(js_str(s) for s in a.line) + "]"
    js = JS
    js = js.replace("__VERSION__", js_str(a.version))
    js = js.replace("__REV__", NOTICE_REV)
    js = js.replace("__TITLE__", js_str(a.title))
    js = js.replace("__LINES__", lines_js)

    block = (CSS + js).encode("utf-8")
    new = data.replace(ANCHOR, block + ANCHOR, 1)

    if new.count(b"data-nc-notice") != 1:
        sys.exit("ERROR: 注入复核失败")
    if b"\r\n" in new:
        sys.exit("ERROR: 输出出现 CRLF，原文件是纯 LF")

    open(a.dst, "wb").write(new)
    print(f"写入 {a.dst} ({len(data)} -> {len(new)} 字节, +{len(new) - len(data)})")
    print(f"  notice rev = {NOTICE_REV}")
    for s in a.line:
        print(f"  · {s}")


if __name__ == "__main__":
    main()
