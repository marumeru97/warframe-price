"""warframe.market 시세를 받아 prices.json 을 만든다. GitHub Actions 가 1시간마다 실행."""
import json, sys, time, urllib.request
from datetime import datetime, timedelta, timezone

API = "https://api.warframe.market"
NOW = datetime.now(timezone.utc)
calls = fails = 0
last = 0.0

def get(path, lang="ko"):
    global calls, fails, last
    calls += 1
    for attempt in range(4):
        time.sleep(max(0, last + 0.4 - time.time()))   # 초당 3회 제한보다 느리게
        last = time.time()
        req = urllib.request.Request(API + path, headers={
            "User-Agent": "wf-price-page/1.0", "Accept": "application/json",
            "Language": lang, "Platform": "pc", "Crossplay": "true"})
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return json.load(r)
        except Exception as e:
            err = e
            if getattr(e, "code", 0) == 404:
                break
            time.sleep(3 * (attempt + 1))
    fails += 1
    print("실패", path, err, flush=True)
    return None

def lowest(slug, rank=None):
    """접속 중 판매자의 최저 판매가"""
    q = "" if rank is None else f"?rank={rank}"
    d = get(f"/v2/orders/item/{slug}/top{q}")
    prices = [o["platinum"] for o in ((d or {}).get("data") or {}).get("sell", [])]
    return min(prices) if prices else None

HIST_URL = "https://marumeru97.github.io/warframe-price/history.json"

def load_history():
    """지난번에 올려 둔 월별 기록. 파일이 아직 없으면 빈 기록."""
    for attempt in range(4):
        try:
            with urllib.request.urlopen(HIST_URL, timeout=30) as r:
                return json.load(r)
        except Exception as e:
            if getattr(e, "code", 0) == 404:
                return {}
            err = e
            time.sleep(3 * (attempt + 1))
    sys.exit(f"월별 기록을 못 읽었습니다. 기록을 지키려고 이번 갱신은 건너뜁니다: {err}")

MONTHS = {}

def mid(v):
    return round(sorted(v)[len(v) // 2])

def history(slug):
    """거래 기록(최대 90일). {랭크: (7일 거래량, 7일 거래가, 90일 거래가)}. 월별 거래가는 MONTHS 에 쌓는다.
    옛 v1 통계 주소라 없어질 수 있음."""
    d = get(f"/v1/items/{slug}/statistics")
    rows = ((d or {}).get("payload") or {}).get("statistics_closed", {}).get("90days", [])
    since = (NOW - timedelta(days=8)).strftime("%Y-%m-%d")
    first = (NOW - timedelta(days=89)).strftime("%Y-%m-%d")
    ranks = {}
    for r in rows:
        ranks.setdefault(r.get("mod_rank", 0), []).append(r)
    out = {}
    for k, rs in ranks.items():
        week = [r for r in rs if r["datetime"][:10] >= since]
        months = {}
        for r in rs:
            months.setdefault(r["datetime"][:7], []).append(r["median"])
        old = MONTHS.setdefault(f"{slug}|{k}", {})
        for m, v in months.items():
            if m not in old or m + "-01" >= first:   # 앞이 잘린 달은 이미 적은 값을 둔다
                old[m] = mid(v)
        out[k] = (sum(r["volume"] for r in week),
                  mid([r["median"] for r in week]) if week else None,
                  mid([r["median"] for r in rs]) if len(rs) >= 15 else None)   # 거래한 날이 15일 미만이면 비교 안 함
    return out

def name(i):
    n = i.get("i18n", {})
    return (n.get("ko") or n.get("en") or {}).get("name") or i["slug"]

def main():
    data = (get("/v2/items") or {}).get("data")
    if not data:
        sys.exit("품목 목록을 받지 못했습니다.")
    out = {"updated": NOW.isoformat(), "items": [], "sets": {}, "setstat": {}, "arcanes": [], "mods": []}
    MONTHS.update(load_history())
    for i in data:
        tags, slug = set(i.get("tags", [])), i["slug"]
        if "arcane_enhancement" in tags:
            m = i.get("maxRank") or 0
            h = history(slug)
            v0, s0, a0 = h.get(0, (0, None, None))
            vm, sm, am = h.get(m, (0, None, None)) if m else (0, None, None)
            p0 = lowest(slug, 0 if m else None)
            pm = lowest(slug, m) if m else None
            out["arcanes"].append({"n": name(i), "m": m, "p0": p0 or s0, "pm": pm or sm, "v0": v0, "vm": vm,
                                   "s0": s0, "a0": a0, "sm": sm, "am": am})
        elif "mod" in tags and "set" not in tags:
            m = i.get("maxRank") or 0
            h = history(slug)
            v0, s0, a0 = h.get(0, (0, None, None))
            vm, sm, am = h.get(m, (0, None, None)) if m else (0, None, None)
            out["mods"].append({"n": name(i), "m": m, "p0": s0, "pm": sm, "v0": v0, "vm": vm,
                                "s0": s0, "a0": a0, "sm": sm, "am": am})
        elif "prime" in tags:
            if "set" in tags:
                p = lowest(slug)
                if p:
                    k = name(i).split(" 프라임")[0]
                    v, s, a = history(slug).get(0, (0, None, None))
                    out["sets"][k] = p
                    out["setstat"][k] = {"v": v, "s": s, "a": a}
            else:
                v, s, a = history(slug).get(0, (0, None, None))
                out["items"].append({"name": name(i), "price": lowest(slug), "v": v, "s": s, "a": a, "d": i.get("ducats")})
    print({k: len(out[k]) for k in ("items", "sets", "arcanes", "mods")}, "요청", calls, "실패", fails)
    # 많이 실패하면 저장하지 않는다 (기존 페이지가 그대로 남음)
    if fails > calls * 0.2 or not (out["items"] and out["arcanes"] and out["mods"]):
        sys.exit("받은 자료가 부족해 갱신을 건너뜁니다.")
    with open("prices.json", "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, separators=(",", ":"))
    with open("history.json", "w", encoding="utf-8") as f:
        json.dump(MONTHS, f, separators=(",", ":"))

if __name__ == "__main__":
    main()
