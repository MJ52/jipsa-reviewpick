"""디너의여왕 (dinnerqueen.net) 수집기.

목록 페이지 /taste 는 `lpage=N` 을 주면 1~N 페이지(페이지당 30건)를 한 번에
서버에서 그려 준다. 그래서 카테고리(ct)·지역(area1)별로 요청 1번씩만 보낸다.
  - ct=기자단 / 페이백 / 배송 / 기타 : 전국 1번씩
  - ct=지역 : 시·도(area1) 13곳 각각 1번 (방문형 전체, 수천 건)
총 17번 요청. 상세 페이지는 열지 않는다.
"""
import re
import sys
import datetime

import requests
from bs4 import BeautifulSoup

from .common import get, campaign, _session

SITE = "디너의여왕"
BASE = "https://dinnerqueen.net"

AREAS = ["서울", "경기", "대전", "충청", "대구", "경북", "부산", "경남",
         "광주", "전라", "제주", "강원", "다른지역"]
# (ct, area1, lpage) — lpage*30 건까지 받는다
LISTS = ([("기자단", None, 10), ("페이백", None, 10), ("배송", None, 20), ("기타", None, 10)]
         + [("지역", a, 100) for a in AREAS])
PER_PAGE = 30

SIDO = {"서울", "경기", "인천", "부산", "대구", "대전", "광주", "울산", "세종", "강원",
        "충북", "충남", "충청", "전북", "전남", "전라", "경북", "경남", "제주", "전국"}
CHANNEL_BADGES = {"릴스": "릴스", "클립": "클립"}
CATEGORY_BADGES = ["맛집", "여가", "뷰티", "배달", "배송", "기자단"]


def _get(url, params):
    """common.get 으로 가져오되, 큰 목록이 20초를 넘기면 긴 타임아웃으로 한 번 더."""
    try:
        return get(url, params=params)
    except requests.Timeout:
        r = _session.get(url, params=params, timeout=(10, 120))
        r.raise_for_status()
        return r


def _int(s):
    s = re.sub(r"[^\d]", "", s or "")
    return int(s) if s else None


def _money(text):
    """'5만원 식사권', '(31,800원 상당)' 같은 문구에서 금액(원)을 뽑는다."""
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
    if not text:
        return ""
    if "오늘" in text:
        return today.isoformat()
    m = re.search(r"(\d+)\s*일\s*남음", text)
    if m:
        return (today + datetime.timedelta(days=int(m.group(1)))).isoformat()
    return text.strip()


def _parse(html, ct, today):
    soup = BeautifulSoup(html, "html.parser")
    out = []
    for card in soup.select("div.qz-dq-card.campaign"):
        a = card.select_one("a.qz-dq-card__link[href]")
        if not a:
            continue
        m = re.search(r"/taste/(\d+)", a["href"])
        if not m:
            continue
        cid = m.group(1)
        img = card.select_one("a.qz-dq-card__link img")
        title = (img.get("alt") if img else "") or re.sub(r"\s*신청하기$", "", a.get("title", ""))
        title = re.sub(r"\s+", " ", title).strip()
        brackets = re.findall(r"\[([^\]]+)\]", title)
        badges = [p.get_text(" ", strip=True) for p in card.select(".qz-dq-card__badge-row p")]

        # 유형
        if "기자단" in badges or "기자단" in brackets:
            ctype = "기자단"
        elif "배송" in badges or "배달" in badges or ct in ("배송",):
            ctype = "배송"
        elif ct == "기타":
            ctype = "기타"
        else:
            ctype = "방문"

        # 채널
        point_el = card.select_one("p.point_badge")
        point_txt = point_el.get_text(" ", strip=True) if point_el else ""
        chans = []
        for b in badges + brackets:
            c = CHANNEL_BADGES.get(b)
            if c and c not in chans:
                chans.append(c)
        if re.search(r"인스타", title) and "인스타" not in chans:
            chans.append("인스타")
        if not chans and "구매평 단독" not in point_txt:
            chans.append("블로그")
        if "구매평" in brackets or "구매평" in point_txt:
            chans.append("구매평")

        # 지역 (제목 대괄호 중 시·도로 시작하는 것)
        region = ""
        for b in brackets:
            if b.split()[0] in SIDO:
                region = b
                break

        category = next((b for b in badges if b in CATEGORY_BADGES), "")
        if category in ("배송", "기자단"):
            category = ""

        # 보상: 포인트 > 프리미엄 포인트 > 제공내역 금액
        reward = None
        pm = re.search(r"\+?\s*([\d,]+)\s*P", point_txt)
        if pm:
            reward = _int(pm.group(1))
        if reward is None:
            ov = card.select_one(".qz-dq-card__premium-overlay")
            om = re.search(r"([\d,]+)\s*P", ov.get_text(" ", strip=True)) if ov else None
            if om:
                reward = _int(om.group(1))
        cap = card.select_one("p.qz-caption-kr")
        cap_txt = cap.get_text(" ", strip=True) if cap else ""
        if reward is None:
            pm = re.search(r"([\d,]+)\s*포인트", cap_txt)
            reward = _int(pm.group(1)) if pm else _money(cap_txt)

        dd = card.select_one("p.dday")
        out.append(campaign(
            SITE, cid, title, f"{BASE}/taste/{cid}", ctype, ",".join(chans),
            region=region, category=category, reward=reward,
            deadline=_deadline(dd.get_text(" ", strip=True) if dd else "", today),
            image=img.get("src", "") if img else "",
        ))
    return out


CHUNK = 20  # 한 번에 20페이지(600건)씩. 100페이지를 한 번에 달라고 하면 서버가 502를 내기도 한다.


def fetch():
    """page=K, lpage=N 을 주면 (K-1)*N+1 ~ K*N 페이지를 준다 → N=CHUNK 덩어리로 나눠 받는다."""
    today = datetime.date.today()
    seen = {}
    for ct, area1, lpage in LISTS:
        size = min(lpage, CHUNK)
        got = 0
        for block in range(1, -(-lpage // size) + 1):
            params = {"ct": ct, "lpage": size, "page": block}
            if area1:
                params.update({"area1": area1, "area2": "전체"})
            try:
                r = _get(f"{BASE}/taste", params)
            except Exception as e:  # 한 목록이 실패해도 나머지는 계속
                print(f"[dinnerqueen] {ct}/{area1} {block}: {e!r}", file=sys.stderr)
                break
            items = _parse(r.text, ct, today)
            got += len(items)
            for c in items:
                seen.setdefault(c["id"], c)
            if len(items) < PER_PAGE * size:
                break
        else:
            print(f"[dinnerqueen] {ct}/{area1}: {got}건에서 잘렸을 수 있음 (lpage={lpage})",
                  file=sys.stderr)
    return list(seen.values())
