"""리뷰노트(reviewnote.co.kr) 수집기.

/campaigns 목록 페이지(Next.js)가 무한스크롤로 부르는 공개 JSON API를 쓴다:

  GET https://www.reviewnote.co.kr/api/v2/campaigns
      ?sort=<VISIT|DELIVERY|REPORTER|ETC...>&s=default&limit=16&page=<0..>

- limit 은 16 고정(더 크게 줘도 16).
- 기본 정렬(s=default)은 모집중(status=SELECT) 캠페인이 먼저 나오고 그 뒤에
  진행중(PROGRESS, 모집 끝남)이 이어지므로, 모집중이 하나도 없는 페이지가 나오면 멈춘다.
- 상세 페이지는 https://www.reviewnote.co.kr/campaigns/<id>
"""
import re
from datetime import datetime, timedelta, timezone
from urllib.parse import quote

from .common import get, campaign

SITE = "리뷰노트"
API = "https://www.reviewnote.co.kr/api/v2/campaigns"
IMG = "https://firebasestorage.googleapis.com/v0/b/reviewnote-e92d9.appspot.com/o/"
KST = timezone(timedelta(hours=9))

# (sort 값, 최대 페이지 수) — 조회할 때 1번, 모집중 캠페인이 끝날 때까지 전부 가져온다.
# 최대 페이지 수는 혹시 모를 무한 반복을 막는 안전장치.
PLAN = [
    ("REPORTER", 50),          # 기자단
    ("PLATFORM_REPORTER", 10), # 플랫폼 기자단 (대개 비어 있음)
    ("ETC", 50),               # 포장
    ("DELIVERY", 200),         # 배송형
    ("VISIT", 400),            # 방문형
]

TYPE = {
    "VISIT": "방문", "ETC": "방문",          # ETC = 포장(매장 방문 픽업)
    "DELIVERY": "배송",
    "REPORTER": "기자단", "PLATFORM_REPORTER": "기자단",
    "TAKEOUT": "기타", "TODAY": "기타", "PAYBACK": "기타",
}
TYPE_LABEL = {"ETC": "포장", "TAKEOUT": "구매형", "TODAY": "당일지급", "PAYBACK": "페이백"}
CHANNEL = {
    "BLOG": "블로그", "BLOG_CLIP": "블로그,클립", "CLIP": "클립", "REELS": "릴스",
    "INSTAGRAM": "인스타", "YOUTUBE": "유튜브", "SHORTS": "쇼츠", "TIKTOK": "틱톡",
    "ETC": "기타",
}
_WON = re.compile(r"([\d,]{4,})\s*원")


def _deadline(iso):
    if not iso:
        return "", None
    try:
        dt = datetime.fromisoformat(iso.replace("Z", "+00:00")).astimezone(KST)
    except ValueError:
        return iso[:10], None
    return dt.strftime("%Y-%m-%d"), dt


def _region(c):
    city = (c.get("city") or "").strip()
    sub = ((c.get("sido") or {}).get("name") or "").strip()
    if city == "재택" or not city:
        return ""
    return city if (not sub or sub == city) else f"{city} {sub}"


def _reward(c):
    pt = c.get("infPoint") or 0
    try:
        pt = int(pt)
    except (TypeError, ValueError):
        pt = 0
    if pt > 0:
        return pt
    # 포인트가 없으면 제공 내역에 적힌 금액(예: "... (133,030원)")을 제공가로 쓴다
    m = _WON.findall(c.get("offer") or "")
    if m:
        try:
            return int(m[-1].replace(",", ""))
        except ValueError:
            pass
    return None


def _norm(c, deadline):
    sort = c.get("sort") or ""
    cat = ((c.get("category") or {}).get("title") or "").strip()
    if sort in TYPE_LABEL:
        cat = f"{cat},{TYPE_LABEL[sort]}" if cat else TYPE_LABEL[sort]
    key = c.get("imageKey") or ""
    image = key if key.startswith("http") else (IMG + quote(key, safe="") + "?alt=media" if key else "")
    return campaign(
        SITE, c["id"], c.get("title") or "",
        f"https://www.reviewnote.co.kr/campaigns/{c['id']}",
        TYPE.get(sort, "기타"), CHANNEL.get(c.get("channel") or "", "기타"),
        region=_region(c), category=cat, reward=_reward(c),
        deadline=deadline, image=image,
    )


def fetch():
    now = datetime.now(KST)
    out, seen = [], set()
    for sort, max_pages in PLAN:
        for page in range(max_pages):
            try:
                d = get(API, params={"sort": sort, "s": "default", "limit": 16, "page": page}).json()
            except Exception:
                break
            objs = d.get("objects") or []
            recruiting = 0
            for c in objs:
                if c.get("status") != "SELECT":
                    continue
                deadline, dt = _deadline(c.get("applyEndAt"))
                if dt and dt < now:
                    continue
                recruiting += 1
                if c["id"] in seen:
                    continue
                seen.add(c["id"])
                out.append(_norm(c, deadline))
            if not objs or recruiting == 0 or not d.get("has_more"):
                break
    return out
