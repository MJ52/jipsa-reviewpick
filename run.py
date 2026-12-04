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
VAGUE_WORDS = {"전국", "전지역", "전체", "지역무관", "온라인", "재택"}
NATIONWIDE = "전국"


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


# ───────────────────────── 키워드 판정 ─────────────────────────

def keyword_of(c, v):
    """캠페인의 키워드(맛집·카페/베이커리·뷰티…). 제목 단어를 먼저, 없으면 사이트 분류로."""
    kws = v["키워드"]
    order = v.get("판정_순서") or list(kws)
    title = c.get("title") or ""
    for k in order:
        if any(w in title for w in kws[k].get("제목", [])):
            return k
    cats = {x.strip() for x in re.split(r"[,/]", c.get("category") or "") if x.strip()}
    cats.add((c.get("category") or "").strip())
    for k in order:
        if cats & set(kws[k].get("분류", [])):
            return k
    return None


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


def parse_places(info):
    """{"경기 수원 장안구": {"별칭": [...], "지도": [...]}} → 리스트.
    '수원 장안구'·'화성 동탄'처럼 두 단어면 앞은 상위 시(parent), 뒤가 실제 동네."""
    out = []
    for key, v in info.items():
        sido, *names = key.split()
        name = names[-1]
        box = v.get("지도")
        out.append({"key": key, "sido": sido, "name": name, "short": strip_suffix(name),
                    "parent": strip_suffix(names[0]) if len(names) > 1 else None,
                    "alias": v.get("별칭", []), "title_name": not v.get("이름제외"),
                    "box": box,
                    "center": ((box[0] + box[2]) / 2, (box[1] + box[3]) / 2) if box else None})
    return out


def match_field(c, p, region_sido):
    """① 지역란에 지역 p가 적혀 있는지."""
    region = c.get("region") or ""
    return bool(region) and in_text(p["short"], region) and region_sido in ("", p["sido"])


def allowed(c, p, region_sido, vague):
    """제목·지도·상세주소로 넓게 찾아도 되는 경우:
    지역란이 넓거나('서울', '전국', 빈칸), 상위 시만 적혀 있을 때('경기 수원' → 수원 장안구)."""
    if region_sido not in ("", p["sido"]):
        return False
    if vague:
        return True
    return bool(p["parent"]) and in_text(p["parent"], c.get("region") or "")


def title_words(p):
    words = list(p["alias"])
    if p["title_name"]:
        words.append(p["name"])
        if not p["parent"] and p["short"] != p["name"] and len(p["short"]) >= 2:
            words.append(p["short"])
    return words


def addr_match(c, p):
    for addr in c.get("addr", []):
        if (p["sido"] in addr or SIDO_ALIAS.get(addr.split()[0], "") == p["sido"]) and \
                (in_text(p["short"], addr) or any(a in addr for a in p["alias"])):
            return True
    return False


def locate(c, places):
    """(지역 key, 근거) 또는 (None, '').
    ① 지역란 → ② 제목·동네 별칭 → ③ 지도 좌표(가장 가까운 곳) → ④ 상세페이지 주소 순서."""
    region = c.get("region") or ""
    rs = sido_of(region)
    vague = is_vague(region)
    for p in places:
        if match_field(c, p, rs):
            return p["key"], "지역란"
    ok = [p for p in places if allowed(c, p, rs, vague)]
    title = c.get("title") or ""
    for p in ok:
        for w in title_words(p):
            if w and w in title:
                return p["key"], f"제목({w})"
    if c.get("lat") is not None:
        lat, lng = c["lat"], c["lng"]
        inside = [p for p in ok if p["box"] and p["box"][0] <= lat <= p["box"][2]
                  and p["box"][1] <= lng <= p["box"][3]]
        if inside:
            p = min(inside, key=lambda p: (p["center"][0] - lat) ** 2 + (p["center"][1] - lng) ** 2)
            return p["key"], "지도"
    for p in ok:
        if addr_match(c, p):
            return p["key"], "상세주소"
    return None, ""


