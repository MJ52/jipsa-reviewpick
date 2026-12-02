"""체험단시대 (momcrews.com) 수집기.

체험단시대는 자체 캠페인이 아니라 다른 체험단 사이트(디너의여왕, 강남맛집, 가보자체험단,
리뷰플레이스, 클립뷰 등 15곳)를 모아 보여주는 앱이다. 홈페이지는 앱 소개 랜딩이고,
공개 JSON API(FastAPI, /openapi.json 공개)를 쓴다.
  GET /api/v1/campaigns/sites                      -> 수집 대상 사이트 목록
  GET /api/v1/campaigns/?page=N&sort=latest&review_type=방문|제품&platform=..  (15개/페이지 고정)
  GET /api/v1/campaigns/map?sw_lat..ne_lng         -> 방문형 전체의 id/카테고리/좌표 (marker)
전체가 1만 6천여 건(1,100페이지 이상)이라 요청 상한 안에서 최신순 일부만 가져온다.
url 은 원 사이트 상세 주소(detail_url), 원 사이트 이름은 추가 키 "platform" 에 넣는다.
"""
import datetime
import re

try:
    from .common import get, campaign
except ImportError:  # 단독 실행용
    from common import get, campaign

SITE = "체험단시대"
API = "https://momcrews.com/api/v1/campaigns"
# 이미 직접 수집하는 사이트는 빼서 요청을 아낀다 (필요하면 fetch 인자로 조정)
DEFAULT_EXCLUDE = ("강남맛집",)
PAGES = {"방문": 18, "제품": 18}   # 15건 x 페이지 수; sites+map 2회 포함 총 38회

TYPE_MAP = {"방문": "방문", "제품": "배송", "배송": "배송", "기자단": "기자단"}
CH_MAP = {"블로그": "블로그", "인스타그램": "인스타", "인스타": "인스타", "유튜브": "유튜브",
          "릴스": "릴스", "클립": "클립", "쇼츠": "쇼츠", "틱톡": "틱톡", "구매평": "구매평"}
PROVINCES = {"서울", "경기", "인천", "부산", "대구", "대전", "광주", "울산", "세종", "강원",
             "충북", "충남", "전북", "전남", "경북", "경남", "제주"}


def _won(text):
    """'3만원', '35,000원', '7만 4천 원' 등 금액이 딱 하나일 때만 반환."""
    amounts = set()
    for m in re.finditer(r"(\d+)\s*만\s*(?:(\d+)\s*천)?\s*원", text):
        amounts.add(int(m.group(1)) * 10000 + int(m.group(2) or 0) * 1000)
    for m in re.finditer(r"(?<![\d만,])(\d{1,3}(?:,\d{3})+|\d{4,})\s*원", text):
        amounts.add(int(m.group(1).replace(",", "")))
    return amounts.pop() if len(amounts) == 1 else None


def _deadline(dday, today):
    dday = (dday or "").strip()
    m = re.fullmatch(r"D\s*-\s*(\d+)", dday, re.I)
    if m:
        return (today + datetime.timedelta(days=int(m.group(1)))).isoformat()
    if dday.upper() in ("D-DAY", "D-0", "오늘마감"):
        return today.isoformat()
    return dday  # 예: "상시모집"


def _region(title):
    m = re.match(r"\s*\[([^\]]+)\]", title or "")
    if m and m.group(1).split()[0] in PROVINCES:
        return m.group(1).strip()
    return ""


TITLE_CH = [("구매평", "구매평"), ("클립", "클립"), ("인스타", "인스타"), ("릴스", "릴스"),
            ("유튜브", "유튜브"), ("쇼츠", "쇼츠"), ("틱톡", "틱톡")]


def _channels(api_type, title):
    """API의 type(항상 '블로그'로 보임) + 제목의 [구매평][클립] 같은 태그."""
    chans = [CH_MAP.get(api_type, api_type or "블로그")]
    tags = " ".join(re.findall(r"\[([^\]]+)\]", title or ""))
    for key, ch in TITLE_CH:
        if key in tags and ch not in chans:
            chans.append(ch)
    if len(chans) > 1 and chans[0] == "블로그" and not re.search(r"블로그", tags):
        chans = chans[1:]  # [구매평]/[클립] 전용 캠페인이면 블로그 표시는 뺀다
    return ",".join(chans)


