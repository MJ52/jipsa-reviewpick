"""모든 사이트 수집기가 함께 쓰는 도구."""
import time
import requests

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/130.0 Safari/537.36")

_session = requests.Session()
_session.headers.update({"User-Agent": UA, "Accept-Language": "ko-KR,ko;q=0.9"})


def get(url, delay=1.0, **kw):
    """서버 부담을 줄이려고 요청마다 잠깐 쉬고 가져온다."""
    time.sleep(delay)
    # (접속 대기, 응답 대기) — 접속이 막힌 사이트에서 오래 멈추지 않도록 접속 대기는 10초
    read = kw.pop("timeout", 20)
    read = read[1] if isinstance(read, tuple) else read
    for attempt in range(3):  # 서버가 연결을 끊으면 잠깐 쉬었다가 최대 3번까지 다시 시도
        try:
            r = _session.get(url, timeout=(10, read), **kw)
            r.raise_for_status()
            break
        except requests.ConnectTimeout:
            raise  # 접속 자체가 안 되면 다시 해도 소용없다
        except (requests.ConnectionError, requests.Timeout):
            if attempt == 2:
                raise
            time.sleep(5 * (attempt + 1))
            read = max(read, 120)
    if not r.encoding or r.encoding.lower() == "iso-8859-1":
        r.encoding = r.apparent_encoding
    return r


def campaign(site, id, title, url, type, channel, region="", category="",
             reward=None, deadline="", image=""):
    """캠페인 한 건의 표준 형태.

    type    : "방문" | "배송" | "기자단" | "기타"
    channel : "블로그" | "클립" | "구매평" | "인스타" | "유튜브" | "릴스" | "기타" ...
              (여러 채널이면 "블로그,클립" 처럼 쉼표로)
    region  : 사이트에 표시된 지역/주소 원문 (예: "서울 강남구", "경기 가평")
    category: 사이트 카테고리 원문 (예: "맛집", "유아동", "식품")
    reward  : 원 단위 정수 (원고료·포인트·제공가 등 사이트가 보여주는 금액), 없으면 None
    deadline: 모집 마감일 원문 또는 "YYYY-MM-DD"
    """
    return {
        "site": site, "id": str(id), "title": (title or "").strip(), "url": url,
        "type": type, "channel": channel, "region": (region or "").strip(),
        "category": (category or "").strip(), "reward": reward,
        "deadline": (deadline or "").strip(), "image": image,
    }
