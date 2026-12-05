#!/usr/bin/env python3
"""장기요양 검색 — 라이브(https://leanonmept.github.io/ltc-search/) 검증 390x844."""
import json
import os

for _p in ("/workspace/.local/crlibs/usr/lib/x86_64-linux-gnu",
           "/workspace/.libs/root/usr/lib/x86_64-linux-gnu"):
    if os.path.isdir(_p):
        os.environ["LD_LIBRARY_PATH"] = _p + ":" + os.environ.get("LD_LIBRARY_PATH", "")

from playwright.sync_api import sync_playwright

BASE = "https://leanonmept.github.io/ltc-search/"
OUT = "/workspace/downloads/ltc-search-verify"
os.makedirs(OUT, exist_ok=True)
res = []


def check(name, ok, detail=""):
    res.append((name, bool(ok), detail))
    print(("PASS " if ok else "FAIL ") + name + (("  — " + str(detail)) if detail else ""))


with sync_playwright() as p:
    b = p.chromium.launch(channel="chromium")
    ctx = b.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2,
                        is_mobile=True, has_touch=True, locale="ko-KR")
    page = ctx.new_page()
    errors, perr, failed = [], [], []
    page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
    page.on("pageerror", lambda e: perr.append(str(e)))
    page.on("requestfailed", lambda r: failed.append(f"{r.url} :: {r.failure}"))

    r = page.goto(BASE, wait_until="load")
    page.wait_for_timeout(900)
    check("라이브 200", r and r.status == 200, r.status if r else None)
    check("제목", "장기요양 검색" in (page.title() or ""), page.title())

    n = page.evaluate("() => (window.LTC_DATA && window.LTC_DATA.entries.length) || 0")
    check("data.js 로드(386건)", n == 386, n)

    sw = page.evaluate("""async () => { const r = await navigator.serviceWorker.getRegistration();
        return r ? (r.active ? 'active' : 'waiting') : 'none'; }""")
    check("서비스워커 활성", sw in ("active", "waiting"), sw)
    mf = page.evaluate("""async () => { const l=document.querySelector('link[rel=manifest]');
        const x=await fetch(l.href); const j=await x.json(); return j.name + '|' + j.icons.length; }""")
    check("매니페스트", "장기요양" in mf, mf)

    def search(q):
        page.fill("#q", q)
        page.wait_for_timeout(300)
        return page.eval_on_selector_all(".card", "els=>els.map(e=>e.querySelector('.badge').textContent+'|'+e.querySelector('h2').textContent)")

    a = search("엄마 돌봄")
    check("동의어: 엄마 돌봄", any("가족요양" in x for x in a) and len(a) > 0, f"{len(a)}건")
    b1 = search("깎이는 거")
    check("동의어: 깎이는 거", any(("감액" in x or "감산" in x) for x in b1), f"{len(b1)}건")
    c = search("월 한도액")
    check("월 한도액 1위 = 이용안내 p.11", c and c[0].startswith("이용안내 p.11"), c[0] if c else None)
    page.screenshot(path=f"{OUT}/live-01-search.png")

    page.click(".card:first-child .toggle")
    page.wait_for_timeout(400)
    rows = page.eval_on_selector_all(".card:first-child table tbody tr", "e=>e.length")
    check("펼치면 2026 금액표 렌더", rows >= 6, rows)
    page.evaluate("document.querySelector('.card .tbl-wrap').scrollIntoView({block:'start'})")
    page.wait_for_timeout(300)
    page.screenshot(path=f"{OUT}/live-02-table.png")

    page.click(".tab[data-tab='law']")
    page.wait_for_timeout(300)
    ln = page.eval_on_selector_all(".card", "e=>e.length")
    link = page.eval_on_selector_all(".card a.src-link", "els=>els.map(e=>e.href)")
    check("법 탭 결과+원문링크", ln > 0 and link and link[0].startswith("https://www.law.go.kr/"), f"{ln}건 {link[:1]}")
    page.screenshot(path=f"{OUT}/live-03-law.png")

    page.click(".tab[data-tab='notice']")
    page.wait_for_timeout(300)
    page.fill("#q", "가족요양비")
    page.wait_for_timeout(350)
    nn = page.eval_on_selector_all(".card", "e=>e.length")
    check("고시 탭: 가족요양비", nn > 0, f"{nn}건")

    ov = page.evaluate("""() => { const de=document.documentElement;
        return {sw:de.scrollWidth, cw:de.clientWidth}; }""")
    check("가로 넘침 없음", ov["sw"] <= ov["cw"], ov)

    # 오프라인 재방문
    page.goto(BASE, wait_until="load")
    page.wait_for_timeout(1400)
    ctx.set_offline(True)
    page.reload(wait_until="load")
    page.wait_for_timeout(800)
    page.fill("#q", "복지용구 지팡이")
    page.wait_for_timeout(350)
    off = page.eval_on_selector_all(".card", "e=>e.length")
    check("오프라인 재방문 검색", off > 0, f"{off}건")
    ctx.set_offline(False)

    check("콘솔 에러 0", not errors, errors[:3])
    check("페이지 에러 0", not perr, perr[:3])
    check("요청 실패 0", not failed, failed[:4])
    b.close()

ok = sum(1 for _, o, _ in res if o)
print(f"\n=== 라이브 {ok}/{len(res)} 통과 ===")
json.dump([{"name": n, "ok": o, "detail": d} for n, o, d in res],
          open(f"{OUT}/verify-live-results.json", "w"), ensure_ascii=False, indent=1)
