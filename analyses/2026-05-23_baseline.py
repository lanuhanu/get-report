"""라누하누 종합 베이스라인 — 2026-05-23.

회원/상품/주문/SEO 한 번에 점검.
출력: 콘솔 + 원시 데이터는 data/raw/ 에 저장.
"""

from __future__ import annotations

import base64
import io
import json
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

ROOT = Path(__file__).resolve().parents[1]
ENV = ROOT / ".env"

env: dict[str, str] = {}
for line in ENV.read_text(encoding="utf-8").splitlines():
    if "=" in line and not line.strip().startswith("#"):
        k, _, v = line.partition("=")
        env[k.strip()] = v.strip()

MALL = env["CAFE24_MALL_ID"]
CID = env["CAFE24_CLIENT_ID"]
CSEC = env["CAFE24_CLIENT_SECRET"]
RTOKEN = env["CAFE24_REFRESH_TOKEN"]


def refresh_access_token() -> str:
    basic = base64.b64encode(f"{CID}:{CSEC}".encode()).decode()
    req = urllib.request.Request(
        f"https://{MALL}.cafe24api.com/api/v2/oauth/token",
        data=urllib.parse.urlencode(
            {"grant_type": "refresh_token", "refresh_token": RTOKEN}
        ).encode(),
        headers={
            "Authorization": f"Basic {basic}",
            "Content-Type": "application/x-www-form-urlencoded",
        },
    )
    with urllib.request.urlopen(req, timeout=30) as r:
        tk = json.loads(r.read().decode())
    text = ENV.read_text(encoding="utf-8")
    text = re.sub(
        r"^CAFE24_REFRESH_TOKEN=.*$",
        f"CAFE24_REFRESH_TOKEN={tk['refresh_token']}",
        text,
        count=1,
        flags=re.MULTILINE,
    )
    ENV.write_text(text, encoding="utf-8")
    return tk["access_token"]


ACCESS = refresh_access_token()


