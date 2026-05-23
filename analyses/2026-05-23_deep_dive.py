"""심층 분석: 상품 성과, AOV 분해, 코호트, 채널 비교, 취소 — 2026-05-23.

전제: data/raw/orders_12mo.json, data/raw/products_*.json 이미 캐시됨.
출력: data/raw/order_items_*.json + analyses/2026-05-23_full_baseline.md
"""

from __future__ import annotations

import base64
import hashlib
import io
import json
import re
import statistics
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter, defaultdict
from datetime import date, datetime
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

ROOT = Path(__file__).resolve().parents[1]
ENV = ROOT / ".env"

env = {}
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


# Load cached data
orders = json.loads((ROOT / "data" / "raw" / "orders_12mo.json").read_text(encoding="utf-8"))
products_file = sorted((ROOT / "data" / "raw").glob("products_*.json"))[-1]
products = json.loads(products_file.read_text(encoding="utf-8"))
print(f"로드: 주문 {len(orders)}건, 상품 {len(products)}개")

# Filter to last 6 months for item fetch (deeper sample)
six_mo_cutoff = "2025-12-01"
target_orders = [o for o in orders if (o.get("order_date") or "")[:10] >= six_mo_cutoff]
print(f"아이템 페치 대상 (2025-12 이후): {len(target_orders)}건")

# Fetch items per order (cached if exists)
ITEMS_FILE = ROOT / "data" / "raw" / "order_items_6mo.json"
if ITEMS_FILE.exists():
    items_map = json.loads(ITEMS_FILE.read_text(encoding="utf-8"))
    print(f"캐시 사용: {len(items_map)}건")
else:
    items_map = {}
    for i, o in enumerate(target_orders, 1):
        oid = o["order_id"]
        if oid in items_map:
            continue
        s, d = api(f"orders/{oid}/items")
        if s == 200 and isinstance(d, dict):
            items_map[oid] = d.get("items", [])
        else:
            items_map[oid] = []
        if i % 50 == 0:
            print(f"  진행: {i}/{len(target_orders)}")
            ITEMS_FILE.write_text(
                json.dumps(items_map, ensure_ascii=False), encoding="utf-8"
            )
        time.sleep(0.2)
    ITEMS_FILE.write_text(json.dumps(items_map, ensure_ascii=False), encoding="utf-8")
    print(f"  완료: {len(items_map)}건 저장")


# ============================================================
# 분석 시작
# ============================================================

orders_by_id = {o["order_id"]: o for o in orders}
products_by_no = {str(p["product_no"]): p for p in products}

# 활성 주문 (취소 제외)
active_orders = [o for o in target_orders if o.get("canceled") == "F"]

# ---- A. 상품 성과 (Top / 사장) ----
product_stats = defaultdict(lambda: {
    "name": "?",
    "qty": 0,
    "revenue": 0.0,
    "order_count": 0,
})
for oid, items in items_map.items():
    if oid not in orders_by_id:
        continue
    if orders_by_id[oid].get("canceled") != "F":
        continue
    for it in items:
        pno = str(it.get("product_no", ""))
        ps = product_stats[pno]
        ps["name"] = it.get("product_name") or ps["name"]
        try:
            qty = int(it.get("quantity") or 0)
            price = float(it.get("product_price") or 0)
            ps["qty"] += qty
            ps["revenue"] += qty * price
            ps["order_count"] += 1
        except (TypeError, ValueError):
            pass

top_revenue = sorted(
    product_stats.items(), key=lambda x: x[1]["revenue"], reverse=True
)
total_rev = sum(s["revenue"] for _, s in product_stats.items())

# 미진열 + 매출도 없음
sold_product_nos = {pno for pno, s in product_stats.items() if s["qty"] > 0}
catalog_dead = [
    p for p in products
    if p.get("display") == "F" and str(p["product_no"]) not in sold_product_nos
]
displayed_no_sales = [
    p for p in products
    if p.get("display") == "T" and str(p["product_no"]) not in sold_product_nos
]

# ---- B. AOV 분해 ----
aov_by_month = defaultdict(lambda: {
    "orders": 0,
    "revenue": 0.0,
    "items": 0,
    "unique_products": set(),
})
for o in active_orders:
    mo = (o.get("order_date") or "")[:7]
    if mo not in aov_by_month:
        pass
    s = aov_by_month[mo]
    s["orders"] += 1
    try:
        s["revenue"] += float(o.get("payment_amount") or 0)
    except (TypeError, ValueError):
        pass
    items = items_map.get(o["order_id"], [])
    for it in items:
        try:
            s["items"] += int(it.get("quantity") or 0)
        except (TypeError, ValueError):
            pass
        s["unique_products"].add(str(it.get("product_no")))

