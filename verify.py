#!/usr/bin/env python3
"""장기요양 검색 웹앱 — 390x844 로컬 검증 (Playwright)."""
import functools
import http.server
import json
import os
import socket
import threading

for _p in ("/workspace/.local/crlibs/usr/lib/x86_64-linux-gnu",
           "/workspace/.libs/root/usr/lib/x86_64-linux-gnu"):
    if os.path.isdir(_p):
        os.environ["LD_LIBRARY_PATH"] = _p + ":" + os.environ.get("LD_LIBRARY_PATH", "")

from playwright.sync_api import sync_playwright

ROOT = "/workspace/work/ltc-search"
OUT = "/workspace/downloads/ltc-search-verify"
os.makedirs(OUT, exist_ok=True)

s = socket.socket(); s.bind(("127.0.0.1", 0)); PORT = s.getsockname()[1]; s.close()


class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass


httpd = http.server.ThreadingHTTPServer(
    ("127.0.0.1", PORT), functools.partial(Quiet, directory=ROOT))
threading.Thread(target=httpd.serve_forever, daemon=True).start()
BASE = f"http://127.0.0.1:{PORT}/"

results = []


def check(name, ok, detail=""):
    results.append((name, bool(ok), detail))
    print(("PASS " if ok else "FAIL ") + name + (("  — " + str(detail)) if detail else ""))