def api(path: str, params: dict | None = None) -> tuple[int, dict | str]:
    q = "?" + urllib.parse.urlencode(params) if params else ""
    req = urllib.request.Request(
        f"https://{MALL}.cafe24api.com/api/v2/admin/{path}{q}",
        headers={"Authorization": f"Bearer {ACCESS}"},
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode()


def fetch_all(path: str, params: dict, key: str, max_pages: int = 30) -> list:
    items: list = []
    params = dict(params or {})
    params.setdefault("limit", 100)
    offset = 0
    for _ in range(max_pages):
        params["offset"] = offset
        s, d = api(path, params)
        if s != 200 or not isinstance(d, dict):
            break
        batch = d.get(key, [])
        if not batch:
            break
        items.extend(batch)
        if len(batch) < params["limit"]:
            break
        offset += params["limit"]
        time.sleep(0.25)
    return items


# Regex patterns (triple-quoted raw strings handle both ' and " cleanly)
RE_TITLE = re.compile(r"""<title[^>]*>([^<]+)</title>""", re.I | re.S)
RE_META_DESC = re.compile(
    r"""<meta[^>]+name=["']description["'][^>]+content=["']([^"']+)["']""", re.I
)
RE_META_KW = re.compile(
    r"""<meta[^>]+name=["']keywords["'][^>]+content=["']([^"']+)["']""", re.I
)
RE_VIEWPORT = re.compile(
    r"""<meta[^>]+name=["']viewport["'][^>]+content=["']([^"']+)["']""", re.I
)
RE_OG_TITLE = re.compile(
    r"""<meta[^>]+property=["']og:title["'][^>]+content=["']([^"']+)["']""", re.I
)
RE_OG_DESC = re.compile(
    r"""<meta[^>]+property=["']og:description["'][^>]+content=["']([^"']+)["']""", re.I
)
RE_OG_IMAGE = re.compile(
    r"""<meta[^>]+property=["']og:image["'][^>]+content=["']([^"']+)["']""", re.I
)
RE_CANONICAL = re.compile(
    r"""<link[^>]+rel=["']canonical["'][^>]+href=["']([^"']+)["']""", re.I
)
RE_LASTMOD = re.compile(r"""<lastmod>([^<]+)</lastmod>""", re.I)
RE_H1 = re.compile(r"""<h1[^>]*>(.*?)</h1>""", re.I | re.S)
RE_LDJSON = re.compile(
    r"""<script[^>]*type=["']application/ld\+json["'][^>]*>(.*?)</script>""",
    re.I | re.S,
)


def x(body: str, regex: re.Pattern) -> str | None:
    m = regex.search(body)
    return m.group(1).strip()[:200] if m else None


def fetch_page(url: str, timeout: int = 15) -> tuple[int | None, str]:
    try:
        req = urllib.request.Request(
            url, headers={"User-Agent": "Mozilla/5.0 (baseline-check)"}
        )
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", errors="replace")
    except Exception as e:
        return None, str(e)


print("=" * 70)
print("라누하누 종합 베이스라인 — 2026-05-23")
print("=" * 70)

# ============================================================
# A. 상품 카탈로그
# ============================================================
print("\n[A] 상품 카탈로그")
products = fetch_all(
    "products",
    {
        "fields": "product_no,product_name,price,retail_price,display,selling,product_tag,manufacturer_name"
    },
    "products",
)
print(f"   가져온 상품: {len(products)}개")

prices: list[float] = []
for p in products:
    try:
        prices.append(float(p.get("price") or 0))
    except (TypeError, ValueError):
        pass
prices.sort()
if prices:
    n = len(prices)
    avg = sum(prices) / n
    median = prices[n // 2]
    p25, p75 = prices[n // 4], prices[3 * n // 4]
    print(
        f"   가격: 평균 W{avg:,.0f}  중앙값 W{median:,.0f}  Q1 W{p25:,.0f}  "
        f"Q3 W{p75:,.0f}  최저 W{min(prices):,.0f}  최고 W{max(prices):,.0f}"
    )

display_cnt = Counter(p.get("display") for p in products)
selling_cnt = Counter(p.get("selling") for p in products)
print(f"   진열(display) T/F: {dict(display_cnt)}")
print(f"   판매(selling) T/F: {dict(selling_cnt)}")

(ROOT / "data" / "raw").mkdir(parents=True, exist_ok=True)
out = ROOT / "data" / "raw" / f"products_{date.today().isoformat()}.json"
out.write_text(json.dumps(products, ensure_ascii=False, indent=2), encoding="utf-8")
print(f"   저장: {out.relative_to(ROOT)}")

# ============================================================
# B. 주문 상세 (최근 3개월: 2026-03~05)
# ============================================================
print("\n[B] 주문 상세 — 최근 3개월")
months = [
    ("2026-03-01", "2026-03-31"),
    ("2026-04-01", "2026-04-30"),
    ("2026-05-01", "2026-05-23"),
]
recent_orders: list = []
order_fields = (
    "order_id,order_date,payment_amount,actual_payment_amount,"
    "order_price_amount,payment_status,order_status,member_id,canceled"
)
for start, end in months:
    orders = fetch_all(
        "orders",
        {"start_date": start, "end_date": end, "fields": order_fields},
        "orders",
    )
    recent_orders.extend(orders)
    print(f"   {start}~{end}: {len(orders)}건")

print(f"\n   총 {len(recent_orders)}건 분석")
rev = defaultdict(lambda: {"count": 0, "gross": 0.0, "paid": 0.0})
for o in recent_orders:
    mo = (o.get("order_date") or "")[:7]
    rev[mo]["count"] += 1
    try:
        rev[mo]["gross"] += float(o.get("order_price_amount") or 0)
    except (TypeError, ValueError):
        pass
    try:
        rev[mo]["paid"] += float(o.get("actual_payment_amount") or 0)
    except (TypeError, ValueError):
        pass

print(f"\n   {'월':<10}{'건수':>6}{'총주문액':>18}{'실결제액':>18}{'AOV':>14}")
for mo in sorted(rev):
    s = rev[mo]
    aov = s["paid"] / s["count"] if s["count"] else 0
    print(
        f"   {mo:<10}{s['count']:>6}  W{s['gross']:>14,.0f}  "
        f"W{s['paid']:>14,.0f}  W{aov:>10,.0f}"
    )

status_cnt = Counter(o.get("order_status") for o in recent_orders)
pay_cnt = Counter(o.get("payment_status") for o in recent_orders)
cancel_cnt = Counter(o.get("canceled") for o in recent_orders)
print(f"\n   주문 상태 분포: {dict(status_cnt)}")
print(f"   결제 상태 분포: {dict(pay_cnt)}")
print(f"   취소 여부: {dict(cancel_cnt)}")

out = ROOT / "data" / "raw" / "orders_2026-03_to_05.json"
out.write_text(
    json.dumps(recent_orders, ensure_ascii=False, indent=2), encoding="utf-8"
)
print(f"   저장: {out.relative_to(ROOT)}")

# ============================================================
# C. 2026-01 이상치 정밀 조사
# ============================================================
print("\n[C] 2026-01 이상치 — 8건 정밀 조사")
jan = fetch_all(
    "orders",
    {"start_date": "2026-01-01", "end_date": "2026-01-31", "fields": order_fields},
    "orders",
)
print(f"   가져온: {len(jan)}건")
for o in jan:
    paid = float(o.get("actual_payment_amount") or 0)
    print(
        f"   {(o.get('order_date') or '')[:10]}  id={o.get('order_id')}  "
        f"paid=W{paid:>10,.0f}  status={o.get('order_status')}  "
        f"canceled={o.get('canceled')}"
    )
if jan:
    total = sum(float(o.get("actual_payment_amount") or 0) for o in jan)
    print(f"   1월 총 결제액: W{total:,.0f}")

# ============================================================
# D. SEO
# ============================================================
print("\n[D] SEO — lanuhanu.co.kr")

# robots.txt
s, body = fetch_page("https://lanuhanu.co.kr/robots.txt")
print(f"\n   robots.txt: HTTP {s}")
if s == 200:
    for line in body.strip().splitlines()[:20]:
        print(f"     {line}")
else:
    print(f"     [!] 비정상 응답")

# sitemap.xml
s, body = fetch_page("https://lanuhanu.co.kr/sitemap.xml")
print(f"\n   sitemap.xml: HTTP {s}")
if s == 200:
    url_count = body.count("<url>")
    last_mods = RE_LASTMOD.findall(body)
    print(f"     <url> 항목 수: {url_count}")
    if last_mods:
        print(f"     최신 lastmod: {max(last_mods)}")
        print(f"     최오래 lastmod: {min(last_mods)}")
else:
    print(f"     [!] 없거나 비표준 위치")

# Homepage meta
s, body = fetch_page("https://lanuhanu.co.kr/")
print(f"\n   홈페이지: HTTP {s}")
if s == 200:
    print(f"     title:       {x(body, RE_TITLE)}")
    print(f"     description: {x(body, RE_META_DESC)}")
    print(f"     keywords:    {x(body, RE_META_KW)}")
    print(f"     og:title:    {x(body, RE_OG_TITLE)}")
    print(f"     og:desc:     {x(body, RE_OG_DESC)}")
    print(f"     og:image:    {x(body, RE_OG_IMAGE)}")
    print(f"     canonical:   {x(body, RE_CANONICAL)}")
    print(f"     viewport:    {x(body, RE_VIEWPORT)}")
    h1s = RE_H1.findall(body)
    print(f"     <h1> 태그 수: {len(h1s)}")

# Sample product page
if products:
    p = products[0]
    pno = p.get("product_no")
    pname = p.get("product_name") or "?"
    url = f"https://lanuhanu.co.kr/product/detail.html?product_no={pno}"
    s, body = fetch_page(url)
    print(f"\n   샘플 상품 ({pname[:30]}): HTTP {s}")
    if s == 200:
        print(f"     URL:         {url}")
        print(f"     title:       {x(body, RE_TITLE)}")
        print(f"     description: {x(body, RE_META_DESC)}")
        print(f"     og:title:    {x(body, RE_OG_TITLE)}")
        print(f"     og:image:    {x(body, RE_OG_IMAGE)}")
        schema = RE_LDJSON.findall(body)
        print(f"     Schema.org ld+json 블록 수: {len(schema)}")

print("\n" + "=" * 70)
print("완료. 원시 데이터: data/raw/")
print("=" * 70)