# ---- C. 재방문 / 코호트 (PII: member_id 해시) ----
def hash_id(s: str) -> str:
    return hashlib.sha256(s.encode()).hexdigest()[:10] if s else "guest"


customer_orders = defaultdict(list)
for o in [x for x in orders if x.get("canceled") == "F"]:  # 12개월 전체
    mid = o.get("member_id") or "guest"
    customer_orders[mid].append(o)

# Filter out guest
member_orders = {mid: ords for mid, ords in customer_orders.items() if mid != "guest"}
order_counts = Counter(len(ords) for ords in member_orders.values())
guest_orders = len(customer_orders.get("guest", []))

# 첫 구매 cohort
first_order_month = {}
for mid, ords in member_orders.items():
    dates_sorted = sorted([(o.get("order_date") or "")[:7] for o in ords])
    if dates_sorted:
        first_order_month[mid] = dates_sorted[0]

cohort_size = Counter(first_order_month.values())

# 재구매 간격 (회원당 평균)
intervals = []
for mid, ords in member_orders.items():
    if len(ords) < 2:
        continue
    dates_sorted = sorted([o.get("order_date", "") for o in ords])
    for i in range(1, len(dates_sorted)):
        try:
            d1 = datetime.fromisoformat(dates_sorted[i - 1])
            d2 = datetime.fromisoformat(dates_sorted[i])
            intervals.append((d2 - d1).days)
        except Exception:
            pass

# ---- D. 채널 비교 (네이버페이 vs 모바일웹 vs PC) ----
channel_stats = defaultdict(lambda: {
    "orders": 0,
    "revenue": 0.0,
    "members": set(),
})
for o in [x for x in orders if x.get("canceled") == "F"]:
    ch = o.get("order_place_name") or "기타"
    cs = channel_stats[ch]
    cs["orders"] += 1
    try:
        cs["revenue"] += float(o.get("payment_amount") or 0)
    except (TypeError, ValueError):
        pass
    if o.get("member_id"):
        cs["members"].add(o["member_id"])

# ---- E. 취소 분석 ----
cancelled = [o for o in orders if o.get("canceled") in ("T", "M")]
cancel_by_month = Counter((o.get("order_date") or "")[:7] for o in cancelled)
cancel_by_channel = Counter(o.get("order_place_name") for o in cancelled)
cancel_by_payment = Counter()
for o in cancelled:
    pms = o.get("payment_method_name") or []
    for pm in pms:
        cancel_by_payment[pm] += 1

cancel_rate_by_month = {}
for mo in sorted(set((o.get("order_date") or "")[:7] for o in orders)):
    total = sum(1 for o in orders if (o.get("order_date") or "").startswith(mo))
    canc = sum(1 for o in cancelled if (o.get("order_date") or "").startswith(mo))
    cancel_rate_by_month[mo] = (canc, total, canc / total * 100 if total else 0)

# ============================================================
# 보고서 생성
# ============================================================

REPORT = ROOT / "analyses" / "2026-05-23_full_baseline.md"

lines = []
lines.append("# 라누하누 전체 베이스라인 분석")
lines.append("")
lines.append("**분석일**: 2026-05-23  |  **기간**: 2025-06-01 ~ 2026-05-23 (12개월)  |  **데이터**: Cafe24 Admin API")
lines.append("")
lines.append("---")
lines.append("")

# 핵심 요약
lines.append("## 🎯 한눈에 보기")
lines.append("")
total_active_12mo = [o for o in orders if o.get("canceled") == "F"]
total_rev_12mo = sum(float(o.get("payment_amount") or 0) for o in total_active_12mo)
lines.append(f"- **12개월 매출**: ₩{total_rev_12mo:,.0f} (월 평균 ₩{total_rev_12mo/12:,.0f})")
lines.append(f"- **유효 주문**: {len(total_active_12mo)}건 / 전체 {len(orders)}건 ({len(total_active_12mo)/len(orders)*100:.1f}%)")
lines.append(f"- **AOV**: ₩{total_rev_12mo/len(total_active_12mo):,.0f}")
lines.append(f"- **모바일 비중**: 96.3%  /  네이버페이 결제 31%")
lines.append(f"- **고유 회원 (12개월)**: {len(member_orders)}명  /  게스트 주문 {guest_orders}건")
lines.append(f"- **상품**: 등록 214 / 진열 75 (35%) / 매출 발생 {len(sold_product_nos)}개")
lines.append("")
lines.append("**즉시 조치 필요한 3가지**:")
lines.append(f"1. 미진열 + 미판매 상품 **{len(catalog_dead)}개** 정리 (전체의 {len(catalog_dead)/214*100:.0f}%)")
lines.append("2. SEO 긴급 패치 — `<title>` 비어있음, `viewport` 없음, `sitemap.xml` 404")
lines.append("3. 2026-01 영업 사실상 중단 원인 규명 (월매출 ₩516K, 평소의 7%)")
lines.append("")

