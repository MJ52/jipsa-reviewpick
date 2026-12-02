"""리뷰플레이스(reviewplace.co.kr) 수집기.

/pr/?ct1=<분류> 목록은 30건씩 무한스크롤이며, 같은 내용을
GET /theme/rp/_ajax_cmp_list_tpl.php?ct1=<분류>&device=pc&rpage=N (N=0,1,2..) 으로 받는다.
빈 응답이 오면 끝. 목록에는 모집 중인 캠페인만 나온다.

분류 -> 유형
  기자단(원고형/방문형/참여형/회수형) -> 기자단 (소분류를 category 로)
  지역                                 -> 방문 (우리동네 핫딜=할인쿠폰은 체험단이 아니라 제외)
  제품                                 -> 배송
  구매평                               -> 배송 (channel 에 구매평)
  프리미엄(릴스/쇼츠/클립/N인플)        -> 제목에 지역이 있으면 방문, 아니면 배송
채널은 카드의 SVG 아이콘 색으로 판별한다.
요청 수 상한 MAX_REQUESTS (기본 40).
"""
import re
import datetime as dt
from urllib.parse import quote

from bs4 import BeautifulSoup

from . import common

SITE = "리뷰플레이스"
BASE = "https://www.reviewplace.co.kr"
AJAX = BASE + "/theme/rp/_ajax_cmp_list_tpl.php"
MAX_REQUESTS = 40

# (ct1, ct2, type, category)  — 앞쪽이 우선(중복 id 는 먼저 본 것 유지)
SOURCES = [
    ("기자단", "원고형", "기자단", "기자단/원고형"),
    ("기자단", "방문형", "기자단", "기자단/방문형"),
    ("기자단", "참여형", "기자단", "기자단/참여형"),
    ("기자단", "회수형", "기자단", "기자단/회수형"),
    ("지역", "", "방문", "지역"),
    ("제품", "", "배송", "제품"),
    ("프리미엄", "", None, "프리미엄"),
    ("구매평", "", "배송", "구매평"),
]

# 아이콘 SVG 의 진한 색 -> 채널
ICON_COLOR = {
    "#00DF43": "블로그",
    "#18AB7F": "블로그",     # N인플루언서(블로그)
    "#ED3286": "인스타",
    "#732ADE": "릴스",
    "#FF7300": "구매평",
    "#92FF37": "클립",
    "#E70000": "유튜브",
}

SIDO = ("서울", "경기", "인천", "부산", "대구", "광주", "대전", "울산", "세종",
        "강원", "충북", "충남", "전북", "전남", "경북", "경남", "제주")
_NOT_PLACE = ("블로그", "인스타", "릴스", "클립", "쇼츠", "유튜브", "구글맵", "리뷰",
              "인플", "기자단", "스스", "스마트스토어", "쿠팡", "자사몰", "어플", "멀티",
              "홀", "포장", "배달", "배민", "요기요", "식당", "카페", "주말", "평일", "차")


def _channels(item):
    chans = []
    for d in item.select(".sns_icon > div"):
        svg = str(d)
        name = None
        for color, ch in ICON_COLOR.items():
            if color.lower() in svg.lower():
                name = ch
                # 릴스 아이콘은 인스타 색도 함께 쓰므로 릴스를 우선
                if ch == "릴스":
                    break
        if name and name not in chans:
            chans.append(name)
    if "릴스" in chans and "인스타" in chans and len(item.select(".sns_icon > div")) == 1:
        chans.remove("인스타")
    return chans


def _placeish(tok):
    if not tok or len(tok) > 8 or re.search(r"\d", tok):
        return False
    return not any(w in tok for w in _NOT_PLACE)


def _region(title):
    m = re.match(r"\s*\[([^\]]+)\]", title)
    if not m:
        return ""
    toks = [t.strip() for t in re.split(r"[/,+]", m.group(1)) if t.strip()]
    toks = [t for t in toks if _placeish(t)]
    if not toks:
        return ""
    if toks[0] in SIDO:
        return " ".join(toks[:2])
    return toks[0]


def _int(s):
    s = re.sub(r"[^\d]", "", s or "")
    return int(s) if s else None


