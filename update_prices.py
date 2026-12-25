"""warframe.market 시세를 받아 prices.json 을 만든다. GitHub Actions 가 6시간마다 실행."""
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

def history(slug):
    """최근 7일 거래: {랭크: (거래량, 거래가)}. 옛 v1 통계 주소라 없어질 수 있음."""
    d = get(f"/v1/items/{slug}/statistics")
    rows = ((d or {}).get("payload") or {}).get("statistics_closed", {}).get("90days", [])
    since = (NOW - timedelta(days=8)).strftime("%Y-%m-%d")
    out = {}
    for r in sorted(rows, key=lambda r: r["datetime"]):
        if r["datetime"][:10] >= since:
            v = out.setdefault(r.get("mod_rank", 0), [0, []])
            v[0] += r["volume"]
            v[1].append(r["median"])
    return {k: (v[0], round(sorted(v[1])[len(v[1]) // 2])) for k, v in out.items()}

def name(i):
    n = i.get("i18n", {})
    return (n.get("ko") or n.get("en") or {}).get("name") or i["slug"]

def main():
    data = (get("/v2/items") or {}).get("data")
    if not data:
        sys.exit("품목 목록을 받지 못했습니다.")
    out = {"updated": NOW.isoformat(), "items": [], "sets": {}, "arcanes": [], "mods": []}
    for i in data:
        tags, slug = set(i.get("tags", [])), i["slug"]
        if "arcane_enhancement" in tags:
            m = i.get("maxRank") or 0
            h = history(slug)
            v0, s0 = h.get(0, (0, None))
            vm, sm = h.get(m, (0, None)) if m else (0, None)
            p0 = lowest(slug, 0 if m else None)
            pm = lowest(slug, m) if m else None
            out["arcanes"].append({"n": name(i), "m": m, "p0": p0 or s0, "pm": pm or sm, "v0": v0, "vm": vm})
        elif "mod" in tags and "set" not in tags:
            m = i.get("maxRank") or 0
            h = history(slug)
            v0, s0 = h.get(0, (0, None))
            vm, sm = h.get(m, (0, None)) if m else (0, None)
            out["mods"].append({"n": name(i), "m": m, "p0": s0, "pm": sm, "v0": v0, "vm": vm})
        elif "prime" in tags:
            if "set" in tags:
                p = lowest(slug)
                if p:
                    out["sets"][name(i).split(" 프라임")[0]] = p
            else:
                out["items"].append({"name": name(i), "price": lowest(slug)})
    print({k: len(out[k]) for k in ("items", "sets", "arcanes", "mods")}, "요청", calls, "실패", fails)
    # 많이 실패하면 저장하지 않는다 (기존 페이지가 그대로 남음)
    if fails > calls * 0.2 or not (out["items"] and out["arcanes"] and out["mods"]):
        sys.exit("받은 자료가 부족해 갱신을 건너뜁니다.")
    with open("prices.json", "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, separators=(",", ":"))

if __name__ == "__main__":
    main()
