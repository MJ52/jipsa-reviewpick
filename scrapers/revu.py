"""레뷰(revu.net) 수집기.

레뷰 웹은 AngularJS SPA이고 데이터는 https://api.weble.net 에서 온다.
전체 목록(/v1/campaigns?cat=...)은 로그인(JWT)이 필요해서 401이 나므로,
로그인 없이 열리는 공개 엔드포인트만 모아서 합친다:

  /v1/campaigns/trending?cat=<카테고리>   카테고리별 인기 10건 (카테고리마다 1회)
  /v1/campaigns/deadline                  마감 임박 10건
  /v1/campaigns/high-selection?page=1,2   선정 확률 높은 캠페인
  /v1/campaigns/premier?page=1,2          프리미어
  /main-pages/revus-picks                 레뷰's PICK 묶음(묶음당 15건)

그래서 사이트 전체가 아니라 "공개로 노출되는 모집중 캠페인" 수백 건 정도만 잡힌다.
"""
import re
import time

import requests

from .common import get, campaign

SITE = "레뷰"
API = "https://api.weble.net"
HEADERS = {
    "Referer": "https://www.revu.net/",
    "Origin": "https://www.revu.net",
    "Accept": "application/json, text/plain, */*",
}

# /categories 의 잎 카테고리 이름 (trending?cat= 에 그대로 쓰면 됨)
TREND_CATS = [
    # 지역
    "맛집", "뷰티", "숙박", "문화", "배달", "테이크아웃", "기타",
    # 제품
    "생활", "유아동", "디지털", "패션", "도서", "식품", "반려동물",
    "쇼핑몰", "웹서비스", "모바일앱", "이벤트", "교육",
    # 기자단 / 프리미어 / 상위
    "기자단", "프리미어", "지역", "제품",
]

MEDIA = {
    "blog": "블로그", "clip": "클립", "instagram": "인스타", "youtube": "유튜브",
    "reels": "릴스", "shorts": "쇼츠", "tiktok": "틱톡",
    "etc": "구매평",  # 레뷰의 media=etc 는 쿠팡·스마트스토어 등 쇼핑몰 구매평 캠페인
}
_DATA_KEYS = ("campaignBlogData", "campaignInstaData", "campaignClipData",
              "campaignYoutubeData", "campaignEtcData")
_BRACKET = re.compile(r"^\s*\[([^\]]{1,12})\]")


def _json(path, params=None):
    """api.weble.net 은 가끔 SSL EOF로 끊기므로 몇 번 다시 시도."""
    for k in range(3):
        try:
            return get(API + path, delay=1.0 + 2 * k, params=params, headers=HEADERS).json()
        except (requests.ConnectionError, requests.Timeout):
            continue
        except requests.HTTPError:
            return {}
    return {}


def _channel(c):
    media = c.get("media") or ""
    opts = c.get("campaignOptions") or {}
    short = opts.get("shortForm") or ""
    if media == "instagram" and short == "reels_only":
        ch = "릴스"
    elif media == "instagram" and "reels" in short:
        ch = "인스타,릴스"
    elif media == "youtube" and short == "shorts_only":
        ch = "쇼츠"
    elif media == "youtube" and "shorts" in short:
        ch = "유튜브,쇼츠"
    else:
        ch = MEDIA.get(media, media or "기타")
    if ch != "구매평" and (opts.get("enableMarketReview") or opts.get("onlyMarketReview")):
        ch = "구매평" if opts.get("onlyMarketReview") else ch + ",구매평"
    return ch


def _type(cats, c):
    s = set(cats)
    if any(x.startswith("기자단") for x in s):
        return "기자단"
    if "방문형" in s:
        return "방문"
    if "배송형" in s:
        return "배송"
    if cats:
        return "기타"
    # revus-picks 항목은 category 가 없다 -> 미션 사전 종류 / 쇼핑몰 링크로 추정
    for k in _DATA_KEYS:
        dt = (c.get(k) or {}).get("dictionaryTitle") if isinstance(c.get(k), dict) else None
        if dt == "visit":
            return "방문"
        if dt == "delivery":
            return "배송"
    if c.get("shopUrl") or c.get("media") == "etc":
        return "배송"
    return c.get("_guessType") or "기타"


def _region(c, ctype):
    if ctype not in ("방문", "기자단"):
        return ""
    v = c.get("venue") or {}
    addr = v.get("addressFirst") or ""
    if addr:
        return " ".join(addr.split()[:2])
    tags = c.get("localTag") or []
    if tags:
        return " ".join(tags) if len(tags) <= 3 else "전국"
    m = _BRACKET.match(c.get("item") or "")
    return m.group(1).strip() if (m and ctype == "방문") else ""


def _category(cats):
    skip = {"방문형", "배송형", "기자단형", "프리미어형"}
    rest = [x for x in cats if x not in skip]
    return ",".join(x.replace("기자단_", "") for x in rest)


def _reward(c):
    data = c.get("campaignData") or {}
    pt = data.get("point") if data else c.get("point")
    try:
        pt = int(float(pt))
    except (TypeError, ValueError):
        pt = 0
    return pt or None


def _norm(c):
    cats = c.get("category") or []
    if isinstance(cats, str):
        cats = [cats]
    cid = c["id"]
    ctype = _type(cats, c)
    return campaign(
        SITE, cid, c.get("item") or c.get("title") or "",
        f"https://www.revu.net/campaign/{cid}",
        ctype, _channel(c),
        region=_region(c, ctype),
        category=_category(cats),
        reward=_reward(c),
        deadline=c.get("requestEndedOn") or "",
        image=c.get("thumbnail") or "",
    )


def fetch():
    raw = {}

    def add(items):
        for c in items or []:
            if isinstance(c, dict) and c.get("id") and c.get("status") == "REQUEST":
                raw.setdefault(c["id"], c)

    for cat in TREND_CATS:
        add(_json("/v1/campaigns/trending", {"cat": cat}).get("items"))
    add(_json("/v1/campaigns/deadline", {"limit": 10, "page": 1}).get("items"))
    for seg in ("high-selection", "premier"):
        for page in (1, 2):
            add(_json(f"/v1/campaigns/{seg}", {"limit": 12, "page": page}).get("items"))
    # 레뷰's PICK: 항목에 category 가 없어서, 묶음 안에서 판별 가능한 항목들의
    # 다수결로 나머지의 형태(방문/배송)를 정한다 (묶음은 '맛집', '제주', '뷰티' 같은 테마).
    for pick in _json("/main-pages/revus-picks").get("items") or []:
        cs = [c for c in pick.get("campaigns") or [] if isinstance(c, dict)]
        votes = [t for t in (_type([], c) for c in cs) if t != "기타"]
        major = max(set(votes), key=votes.count) if votes else None
        for c in cs:
            if major and not c.get("category") and _type([], c) == "기타":
                c["_guessType"] = major
        add(cs)

    today = time.strftime("%Y-%m-%d")
    out = []
    for c in raw.values():
        end = c.get("requestEndedOn") or ""
        if end and end < today:
            continue
        out.append(_norm(c))
    return out
