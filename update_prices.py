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

def fair(prices, now=None):
    """판매가 목록에서 믿을 만한 최저가. now 는 최근 3일 거래가(없으면 None).
    혼자 터무니없이 싸게 올린 글(1플 등)은 빼고, 거래가보다 너무 비싸기만 하면 거래가를 쓴다."""
    prices = sorted(prices)
    if not prices:
        return now
    half = prices[len(prices) // 2]
    ok = [p for p in prices
          if not (p < half * 0.6 and half - p >= 3)
          and not (now and p < now * 0.5 and now - p >= 3)]
    if not ok:
        return now
    if now and ok[0] > now * 1.8 and ok[0] - now >= 4:
        return now
    return ok[0]

def lowest(slug, rank=None, now=None):
    """접속 중 판매자의 최저 판매가 (이상한 값 제외)"""
    q = "" if rank is None else f"?rank={rank}"
    d = get(f"/v2/orders/item/{slug}/top{q}")
    return fair([o["platinum"] for o in ((d or {}).get("data") or {}).get("sell", [])], now)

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
NONE = (0, None, None, None)

def mid(v):
    return round(sorted(v)[len(v) // 2])

def history(slug):
    """거래 기록(최대 90일). {랭크: (7일 거래량, 7일 거래가, 90일 거래가, 최근 3일 거래가)}. 월별 거래가는 MONTHS 에 쌓는다.
    옛 v1 통계 주소라 없어질 수 있음."""
    d = get(f"/v1/items/{slug}/statistics")
    rows = ((d or {}).get("payload") or {}).get("statistics_closed", {}).get("90days", [])
    since = (NOW - timedelta(days=8)).strftime("%Y-%m-%d")
    first = (NOW - timedelta(days=89)).strftime("%Y-%m-%d")
    fresh = (NOW - timedelta(days=4)).strftime("%Y-%m-%d")
    ranks = {}
    for r in rows:
        ranks.setdefault(r.get("mod_rank", 0), []).append(r)
    out = {}
    for k, rs in ranks.items():
        week = [r for r in rs if r["datetime"][:10] >= since]
        recent = [r["median"] for r in rs if r["datetime"][:10] >= fresh]
        months = {}
        for r in rs:
            months.setdefault(r["datetime"][:7], []).append(r["median"])
        old = MONTHS.setdefault(f"{slug}|{k}", {})
        for m, v in months.items():
            if m not in old or m + "-01" >= first:   # 앞이 잘린 달은 이미 적은 값을 둔다
                old[m] = mid(v)
        out[k] = (sum(r["volume"] for r in week),
                  mid([r["median"] for r in week]) if week else None,
                  mid([r["median"] for r in rs]) if len(rs) >= 15 else None,   # 거래한 날이 15일 미만이면 비교 안 함
                  mid(recent) if recent else None)
    return out

def name(i):
    n = i.get("i18n", {})
    return (n.get("ko") or n.get("en") or {}).get("name") or i["slug"]

def main():
    data = (get("/v2/items") or {}).get("data")
    if not data:
        sys.exit("품목 목록을 받지 못했습니다.")
    out = {"updated": NOW.isoformat(), "items": [], "sets": {}, "setstat": {}, "arcanes": [], "mods": [], "mr": {}}
    MONTHS.update(load_history())
    for i in data:
        tags, slug = set(i.get("tags", [])), i["slug"]
        if "arcane_enhancement" in tags:
            m = i.get("maxRank") or 0
            h = history(slug)
            v0, s0, a0, n0 = h.get(0, NONE)
            vm, sm, am, nm = h.get(m, NONE) if m else NONE
            p0 = lowest(slug, 0 if m else None, n0 or s0 or a0)
            pm = lowest(slug, m, nm or sm or am) if m else None
            out["arcanes"].append({"n": name(i), "m": m, "p0": p0 or s0, "pm": pm or sm, "v0": v0, "vm": vm,
                                   "s0": s0, "a0": a0, "sm": sm, "am": am})
        elif "mod" in tags and "set" not in tags:
            m = i.get("maxRank") or 0
            h = history(slug)
            v0, s0, a0, n0 = h.get(0, NONE)
            vm, sm, am, nm = h.get(m, NONE) if m else NONE
            out["mods"].append({"n": name(i), "m": m, "p0": n0 or s0, "pm": nm or sm, "v0": v0, "vm": vm,
                                "s0": s0, "a0": a0, "sm": sm, "am": am})
        elif "prime" in tags:
            if "set" in tags:
                v, s, a, n = history(slug).get(0, NONE)
                p = lowest(slug, None, n or s or a)
                if p and i.get("gameRef"):
                    out["mr"][i["gameRef"]] = {"p": p, "v": v, "g": slug, "s": 1}
                if p:
                    k = name(i).split(" 프라임")[0]
                    out["sets"][k] = p
                    out["setstat"][k] = {"v": v, "s": s, "a": a}
            else:
                v, s, a, n = history(slug).get(0, NONE)
                out["items"].append({"name": name(i), "price": lowest(slug, None, n or s or a), "v": v, "s": s, "a": a, "d": i.get("ducats")})
        elif "mod" not in tags and i.get("gameRef") and (
                ("set" in tags and tags & {"weapon", "warframe", "sentinel", "archwing"})
                or ("weapon" in tags and not tags & {"component", "blueprint"})):
            # 랭크업 탭용: 프리즈마·반달·신디케이트 등 프라임이 아닌 장비
            v, s, a, n = history(slug).get(0, NONE)
            p = lowest(slug, None, n or s or a)
            if p:
                out["mr"][i["gameRef"]] = {"p": p, "v": v, "g": slug, "s": int("set" in tags)}
    print({k: len(out[k]) for k in ("items", "sets", "arcanes", "mods", "mr")}, "요청", calls, "실패", fails)
    # 많이 실패하면 저장하지 않는다 (기존 페이지가 그대로 남음)
    if fails > calls * 0.2 or not (out["items"] and out["arcanes"] and out["mods"]):
        sys.exit("받은 자료가 부족해 갱신을 건너뜁니다.")
    with open("prices.json", "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, separators=(",", ":"))
    with open("history.json", "w", encoding="utf-8") as f:
        json.dump(MONTHS, f, separators=(",", ":"))

if __name__ == "__main__":
    main()