# 방문형은 지도(좌표) 범위로 가져온다: 서울·경기·인천·강원 북부를 덮는 범위
VISIT_BOX = {"sw_lat": 36.9, "sw_lng": 126.1, "ne_lat": 38.6, "ne_lng": 129.5}
ID_CHUNK = 300  # by-ids 한 번에 넘기는 id 수 (15건/페이지로 나눠 받음)


def _to_campaign(it, today, cat="", coord=None):
    title = it.get("title", "")
    typ = TYPE_MAP.get(it.get("review_type", ""), "기타")
    if "기자단" in title:
        typ = "기자단"
    c = campaign(
        SITE, it["id"], title, it.get("detail_url") or "", typ,
        _channels(it.get("type", ""), title),
        region=_region(title), category=cat,
        reward=_won(it.get("subtitle") or ""),
        deadline=_deadline(it.get("dday"), today),
        image=it.get("thumbnail") or "",
    )
    c["platform"] = it.get("platform", "")
    if coord:
        c["lat"], c["lng"] = coord
    return c


def fetch(exclude_platforms=("강남맛집", "디너의여왕", "리뷰플레이스"), pages=None):
    """조회할 때 1번.
    - 방문형: 지도 API로 대상 지역 범위 안의 캠페인 id+좌표를 전부 받고, by-ids로 내용을 받는다.
    - 제품형: 최신순 일부 (매일 새로 올라온 것 위주).
    직접 수집하는 사이트(강남맛집·디너의여왕·리뷰플레이스)는 빼서 요청을 아낀다.
    """
    pages = pages or {"제품": 30}
    today = datetime.date.today()
    excl = set(exclude_platforms or ())

    platforms = []
    try:
        sites = get(f"{API}/sites").json().get("items", [])
        platforms = [s["site_id"] for s in sites if s.get("site_id") not in excl]
    except Exception as e:
        print(f"[{SITE}] sites 실패: {e}")

    out, seen = [], set()

    # ── 방문형: 지도 범위 ──
    try:
        params = {**VISIT_BOX, "page": 1, "review_type": "방문"}
        if platforms:
            params["platform"] = platforms
        markers = get(f"{API}/map", params=params, timeout=60).json().get("marker", [])
    except Exception as e:
        print(f"[{SITE}] map 실패: {e}")
        markers = []
    info = {}
    for x in markers:
        try:
            info[x["id"]] = (x.get("category", ""), (float(x["lat"]), float(x["lng"])))
        except (KeyError, TypeError, ValueError):
            info[x["id"]] = (x.get("category", ""), None)
    ids = list(info)
    for i in range(0, len(ids), ID_CHUNK):
        chunk = ids[i:i + ID_CHUNK]
        for page in range(1, len(chunk) // 15 + 2):
            try:
                data = get(f"{API}/by-ids", params={"ids": chunk, "page": page}, timeout=60).json()
            except Exception as e:
                print(f"[{SITE}] by-ids 실패: {e}")
                break
            items = data.get("items", [])
            for it in items:
                if it["id"] in seen or it.get("platform") in excl:
                    continue
                seen.add(it["id"])
                cat, coord = info.get(it["id"], ("", None))
                out.append(_to_campaign(it, today, cat, coord))
            if len(items) < 15:
                break

    # ── 제품형: 최신순 ──
    for review_type, npages in pages.items():
        for page in range(1, npages + 1):
            params = {"page": page, "sort": "latest", "review_type": review_type}
            if platforms:
                params["platform"] = platforms
            try:
                data = get(API + "/", params=params).json()
            except Exception as e:
                print(f"[{SITE}] {review_type} p{page} 실패: {e}")
                break
            items = data.get("items", [])
            for it in items:
                if it["id"] in seen or it.get("platform") in excl:
                    continue
                seen.add(it["id"])
                out.append(_to_campaign(it, today))
            if len(items) < 15:
                break
    return out


if __name__ == "__main__":
    import collections
    r = fetch()
    print(len(r), collections.Counter((c["type"], c["platform"]) for c in r))