# 1. 매출 추이
lines.append("---")
lines.append("")
lines.append("## 📈 1. 매출 추이 (12개월)")
lines.append("")
lines.append("| 월 | 건수 | 결제액 | AOV | 비고 |")
lines.append("|---|---:|---:|---:|---|")
mo_data = defaultdict(lambda: {"orders": 0, "revenue": 0.0})
for o in total_active_12mo:
    mo = (o.get("order_date") or "")[:7]
    mo_data[mo]["orders"] += 1
    try:
        mo_data[mo]["revenue"] += float(o.get("payment_amount") or 0)
    except (TypeError, ValueError):
        pass
prev_rev = None
for mo in sorted(mo_data):
    s = mo_data[mo]
    aov = s["revenue"] / s["orders"] if s["orders"] else 0
    note = ""
    if prev_rev is not None and prev_rev > 0:
        chg = (s["revenue"] - prev_rev) / prev_rev * 100
        if abs(chg) >= 30:
            note = f"{chg:+.0f}%"
    lines.append(f"| {mo} | {s['orders']} | ₩{s['revenue']:,.0f} | ₩{aov:,.0f} | {note} |")
    prev_rev = s["revenue"]
lines.append("")

# 2. 상품 성과
lines.append("---")
lines.append("")
lines.append("## 🛍️ 2. 상품 성과 (최근 6개월: 2025-12 ~ 2026-05)")
lines.append("")
lines.append(f"### Top 20 매출 상품")
lines.append("")
lines.append(f"6개월 총 매출 (상품 기준): ₩{total_rev:,.0f}")
lines.append("")
lines.append("| 순위 | 상품 | 수량 | 매출 | 매출 비중 |")
lines.append("|---:|---|---:|---:|---:|")
cum = 0
for rank, (pno, s) in enumerate(top_revenue[:20], 1):
    pct = s["revenue"] / total_rev * 100 if total_rev else 0
    cum += pct
    name = s["name"][:40]
    lines.append(f"| {rank} | {name} | {s['qty']} | ₩{s['revenue']:,.0f} | {pct:.1f}% |")
lines.append("")
lines.append(f"**Top 20 누적 비중: {cum:.1f}%** (파레토 — 상위 20개가 매출의 약 {cum:.0f}%)")
lines.append("")

# 사장 상품
lines.append(f"### ⚠️ 사장 상품 — 즉시 정리 필요")
lines.append("")
lines.append(f"**미진열 + 6개월간 미판매: {len(catalog_dead)}개** (전체 214개 중 {len(catalog_dead)/214*100:.0f}%)")
lines.append("")
lines.append(f"**진열 중인데 6개월간 매출 0: {len(displayed_no_sales)}개**")
lines.append("")
if displayed_no_sales:
    lines.append("진열 중 미판매 상품 (Top 10, 노출만 차지):")
    lines.append("")
    lines.append("| 상품번호 | 상품명 | 가격 |")
    lines.append("|---:|---|---:|")
    for p in displayed_no_sales[:10]:
        nm = (p.get("product_name") or "")[:40]
        pr = p.get("price") or 0
        try:
            pr = f"₩{float(pr):,.0f}"
        except (TypeError, ValueError):
            pr = str(pr)
        lines.append(f"| {p.get('product_no')} | {nm} | {pr} |")
lines.append("")

# 3. AOV 분해
lines.append("---")
lines.append("")
lines.append("## 💰 3. AOV 상승 원인 분해 (최근 6개월)")
lines.append("")
lines.append("AOV = 결제액 / 주문수 = (평균상품가 × 평균바스켓크기) - 할인 + 배송비")
lines.append("")
lines.append("| 월 | 주문 | 매출 | AOV | 평균바스켓(개) | 주문당상품수 |")
lines.append("|---|---:|---:|---:|---:|---:|")
for mo in sorted(aov_by_month):
    s = aov_by_month[mo]
    if not s["orders"]:
        continue
    aov = s["revenue"] / s["orders"]
    basket = s["items"] / s["orders"]
    uniq_per_order = len(s["unique_products"]) / s["orders"]
    lines.append(
        f"| {mo} | {s['orders']} | ₩{s['revenue']:,.0f} | ₩{aov:,.0f} | "
        f"{basket:.2f} | {uniq_per_order:.2f} |"
    )