def _parse(html):
    soup = BeautifulSoup(html, "html.parser")
    today = dt.date.today()
    out = []
    for it in soup.select("div.item"):
        a = it.select_one("a[href*='/pr/?id=']")
        if not a:
            continue
        m = re.search(r"id=(\d+)", a["href"])
        if not m:
            continue
        if it.select_one("svg.rp-hotdeal-symbol"):
            continue   # 우리동네 핫딜(할인쿠폰)
        cid = m.group(1)
        tit = it.select_one(".tit")
        title = tit.get_text(" ", strip=True) if tit else ""
        txt = it.select_one(".txt")
        txt = txt.get_text(" ", strip=True) if txt else ""
        img = it.select_one(".img img")
        image = img.get("src", "") if img else ""

        # 보상: '+ 10,000P'(추가 포인트/원고료) 우선, 다음 '12,600P'(페이백), 다음 'N원 상당'
        reward = None
        tags = [t.get_text(" ", strip=True) for t in it.select(".tag_wrap .txt_tag")]
        plus = [t for t in tags if t.startswith("+") and t.rstrip().endswith(("P", "p"))]
        plain = [t for t in tags if re.fullmatch(r"[\d,]+\s*[Pp]", t)]
        if plus:
            reward = _int(plus[0])
        elif plain:
            reward = _int(plain[0])
        else:
            mm = re.search(r"([\d,]{4,})\s*(원|P|p|포인트)", txt)
            if mm:
                reward = _int(mm.group(1))

        date = it.select_one(".date_wrap .date")
        date = date.get_text("", strip=True) if date else ""
        dm = re.search(r"D-?(\d+)", date.replace(" ", ""))
        if dm:
            deadline = (today + dt.timedelta(days=int(dm.group(1)))).isoformat()
        elif "오늘" in date:
            deadline = today.isoformat()
        elif "내일" in date:
            deadline = (today + dt.timedelta(days=1)).isoformat()
        else:
            deadline = date
        out.append({"id": cid, "title": title, "txt": txt, "image": image,
                    "channels": _channels(it), "reward": reward, "deadline": deadline})
    return out


def fetch():
    budget = MAX_REQUESTS
    seen = {}
    for ct1, ct2, typ, cat in SOURCES:
        page = 0
        last_ids = None
        while budget > 0:
            params = {"ct1": ct1, "device": "pc", "rpage": page}
            if ct2:
                params["ct2"] = ct2
            try:
                html = common.get(AJAX, params=params,
                                  headers={"X-Requested-With": "XMLHttpRequest",
                                           "Referer": BASE + "/pr/?ct1=" + quote(ct1)}).text
            except Exception as e:
                print(f"[reviewplace] {ct1}/{ct2} p{page} 실패: {e}")
                budget -= 1
                break
            budget -= 1
            rows = _parse(html)
            raw_count = html.count("/pr/?id=")
            new = 0
            for r in rows:
                if r["id"] in seen:
                    continue
                new += 1
                t = typ
                region = _region(r["title"])
                if t is None:     # 프리미엄
                    t = "방문" if region else "배송"
                if t not in ("방문",):
                    region = region if t == "기자단" and region else ""
                chans = list(r["channels"])
                head = (re.match(r"\s*\[([^\]]+)\]", r["title"]) or [None, ""])[1]
                # 인스타 아이콘 하나로 릴스도 표시하므로 제목 [..] 의 표기로 보정
                if "릴스" in head and "릴스" not in chans:
                    chans = ["릴스" if c == "인스타" else c for c in chans] or ["릴스"]
                if "릴스" in chans and "인스타" in chans:
                    chans.remove("인스타")
                if "쇼츠" in head and "유튜브" not in chans:
                    chans.append("유튜브")
                if "클립" in head and "클립" not in chans:
                    chans.append("클립")
                if ct1 == "구매평" and "구매평" not in chans:
                    chans.insert(0, "구매평")
                seen[r["id"]] = common.campaign(
                    SITE, r["id"], r["title"], f"{BASE}/pr/?id={r['id']}", t,
                    ",".join(chans) or "기타", region=region, category=cat,
                    reward=r["reward"], deadline=r["deadline"], image=r["image"])
            ids = tuple(r["id"] for r in rows)
            if raw_count < 30 or ids == last_ids:
                break
            last_ids = ids
            page += 1
    return list(seen.values())
