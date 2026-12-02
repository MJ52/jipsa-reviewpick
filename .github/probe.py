"""해외(GitHub) 서버에서 각 사이트가 어떻게 응답하는지 점검."""
import time
import requests

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/130.0 Safari/537.36")
s = requests.Session()
s.headers.update({"User-Agent": UA, "Accept-Language": "ko-KR,ko;q=0.9"})


def probe(name, method, url, **kw):
    t = time.time()
    try:
        r = s.request(method, url, timeout=(10, 90), **kw)
        body = r.content
        print(f"{name}: {r.status_code} {len(body)}B {time.time()-t:.1f}s | {body[:150]!r}", flush=True)
    except Exception as e:
        print(f"{name}: ERROR {type(e).__name__} {time.time()-t:.1f}s | {e}"[:300], flush=True)
    time.sleep(1)


probe("모블 홈", "GET", "https://www.modublog.co.kr/")
probe("모블 목록", "POST", "https://www.modublog.co.kr/product_skin_ajax/ajax_list.php",
      data={"list": 0, "list_num": 30}, headers={"Referer": "https://www.modublog.co.kr/product/",
                                                  "X-Requested-With": "XMLHttpRequest"})
probe("강남맛집 홈", "GET", "https://xn--939au0g4vj8sq.net/")
probe("강남맛집 100", "GET", "https://xn--939au0g4vj8sq.net/theme/go/_list_cmp_tpl.php?ca=2005&rpage=0&row_num=100")
probe("강남맛집 500", "GET", "https://xn--939au0g4vj8sq.net/theme/go/_list_cmp_tpl.php?ca=2005&rpage=0&row_num=500")
probe("디너 경기 10", "GET", "https://dinnerqueen.net/taste?ct=지역&area1=경기&area2=전체&lpage=10")
probe("디너 경기 p2", "GET", "https://dinnerqueen.net/taste?ct=지역&area1=경기&area2=전체&page=2")