def needs_detail(c, places):
    """지역을 못 정했지만 상세페이지 주소로 정할 수 있을지도 모르는 캠페인."""
    if c["site"] not in DETAIL_SITES or c.get("place") not in (None, NATIONWIDE):
        return False
    region = c.get("region") or ""
    rs = sido_of(region)
    vague = is_vague(region)
    return any(allowed(c, p, rs, vague) for p in places)


# ───────────────────────── 상세페이지 주소 확인 ─────────────────────────

ADDR_RE = re.compile(
    r"(서울특별시|서울시|서울|경기도|경기|인천광역시|인천|강원특별자치도|강원도|강원)\s+"
    r"[가-힣]{1,6}(?:시|군|구)(?:\s+[가-힣0-9]{1,10}(?:구|읍|면|동|로|길|리))*")


def addresses(html):
    text = re.sub(r"<script.*?</script>|<style.*?</style>", " ", html, flags=re.S | re.I)
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"\s+", " ", text)
    return sorted({m.group(0) for m in ADDR_RE.finditer(text)})


def check_details(items, places, limit):
    """지역을 정하지 못한 방문형 캠페인의 상세페이지에서 주소를 찾아본다.
    한 번 본 페이지는 data/detail_cache.json 에 저장해 다시 요청하지 않는다."""
    from scrapers.common import get

    cache = json.loads(DETAIL_CACHE.read_text(encoding="utf-8")) if DETAIL_CACHE.exists() else {}
    todo = [c for c in items if needs_detail(c, places)]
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
        place, why = locate(c, places)
        if place:
            c["place"], c["why"] = place, why
    DETAIL_CACHE.write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")
    print(f"   상세페이지 확인: 대상 {len(todo)}건, 새로 확인 {fetched}건")


# ───────────────────────── 분류 ─────────────────────────

def channels(c):
    return {x.strip() for x in (c.get("channel") or "").split(",") if x.strip()}


def channel_ok(c, allowed_ch):
    ch = channels(c)
    return not ch or bool(ch & set(allowed_ch))  # 채널 정보가 없으면 일단 보여줌


def classify(items, cfg):
    v, d, p = cfg["방문형"], cfg["배송형"], cfg["기자단"]
    kws = v["키워드"]
    # 키워드 지역 목록에 쓰인 지역만 판정 대상으로
    used = {r for k in kws.values() for r in k["지역"]}
    places = [pl for pl in parse_places(v["지역_정보"]) if pl["key"] in used]
    missing = used - {pl["key"] for pl in places}
    if missing:
        print(f"   [경고] 지역_정보에 없는 지역: {', '.join(sorted(missing))}")

    visits = []
    for c in items:
        if c.get("type") != "방문" or not channel_ok(c, v["채널"]) or "[배송]" in (c.get("title") or ""):
            continue
        kw = keyword_of(c, v)
        if not kw:
            continue
        c["kw"] = kw
        c["place"], c["why"] = locate(c, places)
        if not c["place"] and any(w in (c.get("region") or "") for w in ("전국", "전지역")):
            c["place"], c["why"] = NATIONWIDE, "전국"
        visits.append(c)
    check_details(visits, places, v.get("상세페이지_확인_최대", 150))

    out = []
    for c in visits:
        pl = c.get("place")
        if pl in kws[c["kw"]]["지역"] or (pl == NATIONWIDE and v.get("전국_포함", True)):
            out.append({**c, "group": c["kw"]})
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


def build_html(items, status, first_run, cfg):
    tpl = (BASE / "template.html").read_text(encoding="utf-8")
    v = cfg["방문형"]
    keywords = [{"name": k, "regions": kv["지역"] + ([NATIONWIDE] if v.get("전국_포함", True) else [])}
                for k, kv in v["키워드"].items()]
    payload = {
        "app": APP_NAME,
        "keywords": keywords,
        "login_keep": cfg.get("로그인_유지", {}).get("주소", {}),
        "my_default": cfg.get("내_분류_기본값", {}),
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
    out = build_html(items, status, first_run, cfg)
    print(f"\n완료: 전체 {len(raw)}건 중 조건에 맞는 {len(items)}건 → {out}")
    if "--no-open" not in sys.argv:
        webbrowser.open(out.as_uri())


if __name__ == "__main__":
    main()
