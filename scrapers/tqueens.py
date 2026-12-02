"""티퀸 / 택배의여왕 (tqueens.net) 수집기.

디너의여왕 계열의 배송형 전용 사이트. 목록 /taste 는 `lpage=N` 을 주면
1~N 페이지(페이지당 30건)를 한 번에 그려 준다.
  - /taste?lpage=30            : 전체 캠페인 (1번)
  - /taste?cate=X&deal=package : 카테고리 6종 (카드에 카테고리가 없어 id 매핑용, 6번)
총 7번 요청. 상세 페이지는 열지 않는다.
"""
import re
import sys
import datetime

from bs4 import BeautifulSoup

from .common import get, campaign

SITE = "티퀸"
BASE = "https://tqueens.net"
CATES = ["생활용품", "육아", "애견", "뷰티", "식품", "건강"]
PER_PAGE = 30
ALL_LPAGE = 30
CATE_LPAGE = 10


def _int(s):
    s = re.sub(r"[^\d]", "", s or "")
    return int(s) if s else None


def _money(text):
    if not text:
        return None
    m = re.search(r"(\d+(?:\.\d+)?)\s*만\s*원", text)
    if m:
        return int(float(m.group(1)) * 10000)
    m = re.search(r"(\d{1,3}(?:,\d{3})+|\d{4,})\s*원", text)
    if m:
        return _int(m.group(1))
    return None


def _deadline(text, today):
    t = (text or "").strip()
    if not t:
        return ""
    if re.search(r"D\W?day|오늘", t, re.I):
        return today.isoformat()
    m = re.search(r"D-(\d+)", t)
    if m:
        return (today + datetime.timedelta(days=int(m.group(1)))).isoformat()
    return t


def _cards(html):
    soup = BeautifulSoup(html, "html.parser")
    for card in soup.select("div.qz-dq-card"):
        a = card.select_one("a.qz-dq-card__link[href]")
        m = re.search(r"/taste/(\d+)", a["href"]) if a else None
        if m:
            yield m.group(1), a, card


def _parse(card, a, cid, today, category):
    img = card.select_one("a.qz-dq-card__link img")
    title = (img.get("alt") if img else "") or re.sub(r"\s*신청하기$", "", a.get("title", ""))
    title = re.sub(r"\s+", " ", title).strip()
    brackets = re.findall(r"\[([^\]]+)\]", title)

    text = card.select_one(".qz-dq-card__text")
    wrap = text.select_one(".qz-wrap") if text else None
    wrap_txt = wrap.get_text(" ", strip=True) if wrap else ""
    ps = text.find_all("p", recursive=False) if text else []
    sub = ps[1].get_text(" ", strip=True) if len(ps) > 1 else ""
    point_txt = " ".join(p.get_text(" ", strip=True) for p in ps[2:])

    # 유형: 숨김 라벨 "배송형", "배송형/뷰티형" 등. 티퀸은 사실상 전부 배송형.
    if "기자단" in wrap_txt or "기자단" in brackets:
        ctype = "기자단"
    elif "방문" in wrap_txt:
        ctype = "방문"
    else:
        ctype = "배송"

    chans = []
    for c in ("릴스", "클립"):
        if c in brackets or re.search(rf"\b{c}\b", wrap_txt):
            chans.append(c)
    if "인스타" in title:
        chans.append("인스타")
    only_review = bool(re.search(r"구매평\s*Only", point_txt + " " + wrap_txt, re.I))
    if not chans and not only_review:
        chans.append("블로그")
    if "구매평" in brackets or "구매평" in point_txt or "구매평" in wrap_txt:
        chans.append("구매평")

    pm = re.search(r"([\d,]{3,})\s*P\b", point_txt)
    reward = _int(pm.group(1)) if pm else _money(sub)

    badge = card.select_one("p.qz-badge")
    return campaign(
        SITE, cid, title, f"{BASE}/taste/{cid}", ctype, ",".join(chans),
        region="", category=category, reward=reward,
        deadline=_deadline(badge.get_text(" ", strip=True) if badge else "", today),
        image=img.get("src", "") if img else "",
    )


def fetch():
    today = datetime.date.today()
    r = get(f"{BASE}/taste", params={"lpage": ALL_LPAGE})
    found = {}
    for cid, a, card in _cards(r.text):
        found.setdefault(cid, (a, card))
    if len(found) >= PER_PAGE * ALL_LPAGE:
        print(f"[tqueens] 전체 목록이 {len(found)}건에서 잘렸을 수 있음", file=sys.stderr)

    cate_of = {}
    for cate in CATES:
        try:
            rc = get(f"{BASE}/taste", params={"cate": cate, "deal": "package", "lpage": CATE_LPAGE})
        except Exception as e:
            print(f"[tqueens] {cate}: {e!r}", file=sys.stderr)
            continue
        for cid, a, card in _cards(rc.text):
            cate_of.setdefault(cid, cate)
            found.setdefault(cid, (a, card))  # 전체 목록에 없던 것도 포함

    return [_parse(card, a, cid, today, cate_of.get(cid, "")) for cid, (a, card) in found.items()]
