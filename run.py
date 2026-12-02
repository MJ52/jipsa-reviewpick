"""집사리뷰픽 — 체험단 캠페인 모아보기.

실행하면 8개 사이트에서 캠페인을 (조회할 때 1번) 모으고, config.json 조건으로 골라
report.html 을 만들어 브라우저로 엽니다.
"""
import importlib
import json
import os
import re
import sys
import traceback
import webbrowser
from datetime import date, datetime, timedelta
from pathlib import Path

BASE = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE))

APP_NAME = "집사리뷰픽"

SCRAPERS = {
    "레뷰": "revu",
    "리뷰노트": "reviewnote",
    "모블": "modublog",
    "티퀸": "tqueens",
    "리뷰플레이스": "reviewplace",
    "디너의여왕": "dinnerqueen",
    "강남맛집": "gangnam",
    "체험단시대": "momcrews",
}
HOMEPAGES = {
    "모블": "https://www.modublog.co.kr/",
    "티퀸": "https://tqueens.net/",
    "리뷰플레이스": "https://www.reviewplace.co.kr/",
    "디너의여왕": "https://dinnerqueen.net/",
    "강남맛집": "https://xn--939au0g4vj8sq.net/",
}
# 상세페이지 주소 확인을 할 사이트 (레뷰는 화면이 자바스크립트라 불가, 리뷰노트는 지역란이 정확,
# 체험단시대는 지도 좌표가 있음)
DETAIL_SITES = set(HOMEPAGES)

DATA = BASE / "data"
SEEN_FILE = DATA / "seen.json"
DETAIL_CACHE = DATA / "detail_cache.json"
NEW_DAYS = 1  # 처음 본 날로부터 며칠 동안 NEW 표시

SIDO_ALIAS = {
    "서울특별시": "서울", "서울시": "서울", "경기도": "경기", "인천광역시": "인천", "인천시": "인천",
    "강원도": "강원", "강원특별자치도": "강원",
}
# 시·군·구가 아니라 지역란에 상위 시로 표시되는 동네 (대부도 → 경기 안산, 동탄 → 경기 화성)
SUBAREAS = {"대부도", "동탄"}
VAGUE_WORDS = {"전국", "전지역", "전체", "지역무관", "온라인", "재택"}


# ───────────────────────── 수집 ─────────────────────────

def load_config():
    return json.loads((BASE / "config.json").read_text(encoding="utf-8"))


def skipped_sites():
    """환경변수 JIPSA_SKIP="강남맛집,모블" 로 뺄 사이트 지정 (GitHub 서버는 해외라 막힌 곳이 있음)."""
    return {s.strip() for s in os.environ.get("JIPSA_SKIP", "").split(",") if s.strip()}


def collect():
    results, status = [], []
    skip = skipped_sites()
    for name, mod in SCRAPERS.items():
        if name in skip:
            print(f"[{name}] 건너뜀 (JIPSA_SKIP)", flush=True)
            status.append({"site": name, "ok": False, "skipped": True,
                           "error": "서버에서 접속할 수 없는 사이트라 건너뜀"})
            continue
        print(f"[{name}] 수집 중...", flush=True)
        try:
            module = importlib.import_module(f"scrapers.{mod}")
            if mod == "momcrews":
                # 직접 못 모은 사이트(강남맛집 등)는 체험단시대에 모인 것으로라도 가져온다
                excl = tuple(p for p in ("강남맛집", "디너의여왕", "리뷰플레이스") if p not in skip)
                items = module.fetch(exclude_platforms=excl)
            else:
                items = module.fetch()
            results += items
            status.append({"site": name, "ok": True, "count": len(items)})
            print(f"   {len(items)}건")
        except Exception as e:  # 한 사이트가 실패해도 나머지는 계속
            traceback.print_exc()
            status.append({"site": name, "ok": False, "error": f"{type(e).__name__}: {e}"[:200]})
    return results, status


def dedupe(raw):
    """같은 캠페인 중복 제거. 체험단시대는 다른 사이트 캠페인을 모아 보여주므로
    url 기준으로도 제거하고, 원래 사이트 수집기 결과를 우선한다."""
    uniq, by_url = {}, set()
    for c in sorted(raw, key=lambda c: c["site"] == "체험단시대"):
        u = (c.get("url") or "").rstrip("/")
        k = f"{c['site']}:{c['id']}"
        if k in uniq or (u and u in by_url):
            continue
        uniq[k] = c
        by_url.add(u)
    return list(uniq.values())


# ───────────────────────── 지역 판정 ─────────────────────────

def strip_suffix(name):
    return name[:-1] if name[-1] in "구시군도" and len(name) > 2 else name


def tokens(text):
    return re.sub(r"[\[\]\(\),/·]", " ", text or "").split()


def in_text(word, text):
    """text 안의 단어가 word로 시작하는지 ('안양평촌'에 '양평'이 걸리는 오탐 방지)."""
    return any(t.startswith(word) for t in tokens(text))


