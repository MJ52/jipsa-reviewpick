"""모블(modublog.co.kr) 수집기.

목록 페이지는 처음 32건만 HTML로 주고 나머지는 무한스크롤 AJAX
(POST /product_skin_ajax/ajax_list.php)로 붙인다. 이 AJAX에 list=0, list_num=300을
보내면 모집 중인 캠페인 전체(c_box)가 한 번에 오고, 마감된 캠페인은 f_box 로 구분된다.

유형 판별 (목록 카드에는 유형 표시가 없어서 필터별로 따로 받아 교집합으로 판단):
  - tht=<지역>  (우리동네 탭: 서울/경기/부산/광주/대전/대구/강원/제주) -> 방문, region 채움
  - deli=1      (배송 탭)                                              -> 배송
  - 썸네일 경로 list_thumb/special (서포터, 포인트 지급)              -> 기자단
  - 나머지: 제목 대괄호에 지역명이 있으면 방문, 아니면 기타 (보험상담 등 서비스형)
요청 수: 전체 1 + 배송 1 + 지역 8 = 10회.
"""
import re
import time
import datetime as dt

from bs4 import BeautifulSoup

from . import common

SITE = "모블"
BASE = "https://www.modublog.co.kr"
AJAX = BASE + "/product_skin_ajax/ajax_list.php"

# 우리동네 탭의 지역 값(data-value) -> 표시용 시/도
REGIONS = {
    "서울": "서울", "경기": "경기", "부산": "부산", "광주": "광주",
    "대전": "대전", "대구": "대구", "강원": "강원", "제주": "제주",
}
SIDO = ("서울", "경기", "인천", "부산", "대구", "광주", "대전", "울산", "세종",
        "강원", "충북", "충남", "전북", "전남", "경북", "경남", "제주", "충청",
        "전라", "경상", "청주", "천안", "전주", "수원", "성남", "용인", "고양",
        "일산", "부천", "창원", "김해", "포항", "구미", "평택", "안산", "안양")

CATEGORY = {
    "beauty": "뷰티", "life": "생활", "food": "식품/맛집", "sns_fashion": "SNS/패션",
    "fashion": "패션", "hobby": "취미/여가", "special": "서포터", "digital": "디지털",
    "baby": "유아동", "pet": "반려동물",
}
CHANNEL = {"쇼츠": "유튜브", "인스타": "인스타", "릴스": "릴스", "블로그": "블로그",
           "유튜브": "유튜브", "틱톡": "틱톡", "구매평": "구매평", "클립": "클립"}


def _post(data, delay=1.0):
    """common.get 과 같은 세션/지연으로 POST (AJAX 목록이 POST 전용)."""
    time.sleep(delay)
    r = common._session.post(AJAX, data=data, timeout=20,
                             headers={"Referer": BASE + "/product/",
                                      "X-Requested-With": "XMLHttpRequest"})
    r.raise_for_status()
    r.encoding = "utf-8"
    return r.text


def _params(**kw):
    p = {"list": 0, "list_num": 300, "sfl": "", "stx": "", "ste": "", "stt": "",
         "sst": "", "sod": "", "tht": "", "deli": "", "up": "", "short": "", "joint": ""}
    p.update(kw)
    return p