with sync_playwright() as p:
    browser = p.chromium.launch(channel="chromium", args=["--lang=ko-KR"])
    ctx = browser.new_context(
        viewport={"width": 390, "height": 844}, device_scale_factor=2,
        is_mobile=True, has_touch=True, locale="ko-KR",
        user_agent=("Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) "
                    "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1"))
    page = ctx.new_page()
    console_errors, page_errors, failed = [], [], []
    page.on("console", lambda m: console_errors.append(m.text) if m.type == "error" else None)
    page.on("pageerror", lambda e: page_errors.append(str(e)))
    page.on("requestfailed", lambda r: failed.append(f"{r.url} :: {r.failure}"))

    resp = page.goto(BASE, wait_until="load")
    page.wait_for_timeout(700)
    check("index.html 200", resp and resp.status == 200, resp.status if resp else None)
    check("viewport 390x844", page.viewport_size == {"width": 390, "height": 844})

    def doc_overflow():
        return page.evaluate("""() => {
          const de=document.documentElement;
          const bad=[...document.querySelectorAll('.head, .card, .quick, footer, main')]
            .filter(el=>el.getBoundingClientRect().right > de.clientWidth+1)
            .map(el=>el.className||el.tagName);
          return {sw:de.scrollWidth, cw:de.clientWidth, bad};
        }""")

    ov = doc_overflow()
    check("홈: 문서 가로 넘침 없음", ov["sw"] <= ov["cw"] and not ov["bad"], ov)
    page.screenshot(path=f"{OUT}/01-home.png")

    # --- 탭 수
    tabs = page.eval_on_selector_all(".tab", "els=>els.map(e=>e.textContent.trim())")
    check("탭 4종 표시", len(tabs) == 4 and tabs[0].startswith("전체"), tabs)

    # --- 칩 8종
    chips = page.eval_on_selector_all(".chip", "els=>els.map(e=>e.textContent.trim())")
    check("실무 칩 8종", len(chips) == 8, chips)
    check("칩: 가족요양/월 한도액/복지용구 포함",
          {"가족요양", "월 한도액", "본인부담 감경", "가산·감산", "방문요양·목욕·간호",
           "주야간보호", "복지용구", "등급판정·이의신청"} <= set(chips), chips)

    def run_query(q):
        page.fill("#q", q)
        page.wait_for_timeout(260)
        return page.eval_on_selector_all(
            ".card", "els=>els.map(e=>({badge:e.querySelector('.badge').textContent,"
                    "title:e.querySelector('h2').textContent}))")

    # --- 자연어/동의어 검색
    r = run_query("엄마 돌봄")
    note = page.text_content("#expandNote") or ""
    badges = " ".join(x["badge"] + " " + x["title"] for x in r)
    check("‘엄마 돌봄’ → 가족요양 결과", ("가족요양" in badges) and len(r) > 0, f"{len(r)}건")
    check("‘엄마 돌봄’ → 동의어 확장 안내 표시", "가족요양" in note, note[:90])
    page.screenshot(path=f"{OUT}/02-mom-care.png")

    r = run_query("돈 얼마")
    txt = json.dumps(r, ensure_ascii=False)
    check("‘돈 얼마’ → 급여비용/본인부담 결과", any(k in txt for k in ["급여비용", "본인부담", "한도액"]), f"{len(r)}건")

    r = run_query("깎이는 거")
    txt = json.dumps(r, ensure_ascii=False)
    check("‘깎이는 거’ → 감액산정 결과", "감액" in txt or "감산" in txt, f"{len(r)}건")

    r = run_query("지팡이")
    txt = json.dumps(r, ensure_ascii=False)
    check("‘지팡이’ → 복지용구 결과", "복지용구" in txt, f"{len(r)}건")

    r = run_query("기구")
    txt = json.dumps(r, ensure_ascii=False)
    check("‘기구’ → 복지용구 결과", "복지용구" in txt, f"{len(r)}건")

    r = run_query("월 한도액")
    check("‘월 한도액’ 1위는 이용안내 p.11",
          r and r[0]["badge"].strip() == "이용안내 p.11", r[0] if r else None)
    check("검색어 하이라이트 표시", page.eval_on_selector_all("mark.mark-t", "e=>e.length") > 0)

    r = run_query("240,450")
    txt = json.dumps(r, ensure_ascii=False)
    check("‘240,450’ → 가족요양비 조문", "가족요양" in txt, f"{len(r)}건")

    # --- 카드 펼치기 + 표
    run_query("월 한도액")
    page.click(".card:first-child .toggle")
    page.wait_for_timeout(280)
    check("카드 펼치기(open)", page.eval_on_selector(".card:first-child", "e=>e.classList.contains('open')"))
    check("펼친 카드 표 렌더", page.eval_on_selector_all(".card:first-child table", "e=>e.length") > 0)
    rows = page.eval_on_selector_all(".card:first-child table tr", "e=>e.length")
    check("월 한도액 표 행 수(헤더+6등급)", rows >= 7, rows)
    first_row = page.eval_on_selector_all(
        ".card:first-child table tbody tr:first-child td", "els=>els.map(e=>e.textContent)")
    check("1등급 한도 2,512,900", "2,512,900" in first_row, first_row)
    check("펼친 카드 가로 넘침 없음", doc_overflow()["sw"] <= doc_overflow()["cw"])
    page.screenshot(path=f"{OUT}/03-limit-table.png")
    page.evaluate("window.scrollTo(0,0)")
    page.screenshot(path=f"{OUT}/04-limit-table-top.png")

    # --- 법령 결과 + 원문 링크
    run_query("가족요양비")
    page.click(".tab[data-tab='law']")
    page.wait_for_timeout(260)
    n_law = page.eval_on_selector_all(".card", "e=>e.length")
    link = page.eval_on_selector_all(".card a.src-link", "els=>els.map(e=>e.getAttribute('href'))")
    check("법 탭에서 가족요양비 결과", n_law > 0, f"{n_law}건")
    check("원문 링크(국가법령정보센터)", link and link[0].startswith("https://www.law.go.kr/"), link[:2])
    page.screenshot(path=f"{OUT}/05-law-tab.png")

    # --- 고시 탭
    page.fill("#q", "감산")
    page.wait_for_timeout(260)
    page.click(".tab[data-tab='notice']")
    page.wait_for_timeout(260)
    n = page.eval_on_selector_all(".card", "e=>e.length")
    check("고시 탭에서 감산 결과", n > 0, f"{n}건")
    page.screenshot(path=f"{OUT}/06-notice-tab.png")

    # --- 칩 8종 모두 결과가 나오는지 (전체 탭)
    page.click(".tab[data-tab='all']")
    chip_q = page.eval_on_selector_all(".chip", "els=>els.map(e=>e.dataset.q)")
    chip_n = page.eval_on_selector_all(".chip", "els=>els.map(e=>e.textContent.trim())")
    bad = []
    for label, q in zip(chip_n, chip_q):
        page.fill("#q", q)
        page.wait_for_timeout(230)
        k = page.eval_on_selector_all(".card", "e=>e.length")
        if k == 0:
            bad.append(label)
    check("칩 8종 모두 결과 있음", not bad, bad)
    page.screenshot(path=f"{OUT}/10-chip-last.png")

    # --- 칩 클릭
    page.click(".tab[data-tab='all']")
    page.fill("#q", "")
    page.wait_for_timeout(200)
    page.click(".chip[data-q='복지용구']")
    page.wait_for_timeout(300)
    check("칩 클릭 → 검색 실행", page.input_value("#q") == "복지용구"
          and page.eval_on_selector_all(".card", "e=>e.length") > 0)
    page.screenshot(path=f"{OUT}/07-chip-goods.png")

    # --- 결과 없음
    run_query("존재하지않는검색어zzz")
    check("결과 없음 안내", page.is_visible("#empty"), page.text_content("#empty")[:40])
    page.screenshot(path=f"{OUT}/08-empty.png")

    # --- 최근 검색 저장
    page.fill("#q", "")
    page.wait_for_timeout(220)
    check("초기 화면 복귀(바로 찾기)", page.is_visible("#intro .quick"))

    # --- 딥링크
    page.goto(BASE + "?q=주야간보호&tab=guide", wait_until="load")
    page.wait_for_timeout(500)
    check("딥링크 ?q=&tab=", page.input_value("#q") == "주야간보호"
          and page.eval_on_selector(".tab[aria-selected='true']", "e=>e.dataset.tab") == "guide")

    # --- 서비스워커 + 오프라인
    page.goto(BASE, wait_until="load")
    page.wait_for_timeout(1200)
    sw = page.evaluate("""async () => {
      const r = await navigator.serviceWorker.getRegistration();
      return r ? (r.active ? 'active' : (r.installing ? 'installing' : 'waiting')) : 'none';
    }""")
    check("서비스워커 등록", sw in ("active", "installing", "waiting"), sw)
    ctx.set_offline(True)
    page.reload(wait_until="load")
    page.wait_for_timeout(700)
    page.fill("#q", "가족요양비")
    page.wait_for_timeout(300)
    off_n = page.eval_on_selector_all(".card", "e=>e.length")
    check("오프라인에서 검색 동작", off_n > 0, f"{off_n}건")
    page.screenshot(path=f"{OUT}/09-offline.png")
    ctx.set_offline(False)

    # --- 콘솔/네트워크
    check("콘솔 에러 0건", not console_errors, console_errors[:3])
    check("페이지 에러 0건", not page_errors, page_errors[:3])
    check("요청 실패 0건", not failed, failed[:3])

    browser.close()

ok = sum(1 for _, o, _ in results if o)
print(f"\n=== {ok}/{len(results)} 통과 ===")
json.dump([{"name": n, "ok": o, "detail": d} for n, o, d in results],
          open(f"{OUT}/verify-results.json", "w"), ensure_ascii=False, indent=1)