def sido_of(region):
    for t in tokens(region):
        t = SIDO_ALIAS.get(t, t)
        if t in ("서울", "경기", "인천", "강원", "부산", "대구", "대전", "광주", "울산", "세종",
                 "충북", "충남", "전북", "전남", "경북", "경남", "제주", "충청", "전라", "경상"):
            return t
    return ""


def is_vague(region):
    """지역란이 비었거나 '서울', '경기 전지역', '전국' 처럼 넓은 경우."""
    toks = [SIDO_ALIAS.get(t, t) for t in tokens(region)]
    return all(sido_of(t) or t in VAGUE_WORDS for t in toks)


def parse_places(cfg_places):
    """{"서울 관악구": {"별칭": [...], "지도": [...]}} → 리스트."""
    out = []
    for key, v in cfg_places.items():
        sido, name = key.split(maxsplit=1)
        out.append({"sido": sido, "name": name, "short": strip_suffix(name),
                    "alias": v.get("별칭", []), "box": v.get("지도")})
    return out


def match_field(c, p, region_sido):
    """① 지역란에 지역 p가 적혀 있는지."""
    region = c.get("region") or ""
    if region and in_text(p["short"], region) and region_sido in ("", p["sido"]):
        return "지역란"
    return None


def match_place(c, p, region_sido, vague, stage):
    """②~④ 제목·지도·상세주소(stage)로 지역 p에 해당하는지. 근거 문자열 또는 None."""
    title = c.get("title") or ""

    # 지역란에 구체적인 시·군·구가 적혀 있으면(예: '서울 성동') 제목·지도로 덮어쓰지 않는다
    #  ('강남진양평해장국', '강화옥' 같은 가게 이름 오탐 방지).
    #  단, 대부도·동탄처럼 지역란에 상위 시(안산·화성)로 나오는 동네는 제목도 본다.
    if not vague:
        if stage == "제목" and p["name"] in SUBAREAS and region_sido == p["sido"]:
            for w in [p["name"]] + p["alias"]:
                if w and w in title:
                    return f"제목({w})"
        return None

    if stage == "제목":  # ② 제목 (지역 이름 + 동네 별칭)
        words = [p["name"]] + p["alias"]
        if p["short"] != p["name"] and len(p["short"]) >= 2:
            words.append(p["short"])
        for w in words:
            if w and w in title:
                return f"제목({w})"

    elif stage == "지도":  # ③ 지도 좌표
        box = p.get("box")
        if box and c.get("lat") is not None:
            if box[0] <= c["lat"] <= box[2] and box[1] <= c["lng"] <= box[3]:
                return "지도"

    elif stage == "상세주소":  # ④ 상세페이지 주소
        for addr in c.get("addr", []):
            if (p["sido"] in addr or SIDO_ALIAS.get(addr.split()[0], "") == p["sido"]) and \
                    (in_text(p["short"], addr) or any(a in addr for a in p["alias"])):
                return "상세주소"
    return None


def region_rank(c, places1, places2):
    """(순위, 근거) — 1, 2 = 우선순위 지역, 3 = 전국/광역, None = 대상 아님."""
    region = c.get("region") or ""
    rs = sido_of(region)
    vague = is_vague(region)
    # 지역란에 적힌 지역이 1·2순위에 있으면 그것으로 확정
    #  ('서울 서초' 캠페인 제목에 '강남'이 있어도 2순위 서초로 둔다)
    for rank, places in ((1, places1), (2, places2)):
        for p in places:
            if match_field(c, p, rs):
                return rank, f"{p['sido']} {p['name']} · 지역란"
    # 아니면 제목·동네 별칭·지도 좌표·상세주소로 넓게 찾는다
    #  (제목에 적힌 지역을 지도 좌표보다 먼저 믿는다)
    for stage in ("제목", "지도", "상세주소"):
        for rank, places in ((1, places1), (2, places2)):
            for p in places:
                why = match_place(c, p, rs, vague, stage)
                if why:
                    return rank, f"{p['sido']} {p['name']} · {why}"
    if any(w in region for w in ("전국", "전지역")):
        return 3, "전국"
    return None, ""


# ───────────────────────── 상세페이지 주소 확인 ─────────────────────────

ADDR_RE = re.compile(
    r"(서울특별시|서울시|서울|경기도|경기|인천광역시|인천|강원특별자치도|강원도|강원)\s+"
    r"[가-힣]{1,6}(?:시|군|구)(?:\s+[가-힣0-9]{1,10}(?:구|읍|면|동|로|길|리))*")


def addresses(html):
    text = re.sub(r"<script.*?</script>|<style.*?</style>", " ", html, flags=re.S | re.I)
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"\s+", " ", text)
    return sorted({m.group(0) for m in ADDR_RE.finditer(text)})