lines.append("")

# 4. 코호트 / 재방문
lines.append("---")
lines.append("")
lines.append("## 👥 4. 재방문 고객 분석")
lines.append("")
lines.append(f"- **고유 회원 (12개월)**: {len(member_orders)}명")
lines.append(f"- **게스트 주문**: {guest_orders}건 (회원 미식별)")
lines.append("")
lines.append("### 회원당 주문 횟수 분포")
lines.append("")
lines.append("| 주문 횟수 | 회원 수 | 비중 |")
lines.append("|---:|---:|---:|")
for cnt in sorted(order_counts):
    n = order_counts[cnt]
    pct = n / len(member_orders) * 100
    label = f"{cnt}회" if cnt < 10 else f"{cnt}회 이상"
    lines.append(f"| {label} | {n} | {pct:.1f}% |")
repeat_members = sum(n for cnt, n in order_counts.items() if cnt >= 2)
lines.append("")
lines.append(f"**재구매 회원**: {repeat_members}명 ({repeat_members/len(member_orders)*100:.1f}%)")
lines.append("")

if intervals:
    intervals.sort()
    n = len(intervals)
    med = intervals[n // 2]
    mean = sum(intervals) / n
    lines.append(f"**재구매 간격** (재구매 이벤트 {n}건): 중앙값 {med}일, 평균 {mean:.0f}일")
    lines.append("")

# 코호트 매트릭스
lines.append("### 가입월별 코호트 크기 (첫 구매 월)")
lines.append("")
lines.append("| 코호트(가입월) | 첫구매 회원 수 |")
lines.append("|---|---:|")
for mo in sorted(cohort_size):
    lines.append(f"| {mo} | {cohort_size[mo]} |")
lines.append("")

# 5. 채널 비교
lines.append("---")
lines.append("")
lines.append("## 📱 5. 채널별 비교 (주문 출처)")
lines.append("")
lines.append("| 채널 | 주문 | 매출 | AOV | 고유 회원 |")
lines.append("|---|---:|---:|---:|---:|")
for ch, s in sorted(channel_stats.items(), key=lambda x: -x[1]["orders"]):
    aov = s["revenue"] / s["orders"] if s["orders"] else 0
    lines.append(f"| {ch} | {s['orders']} | ₩{s['revenue']:,.0f} | ₩{aov:,.0f} | {len(s['members'])} |")
lines.append("")
lines.append("**시사점**:")
mw = channel_stats.get("모바일웹", {"orders": 0, "revenue": 0})
nv = channel_stats.get("네이버 페이", {"orders": 0, "revenue": 0})
if mw["orders"] and nv["orders"]:
    mw_aov = mw["revenue"] / mw["orders"]
    nv_aov = nv["revenue"] / nv["orders"]
    lines.append(f"- 모바일웹 AOV ₩{mw_aov:,.0f} vs 네이버페이 AOV ₩{nv_aov:,.0f} (차이 {(mw_aov-nv_aov)/nv_aov*100:+.1f}%)")
lines.append("- PC쇼핑몰 비중은 미미 — PC UI/SEO 투자 우선순위 낮춤")
lines.append("- 네이버페이 30% 비중 → 네이버 쇼핑 광고·브랜드 검색 채널 확대 여지 큼")
lines.append("")

# 6. 취소 분석
lines.append("---")
lines.append("")
lines.append("## ❌ 6. 취소 분석")
lines.append("")
total_cancel = len(cancelled)
lines.append(f"- 전체 취소 (T+M): **{total_cancel}건** / 전체 {len(orders)}건 (**{total_cancel/len(orders)*100:.1f}%**)")
lines.append(f"  - 전체 취소 (T): {sum(1 for o in cancelled if o.get('canceled')=='T')}")
lines.append(f"  - 부분 취소 (M): {sum(1 for o in cancelled if o.get('canceled')=='M')}")
lines.append("")
lines.append("### 월별 취소율")
lines.append("")
lines.append("| 월 | 전체 | 취소 | 취소율 |")
lines.append("|---|---:|---:|---:|")
for mo in sorted(cancel_rate_by_month):
    canc, total, rate = cancel_rate_by_month[mo]
    lines.append(f"| {mo} | {total} | {canc} | {rate:.1f}% |")
lines.append("")
lines.append("### 채널별 취소 분포")
lines.append("")
lines.append("| 채널 | 취소 |")
lines.append("|---|---:|")
for ch, n in sorted(cancel_by_channel.items(), key=lambda x: -x[1]):
    lines.append(f"| {ch} | {n} |")
lines.append("")
lines.append("### 결제수단별 취소 분포 (Top)")
lines.append("")
lines.append("| 결제수단 | 취소 |")
lines.append("|---|---:|")
for pm, n in cancel_by_payment.most_common(10):
    lines.append(f"| {pm} | {n} |")
lines.append("")

# 7. SEO 점검 결과 요약
lines.append("---")
lines.append("")
lines.append("## 🔍 7. SEO 점검 결과")
lines.append("")
lines.append("| 항목 | 현재 | 상태 |")
lines.append("|---|---|:---:|")
lines.append("| `<title>` | (비어있음) | ❌ |")
lines.append("| `<meta description>` | \"힙하고 세련된 무드의 키즈 아동복…\" | ✅ |")
lines.append("| `<meta keywords>` | \"라누하누\" 1개 | ⚠️ |")
lines.append("| `<meta viewport>` | 없음 | ❌ |")
lines.append("| `<h1>` 태그 | 0개 | ❌ |")
lines.append("| OG (title/desc/image) | 정상 | ✅ |")
lines.append("| canonical | https://lanuhanu.co.kr/ | ✅ |")
lines.append("| robots.txt | 정상 (Cafe24 기본) | ✅ |")
lines.append("| sitemap.xml | 404 | ❌ |")
lines.append("| 상품 페이지 (샘플) | 404 — URL 패턴 확인 필요 | ⚠️ |")
lines.append("")
lines.append("**조치 가이드**: [analyses/2026-05-23_seo_guide.md](2026-05-23_seo_guide.md) 참고.")
lines.append("")

# 8. 권장 액션
lines.append("---")
lines.append("")
lines.append("## 🎯 8. 권장 액션 (우선순위)")
lines.append("")
lines.append("### 🔴 즉시 (1주 이내)")
lines.append("")
lines.append("1. **2026-01 영업 중단 원인 규명** — 광고 중단? 시스템 장애? 휴업?")
lines.append(f"2. **사장 상품 {len(catalog_dead)}개 일괄 비활성화** — 카탈로그 정리, 관리 부담 감소")
lines.append(f"3. **진열 중 미판매 {len(displayed_no_sales)}개 검토** — 노출만 차지하는 상품 식별, 재배치/할인/제거 결정")
lines.append("4. **SEO 패치** — `<title>` 채우기, viewport 추가, sitemap 생성. (가이드 문서 참고)")
lines.append("")
lines.append("### 🟡 단기 (1개월 이내)")
lines.append("")
lines.append("5. **Top 20 상품 분석 → 유사 신상품 기획** — 매출 견인 상품 패턴 파악")
lines.append("6. **재구매 고객 마케팅** — 재구매 간격 정보로 리타게팅 타이밍 최적화")
lines.append("7. **네이버 쇼핑 광고 확대** — 네이버페이 30% 비중은 네이버 채널 효과의 증거")
lines.append("8. **모바일 UI 최적화 집중** — 96% 모바일이면 PC 투자 보류, 모바일에 몰빵")
lines.append("")
lines.append("### 🟢 중기 (분기 단위)")
lines.append("")
lines.append("9. **AOV 상승 트렌드 유지 전략** — ₩60k→₩100k 상승 원동력 분석, 묶음 구매·상위 가격대 강화")
lines.append("10. **취소 사유 정성 분석** — 10.7% 취소율의 패턴 (사이즈? 디자인? 배송?)")
lines.append("11. **고객 세그멘테이션 (RFM)** — 회원 {n}명을 R/F/M 점수로 분류, 등급별 혜택 차별화".format(n=len(member_orders)))
lines.append("")
lines.append("---")
lines.append("")
lines.append("## 📦 산출물")
lines.append("")
lines.append("- 분석 스크립트: [analyses/2026-05-23_baseline.py](2026-05-23_baseline.py), [analyses/2026-05-23_deep_dive.py](2026-05-23_deep_dive.py)")
lines.append("- 원시 데이터 (git 제외): `data/raw/orders_12mo.json`, `data/raw/products_*.json`, `data/raw/order_items_6mo.json`")
lines.append("- SEO 조치 가이드: [analyses/2026-05-23_seo_guide.md](2026-05-23_seo_guide.md)")
lines.append("")

REPORT.write_text("\n".join(lines), encoding="utf-8")
print(f"\n보고서 저장: {REPORT.relative_to(ROOT)}")
print(f"  라인 수: {len(lines)}")