def _parse(html):
    """모집 중 카드(c_box)만 dict 목록으로."""
    soup = BeautifulSoup(html, "html.parser")
    out = []
    today = dt.date.today()
    for box in soup.select("div.c_box"):
        a = box.select_one(".c_title a[href]")
        if not a:
            continue
        m = re.search(r"/product/(\d+)", a["href"])
        if not m:
            continue
        wid = m.group(1)
        title = a.get_text(" ", strip=True)
        img = box.select_one(".imgArea img")
        image = img["src"] if img and img.get("src") else ""
        thumb_dir = ""
        if image:
            mm = re.search(r"list_thumb/([^/]+)/", image)
            thumb_dir = mm.group(1) if mm else ""
        # 채널은 span, 포인트(원고료)는 'P 8,000' 형태의 span 또는 input[type=button]
        icons = [(s.get("value") if s.name == "input" else s.get_text(strip=True)) or ""
                 for s in box.select(".icon_area .btn_ca")]
        reward = None
        chans = []
        for t in icons:
            pm = re.match(r"P\s*([\d,]+)", t)
            if pm:
                reward = int(pm.group(1).replace(",", ""))
            elif t:
                c = CHANNEL.get(t, t)
                if c not in chans:
                    chans.append(c)
        sub = box.select_one(".pr_subject_sub")
        sub = sub.get_text(" ", strip=True) if sub else ""
        dl = box.select_one(".deadline")
        dl = dl.get_text("", strip=True) if dl else ""
        if "오늘" in dl:
            deadline = today.isoformat()
        elif "내일" in dl:
            deadline = (today + dt.timedelta(days=1)).isoformat()
        else:
            dm = re.match(r"(\d+)일", dl)
            deadline = (today + dt.timedelta(days=int(dm.group(1)))).isoformat() if dm else dl
        out.append({
            "id": wid, "title": title, "url": f"{BASE}/product/{wid}", "image": image,
            "thumb_dir": thumb_dir, "channel": ",".join(chans) or "기타",
            "reward": reward, "deadline": deadline, "sub": sub,
        })
    return out


def _bracket(title):
    m = re.match(r"\s*\[([^\]]+)\]", title)
    return m.group(1) if m else ""


TRUE_SIDO = SIDO[:20]
_NOT_PLACE = ("식당", "룸", "눈썹", "초밥", "사시미", "관리", "교정", "클래스", "정장",
              "픽업", "카페", "헤어", "네일", "맛집", "마사지", "필라테스", "보험", "상담",
              "스튜디오", "체험", "리뷰", "쿠팡", "서포터", "전국")


def _placeish(tok):
    if not tok or len(tok) > 8 or any(w in tok for w in _NOT_PLACE):
        return False
    return bool(re.search(r"(구|시|군|동|역|읍|면|리|로|길)$", tok)) or len(tok) <= 3


def _region_from_title(title, sido=""):
    """'[인천/부평]' -> '인천 부평'. 우리동네 지역값 sido 를 보조로 사용."""
    toks = [t.strip() for t in re.split(r"[/,·]", _bracket(title)) if t.strip()]
    if toks and toks[0] in TRUE_SIDO:
        if len(toks) > 1 and _placeish(toks[1]):
            return f"{toks[0]} {toks[1]}"
        return toks[0]
    place = next((t for t in toks if _placeish(t)), "")
    if place and place.startswith(SIDO[20:]):   # 청주/천안/전주 등 시 이름이면 그대로
        return place
    if sido:
        if place and not place.startswith(sido):
            return f"{sido} {place}"
        return place or sido
    if place and place.startswith(SIDO):
        return place
    return ""


def fetch():
    items = {}
    for c in _parse(_post(_params())):
        items[c["id"]] = c
    deli_ids = {c["id"] for c in _parse(_post(_params(deli="1")))}
    region_of = {}
    for key, label in REGIONS.items():
        try:
            for c in _parse(_post(_params(tht=key))):
                region_of.setdefault(c["id"], label)
                items.setdefault(c["id"], c)
        except Exception:
            continue

    result = []
    for wid, c in items.items():
        cat = CATEGORY.get(c["thumb_dir"], c["thumb_dir"])
        region = ""
        if c["thumb_dir"] == "special" or c["title"].startswith("[서포터"):
            typ = "기자단"
        elif wid in region_of:
            typ = "방문"
            region = _region_from_title(c["title"], region_of[wid])
        elif wid in deli_ids:
            typ = "배송"
        else:
            region = _region_from_title(c["title"])
            typ = "방문" if region else "기타"
        result.append(common.campaign(
            SITE, wid, c["title"], c["url"], typ, c["channel"], region=region,
            category=cat, reward=c["reward"], deadline=c["deadline"], image=c["image"]))
    return result