def check_details(items, places1, places2, limit):
    """지역을 정하지 못한 방문형 캠페인의 상세페이지에서 주소를 찾아본다.
    한 번 본 페이지는 data/detail_cache.json 에 저장해 다시 요청하지 않는다."""
    from scrapers.common import get

    cache = json.loads(DETAIL_CACHE.read_text(encoding="utf-8")) if DETAIL_CACHE.exists() else {}
    target_sido = {p["sido"] for p in places1 + places2}
    todo = [c for c in items if c.get("type") == "방문" and c["site"] in DETAIL_SITES
            and c.get("rank") in (None, 3) and is_vague(c.get("region") or "")
            and sido_of(c.get("region") or "") in target_sido | {""}]
    footer = {}  # 사이트 하단(회사 주소 등)에 늘 나오는 주소는 무시
    fetched = 0
    for c in todo:
        key = f"{c['site']}:{c['id']}"
        if key not in cache:
            if fetched >= limit:
                continue
            try:
                if c["site"] not in footer:
                    footer[c["site"]] = set(addresses(get(HOMEPAGES[c["site"]]).text))
                cache[key] = [a for a in addresses(get(c["url"]).text) if a not in footer[c["site"]]]
            except Exception as e:
                print(f"   상세페이지 실패 {c['url']}: {e}")
                cache[key] = []
            fetched += 1
        c["addr"] = cache[key]
        rank, why = region_rank(c, places1, places2)
        if rank and rank != c.get("rank"):
            c["rank"], c["why"] = rank, why
    DETAIL_CACHE.write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")
    print(f"   상세페이지 확인: 대상 {len(todo)}건, 새로 확인 {fetched}건")


# ───────────────────────── 분류 ─────────────────────────

def channels(c):
    return {x.strip() for x in (c.get("channel") or "").split(",") if x.strip()}


def channel_ok(c, allowed):
    ch = channels(c)
    return not ch or bool(ch & set(allowed))  # 채널 정보가 없으면 일단 보여줌


def classify(items, cfg):
    v, d, p = cfg["방문형"], cfg["배송형"], cfg["기자단"]
    places1, places2 = parse_places(v["1순위_지역"]), parse_places(v["2순위_지역"])

    visits = []
    for c in items:
        if c.get("type") == "방문" and channel_ok(c, v["채널"]):
            c["rank"], c["why"] = region_rank(c, places1, places2)
            visits.append(c)
    check_details(visits, places1, places2, v.get("상세페이지_확인_최대", 150))

    out = []
    for c in visits:
        r = c.get("rank")
        if r in (1, 2) or (r == 3 and v.get("전국_포함", True)):
            out.append({**c, "group": "방문"})
    for c in items:
        t = c.get("type")
        text = f"{c.get('title','')} {c.get('category','')}"
        if t == "배송":
            if not channel_ok(c, d["채널"]):
                continue
            pri = any(k in text for k in d["우선_키워드"])
            out.append({**c, "group": "배송", "rank": 1 if pri else 2})
        elif t == "기자단":
            if not channel_ok(c, p["채널"]):
                continue
            if any(k in text for k in p["제외_키워드"]):
                continue
            reward = c.get("reward")
            if reward is None:
                out.append({**c, "group": "기자단", "rank": 3})  # 금액 확인 필요
            elif reward >= p["최소_금액"]:
                out.append({**c, "group": "기자단", "rank": 1})
    for c in out:
        c.pop("addr", None)
    return out


# ───────────────────────── NEW 표시 / 화면 ─────────────────────────

def mark_new(items):
    DATA.mkdir(exist_ok=True)
    seen = json.loads(SEEN_FILE.read_text(encoding="utf-8")) if SEEN_FILE.exists() else {}
    first_run = not seen
    today = date.today().isoformat()
    cutoff = (date.today() - timedelta(days=NEW_DAYS - 1)).isoformat()
    for c in items:
        key = f"{c['site']}:{c['id']}"
        first = seen.setdefault(key, today)
        c["first_seen"] = first
        c["new"] = first >= cutoff
    old = (date.today() - timedelta(days=60)).isoformat()
    seen = {k: v for k, v in seen.items() if v >= old}
    SEEN_FILE.write_text(json.dumps(seen, ensure_ascii=False), encoding="utf-8")
    return first_run


def build_html(items, status, first_run):
    tpl = (BASE / "template.html").read_text(encoding="utf-8")
    payload = {
        "app": APP_NAME,
        "items": items,
        "status": status,
        "first_run": first_run,
        "generated": datetime.now().strftime("%Y-%m-%d %H:%M"),
    }
    data = json.dumps(payload, ensure_ascii=False).replace("</", "<\\/")
    out = BASE / "report.html"
    out.write_text(tpl.replace("/*__DATA__*/null", data), encoding="utf-8")
    return out


def main():
    cfg = load_config()
    DATA.mkdir(exist_ok=True)
    if "--cached" in sys.argv and (DATA / "raw.json").exists():  # 수집 없이 판정만 다시
        saved = json.loads((DATA / "raw.json").read_text(encoding="utf-8"))
        raw, status = saved["items"], saved["status"]
    else:
        raw, status = collect()
        (DATA / "raw.json").write_text(json.dumps({"items": raw, "status": status}, ensure_ascii=False),
                                       encoding="utf-8")
    items = classify(dedupe(raw), cfg)
    first_run = mark_new(items)
    out = build_html(items, status, first_run)
    print(f"\n완료: 전체 {len(raw)}건 중 조건에 맞는 {len(items)}건 → {out}")
    if "--no-open" not in sys.argv:
        webbrowser.open(out.as_uri())


if __name__ == "__main__":
    main()
