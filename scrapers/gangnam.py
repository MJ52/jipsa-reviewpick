"""강남맛집 (강남맛집.net) 수집기.

목록은 무한스크롤 ajax 엔드포인트 /theme/go/_list_cmp_tpl.php 를 쓴다.
  ca=20 지역(방문형)  하위: 2005 맛집, 2010 뷰티, 2015 숙박, 2020 문화, 2025 배달, 2030 포장, 2035 기타
  ca=30 제품(배송형)  하위: 3005 뷰티, 3010 패션, 3015 식품, 3020 생활, 3030 기타
  ca=40 기자단 (포인트 지급, <em class='point'>)
  ch=clip 클립(네이버 클립) 캠페인 - 방문형이며 ca=20 에도 섞여 있음
  spc=50 스페셜캠페인 (주로 배송형)
row_num 파라미터로 한 번에 많이 받을 수 있어(최대치 확인: 3000 OK) 요청 수가 적다.
목록에는 날짜 대신 "N일 남음/마감임박(하루전)/오늘마감"만 있으므로 오늘 날짜 기준으로 계산한다.
"""
import datetime
import re

from bs4 import BeautifulSoup

try:
    from .common import get, campaign
except ImportError:  # 단독 실행용
    from common import get, campaign

SITE = "강남맛집"
BASE = "https://xn--939au0g4vj8sq.net"
LIST = BASE + "/theme/go/_list_cmp_tpl.php"
ROWS = 2000
MAX_REQ = 35

# (쿼리, 유형, 카테고리)
SOURCES = [
    ("ca=2005", "방문", "맛집"), ("ca=2010", "방문", "뷰티"), ("ca=2015", "방문", "숙박"),
    ("ca=2020", "방문", "문화"), ("ca=2025", "방문", "배달"), ("ca=2030", "방문", "포장"),
    ("ca=2035", "방문", "기타"),
    ("ca=3005", "배송", "뷰티"), ("ca=3010", "배송", "패션"), ("ca=3015", "배송", "식품"),
    ("ca=3020", "배송", "생활"), ("ca=3030", "배송", "기타"),
    ("ca=40", "기자단", ""),
    # 하위분류에 안 잡힌 것 보충용 (작은 목록들)
    ("ca=30", "배송", ""), ("ch=clip", "방문", ""), ("spc=50", "", ""),
]

TYPE_MAP = {"방문형": "방문", "배송형": "배송", "기자단": "기자단"}
CH_MAP = {"blog": "블로그", "clip": "클립", "insta": "인스타", "instagram": "인스타",
          "youtube": "유튜브", "reels": "릴스", "shorts": "쇼츠", "tiktok": "틱톡"}
NON_CH = {"type", "day_c", "point", "last_d"}
PROVINCES = {"서울", "경기", "인천", "부산", "대구", "대전", "광주", "울산", "세종", "강원",
             "충북", "충남", "전북", "전남", "경북", "경남", "제주"}


def _won(text):
    """'3만원', '5만5천원', '7만 4천 원', '83,000원' 등에서 금액이 딱 하나일 때만 반환."""
    amounts = set()
    for m in re.finditer(r"(\d+)\s*만\s*(?:(\d+)\s*천)?\s*원", text):
        amounts.add(int(m.group(1)) * 10000 + int(m.group(2) or 0) * 1000)
    for m in re.finditer(r"(?<![\d만,])(\d{1,3}(?:,\d{3})+|\d{4,})\s*원", text):
        amounts.add(int(m.group(1).replace(",", "")))
    return amounts.pop() if len(amounts) == 1 else None


def _deadline(txt, today):
    txt = (txt or "").strip()
    m = re.search(r"(\d+)\s*일\s*남음", txt)
    if m:
        return (today + datetime.timedelta(days=int(m.group(1)))).isoformat()
    if "하루전" in txt:
        return (today + datetime.timedelta(days=1)).isoformat()
    if "오늘" in txt:
        return today.isoformat()
    return txt


def _region(title):
    m = re.match(r"\s*\[([^\]]+)\]", title)
    if m and m.group(1).split()[0] in PROVINCES:
        return m.group(1).strip()
    return ""


def _parse(html, type_hint, category, today):
    soup = BeautifulSoup(html, "html.parser")
    out = []
    for li in soup.select("li.list_item"):
        cid = li.get("data-product")
        a = li.select_one("dt.tit a")
        if not cid or not a:
            continue
        title = a.get_text(" ", strip=True)
        label = li.select_one("span.label")
        ems = label.select("em") if label else []
        chans, typ_txt, day_txt, point = [], "", "", None
        for em in ems:
            cls = em.get("class") or []
            txt = em.get_text(strip=True)
            if "type" in cls:
                typ_txt = txt
            elif "day_c" in cls:
                day_txt = txt
            elif "point" in cls:
                point = int(re.sub(r"\D", "", txt) or 0) or None
            else:
                for c in cls:
                    if c not in NON_CH:
                        ch = CH_MAP.get(c.lower(), txt or c)
                        if ch not in chans:
                            chans.append(ch)
        if "마감" in day_txt and "임박" not in day_txt and "오늘" not in day_txt:
            continue  # 모집 종료
        typ = TYPE_MAP.get(typ_txt, type_hint or "기타")
        sub = li.select_one("dd.sub_tit")
        sub_txt = sub.get_text(" ", strip=True) if sub else ""
        reward = point if point is not None else _won(sub_txt)
        img = li.select_one("img.thumb_img") or li.select_one("img")
        src = img.get("src", "") if img else ""
        if src.startswith("//"):
            src = "https:" + src
        elif src.startswith("/"):
            src = BASE + src
        out.append(campaign(
            SITE, cid, title, f"{BASE}/cp/?id={cid}", typ, ",".join(chans) or "블로그",
            region=_region(title), category=category, reward=reward,
            deadline=_deadline(day_txt, today), image=src,
        ))
    return out


def fetch():
    today = datetime.date.today()
    seen = {}
    nreq = 0
    for query, type_hint, category in SOURCES:
        rpage = 0
        while nreq < MAX_REQ:
            nreq += 1
            try:
                html = get(f"{LIST}?{query}&rpage={rpage}&row_num={ROWS}").text
            except Exception as e:  # 한 목록 실패해도 나머지는 계속
                print(f"[{SITE}] {query} p{rpage} 실패: {e}")
                break
            items = _parse(html, type_hint, category, today)
            new = 0
            for c in items:
                if c["id"] not in seen:
                    seen[c["id"]] = c
                    new += 1
                elif category and not seen[c["id"]]["category"]:
                    seen[c["id"]]["category"] = category
            if html.count("list_item") < ROWS or new == 0:
                break
            rpage += 1
    return list(seen.values())


if __name__ == "__main__":
    import collections
    r = fetch()
    print(len(r), collections.Counter((c["type"], c["channel"]) for c in r))
