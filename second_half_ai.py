# -*- coding: utf-8 -*-
"""
SECOND HALF AI V1 - DEMO ONLY
Football pre-match + live first-half + second-half analysis.
Data provider: API-Football (API-Sports) v3.
No betting execution. Probabilities are heuristic estimates, not guarantees.

Run:
  pip install -r requirements.txt
  streamlit run second_half_ai.py

Streamlit Cloud:
  Add secret API_FOOTBALL_KEY = "your_api_key" in App settings > Secrets.
"""
from __future__ import annotations

import os
import math
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

import pandas as pd
import requests
import streamlit as st

APP_NAME = "SECOND HALF AI"
API_BASE = "https://v3.football.api-sports.io"
DEFAULT_LEAGUES = []  # Empty = all leagues returned by provider for the selected date.
REQUEST_TIMEOUT = 18
CACHE_TTL = 45

st.set_page_config(
    page_title="SECOND HALF AI",
    page_icon="⚽",
    layout="wide",
    initial_sidebar_state="expanded",
)

# ----------------------------- Styling ---------------------------------------
st.markdown("""
<style>
:root { color-scheme: dark; }
.stApp { background: radial-gradient(circle at 10% 0%, #172554 0%, #090d1b 42%, #050812 100%); }
[data-testid="stHeader"] { background: rgba(5,8,18,.75); }
.block-container { padding-top: 1.2rem; max-width: 1500px; }
section[data-testid="stSidebar"] { background: #0b1224; border-right: 1px solid #23345c; }
div[data-testid="stMetric"] { background: linear-gradient(135deg,#101b35,#111827); border:1px solid #263b67; padding:12px; border-radius:14px; }
div[data-testid="stMetric"] label { color:#9fb4d8 !important; }
div[data-testid="stMetric"] [data-testid="stMetricValue"] { color:#e8f2ff !important; }
.match-card { background:linear-gradient(135deg,rgba(18,31,59,.96),rgba(10,17,34,.96)); border:1px solid #263d68; border-radius:16px; padding:14px; margin:8px 0; }
.small-muted { color:#9eb0d0; font-size: .85rem; }
.tag { display:inline-block; padding:3px 9px; border-radius:99px; background:#172b50; color:#8dd8ff; font-size:.78rem; border:1px solid #31517e; }
.good { color:#42e6a4; } .warn { color:#ffc857; } .bad { color:#ff7185; }
h1,h2,h3 { letter-spacing:.2px; }
</style>
""", unsafe_allow_html=True)

# ----------------------------- API -------------------------------------------
def get_api_key() -> str:
    try:
        key = st.secrets.get("API_FOOTBALL_KEY", "")
    except Exception:
        key = ""
    return key or os.getenv("API_FOOTBALL_KEY", "")

def api_get(endpoint: str, params: Optional[dict] = None) -> dict:
    key = get_api_key()
    if not key:
        raise RuntimeError("Chưa cấu hình API_FOOTBALL_KEY. Hãy thêm khóa trong Streamlit Secrets.")
    headers = {"x-apisports-key": key}
    url = f"{API_BASE}/{endpoint.lstrip('/')}"
    response = requests.get(url, headers=headers, params=params or {}, timeout=REQUEST_TIMEOUT)
    response.raise_for_status()
    payload = response.json()
    errors = payload.get("errors")
    if errors:
        raise RuntimeError(f"API báo lỗi: {errors}")
    return payload

@st.cache_data(ttl=CACHE_TTL, show_spinner=False)
def get_fixtures(mode: str, date_text: str) -> List[dict]:
    if mode == "LIVE":
        payload = api_get("fixtures", {"live": "all"})
    else:
        payload = api_get("fixtures", {"date": date_text, "timezone": "Asia/Ho_Chi_Minh"})
    return payload.get("response", [])

@st.cache_data(ttl=90, show_spinner=False)
def get_fixture_details(fixture_id: int) -> dict:
    stats = api_get("fixtures/statistics", {"fixture": fixture_id}).get("response", [])
    lineups = api_get("fixtures/lineups", {"fixture": fixture_id}).get("response", [])
    events = api_get("fixtures/events", {"fixture": fixture_id}).get("response", [])
    return {"statistics": stats, "lineups": lineups, "events": events}

@st.cache_data(ttl=120, show_spinner=False)
def get_odds(fixture_id: int) -> dict:
    # Provider coverage differs by competition and bookmaker.
    pre = api_get("odds", {"fixture": fixture_id}).get("response", [])
    live = []
    try:
        live = api_get("odds/live", {"fixture": fixture_id}).get("response", [])
    except Exception:
        pass
    return {"pre": pre, "live": live}

@st.cache_data(ttl=1800, show_spinner=False)
def get_pre_match_context(home_id: int, away_id: int) -> dict:
    # Three cached requests for the selected fixture only; watch the provider quota.
    home_recent = api_get("fixtures", {"team": home_id, "last": 5, "status": "FT", "timezone": "Asia/Ho_Chi_Minh"}).get("response", [])
    away_recent = api_get("fixtures", {"team": away_id, "last": 5, "status": "FT", "timezone": "Asia/Ho_Chi_Minh"}).get("response", [])
    h2h = api_get("fixtures/headtohead", {"h2h": f"{home_id}-{away_id}", "last": 5, "status": "FT"}).get("response", [])
    return {"home_recent": home_recent, "away_recent": away_recent, "h2h": h2h}

def summarize_form(fixtures: list, team_id: int) -> dict:
    played, wins, draws, losses, gf, ga = 0, 0, 0, 0, 0, 0
    for item in fixtures or []:
        teams = item.get("teams", {}) or {}
        goals = item.get("goals", {}) or {}
        home_id = (teams.get("home") or {}).get("id")
        is_home = home_id == team_id
        scored = safe_num(goals.get("home") if is_home else goals.get("away"))
        conceded = safe_num(goals.get("away") if is_home else goals.get("home"))
        if goals.get("home") is None or goals.get("away") is None:
            continue
        played += 1
        gf += scored; ga += conceded
        if scored > conceded: wins += 1
        elif scored == conceded: draws += 1
        else: losses += 1
    return {"played": played, "W": wins, "D": draws, "L": losses,
            "GF": gf, "GA": ga, "GF_avg": gf/played if played else 0,
            "GA_avg": ga/played if played else 0}

def pre_match_estimate(context: dict, home_id: int, away_id: int) -> dict:
    hf = summarize_form(context.get("home_recent", []), home_id)
    af = summarize_form(context.get("away_recent", []), away_id)
    if hf["played"] < 3 or af["played"] < 3:
        return {"ready": False, "home": hf, "away": af,
                "reason": "Chưa đủ tối thiểu 3 trận gần nhất cho mỗi đội."}
    # Transparent simple score model, not a trained prediction model.
    home_attack = (hf["GF_avg"] + af["GA_avg"]) / 2
    away_attack = (af["GF_avg"] + hf["GA_avg"]) / 2
    home_lambda = max(0.15, min(3.2, home_attack * 0.95 + 0.12))
    away_lambda = max(0.15, min(3.2, away_attack * 0.90))
    # Approximate 1X2 using independent Poisson score grid.
    def pois(lam, k):
        return math.exp(-lam) * (lam**k) / math.factorial(k)
    ph = pd = pa = 0.0
    for i in range(8):
        for j in range(8):
            prob = pois(home_lambda, i) * pois(away_lambda, j)
            if i > j: ph += prob
            elif i == j: pd += prob
            else: pa += prob
    return {"ready": True, "home": hf, "away": af,
            "p_home": ph*100, "p_draw": pd*100, "p_away": pa*100,
            "expected_goals": home_lambda + away_lambda,
            "home_lambda": home_lambda, "away_lambda": away_lambda,
            "h2h_count": len(context.get("h2h", []))}

# ----------------------------- Helpers ---------------------------------------
def safe_num(value: Any, default: float = 0.0) -> float:
    try:
        if value is None or value == "":
            return default
        return float(str(value).replace("%", "").replace(",", "."))
    except Exception:
        return default

def fixture_status(f: dict) -> str:
    s = (f.get("fixture", {}).get("status", {}) or {})
    return s.get("long") or s.get("short") or "Không rõ"

def is_live(f: dict) -> bool:
    return (f.get("fixture", {}).get("status", {}) or {}).get("short") in {
        "1H", "HT", "2H", "ET", "P", "LIVE"
    }

def fixture_label(f: dict) -> str:
    teams = f.get("teams", {}) or {}
    home = (teams.get("home") or {}).get("name", "Home")
    away = (teams.get("away") or {}).get("name", "Away")
    goals = f.get("goals", {}) or {}
    status = (f.get("fixture", {}).get("status", {}) or {})
    elapsed = status.get("elapsed")
    state = f"{elapsed}'" if elapsed is not None else fixture_status(f)
    return f"{home}  {goals.get('home','-')} - {goals.get('away','-')}  {away}  |  {state}"

def stats_to_map(stats_response: list) -> Dict[str, Dict[str, Any]]:
    out = {}
    for team_block in stats_response or []:
        team_name = (team_block.get("team") or {}).get("name", "Đội")
        values = {}
        for item in team_block.get("statistics", []) or []:
            values[item.get("type", "")] = item.get("value")
        out[team_name] = values
    return out

def stat_value(team_stats: dict, *keys: str) -> float:
    for k in keys:
        if k in team_stats and team_stats[k] is not None:
            return safe_num(team_stats[k])
    return 0.0

def extract_odds_summary(payload: dict) -> List[dict]:
    rows = []
    for group_name in ("pre", "live"):
        for item in payload.get(group_name, []) or []:
            for bookmaker in item.get("bookmakers", []) or []:
                bname = bookmaker.get("name", "Bookmaker")
                for bet in bookmaker.get("bets", []) or []:
                    bet_name = bet.get("name", "")
                    for value in bet.get("values", []) or []:
                        rows.append({
                            "Nguồn": bname,
                            "Loại kèo": bet_name,
                            "Lựa chọn": value.get("value", ""),
                            "Tỷ lệ": value.get("odd", ""),
                            "Thời điểm": group_name.upper(),
                        })
    return rows

def probability_label(p: float) -> str:
    return f"{max(0,min(100,p)):.0f}%"

def make_agent(name: str, status: str, finding: str, detail: str) -> dict:
    return {"Agent": name, "Trạng thái": status, "Phát hiện": finding, "Giải thích": detail}

def analyze_match(f: dict, details: Optional[dict], odds_payload: Optional[dict]) -> dict:
    teams = f.get("teams", {}) or {}
    home = (teams.get("home") or {}).get("name", "Đội nhà")
    away = (teams.get("away") or {}).get("name", "Đội khách")
    goals = f.get("goals", {}) or {}
    gh, ga = goals.get("home"), goals.get("away")
    gh = safe_num(gh, 0); ga = safe_num(ga, 0)
    status = (f.get("fixture", {}).get("status", {}) or {})
    elapsed = status.get("elapsed")
    short = status.get("short", "")
    stats_blocks = (details or {}).get("statistics", [])
    smap = stats_to_map(stats_blocks)
    hs = smap.get(home, {})
    aws = smap.get(away, {})

    shots_h = stat_value(hs, "Total Shots")
    shots_a = stat_value(aws, "Total Shots")
    sot_h = stat_value(hs, "Shots on Goal")
    sot_a = stat_value(aws, "Shots on Goal")
    corners_h = stat_value(hs, "Corner Kicks")
    corners_a = stat_value(aws, "Corner Kicks")
    poss_h = stat_value(hs, "Ball Possession")
    poss_a = stat_value(aws, "Ball Possession")
    red_h = stat_value(hs, "Red Cards")
    red_a = stat_value(aws, "Red Cards")
    xg_h = stat_value(hs, "expected_goals", "Expected Goals")
    xg_a = stat_value(aws, "expected_goals", "Expected Goals")

    # Heuristic indicators. These are intentionally transparent, not a trained model.
    pressure_h = sot_h * 2.0 + max(0, shots_h-sot_h)*0.55 + corners_h*0.45 + max(0,poss_h-50)*0.035
    pressure_a = sot_a * 2.0 + max(0, shots_a-sot_a)*0.55 + corners_a*0.45 + max(0,poss_a-50)*0.035
    if xg_h or xg_a:
        pressure_h += xg_h * 2.0
        pressure_a += xg_a * 2.0
    if red_h: pressure_h *= 0.65
    if red_a: pressure_a *= 0.65
    total_pressure = pressure_h + pressure_a
    pressure_gap = pressure_h - pressure_a

    # Baseline goal expectation for remaining match; deliberately conservative.
    remaining = max(0, 90 - (elapsed or 45))
    base_second_half_goals = 0.88 * (remaining / 45 if remaining else 1)
    pressure_factor = min(1.35, max(0.70, 1 + (total_pressure - 10) * 0.012))
    red_factor = 1.12 if (red_h or red_a) else 1.0
    expected_2h = base_second_half_goals * pressure_factor * red_factor
    # Poisson-style approximation, not calibrated; disclose in UI.
    p_any_goal = 1 - math.exp(-max(0.05, expected_2h))
    p_over_05 = p_any_goal * 100
    p_over_15 = (1 - math.exp(-expected_2h) * (1 + expected_2h)) * 100
    p_over_25 = (1 - math.exp(-expected_2h) * (1 + expected_2h + expected_2h**2/2)) * 100

    if pressure_gap > 2:
        advantage = f"{home} tạo sức ép tốt hơn theo các chỉ số hiện có."
    elif pressure_gap < -2:
        advantage = f"{away} tạo sức ép tốt hơn theo các chỉ số hiện có."
    else:
        advantage = "Thế trận tương đối cân bằng theo các chỉ số hiện có."

    data_count = sum(1 for v in [shots_h, shots_a, sot_h, sot_a, corners_h, corners_a, poss_h, poss_a] if v > 0)
    data_quality = "Tốt" if data_count >= 6 else ("Một phần" if data_count >= 3 else "Thiếu")
    enough_live = data_count >= 3 and elapsed is not None and elapsed >= 35
    if not enough_live:
        recommendation = "CHƯA ĐỦ DỮ LIỆU"
        confidence = "Thấp"
    elif p_over_05 >= 65:
        recommendation = "Theo dõi kịch bản có bàn hiệp 2"
        confidence = "Tham khảo"
    elif p_over_05 <= 45:
        recommendation = "Theo dõi kịch bản ít bàn hiệp 2"
        confidence = "Tham khảo"
    else:
        recommendation = "KHÔNG CÓ KÈO TỐT RÕ RÀNG"
        confidence = "Thấp"

    agents = [
        make_agent("SCOUT", "OK", "Đã nhận trận", f"{home} vs {away}; trạng thái {fixture_status(f)}."),
        make_agent("SCORE", "OK", f"Tỷ số {int(gh)}-{int(ga)}", f"Thời gian: {elapsed if elapsed is not None else 'chưa rõ'} phút; trạng thái {short}."),
        make_agent("STATS", data_quality, f"Sút {int(shots_h)}-{int(shots_a)}, trúng đích {int(sot_h)}-{int(sot_a)}", f"Góc {int(corners_h)}-{int(corners_a)}; kiểm soát bóng {poss_h:.0f}%-{poss_a:.0f}%."),
        make_agent("FORM", "Cần bổ sung", "Chưa đủ dữ liệu phong độ", "V1 chưa tải chuỗi 5-10 trận gần nhất; không tự suy đoán phong độ."),
        make_agent("TACTICAL", data_quality, "Đánh giá sức ép", advantage + " Sức ép chỉ là chỉ báo thống kê, không thay thế phân tích video."),
        make_agent("ODDS", "Có dữ liệu" if odds_payload and (odds_payload.get("pre") or odds_payload.get("live")) else "Không có", "Đối chiếu odds", "Kiểm tra bảng kèo bên dưới; độ phủ odds tùy giải và nhà cái."),
        make_agent("FLOW", "Theo dõi", "Chưa đủ chuỗi thời gian", "Cần lưu nhiều lần chụp odds để xác định biến động; một ảnh chụp không đủ kết luận."),
        make_agent("RISK", "Cảnh báo", "Xác suất chỉ mang tính thử nghiệm", "V1 dùng công thức heuristic chưa được backtest; thiếu dữ liệu thì không khuyến nghị."),
        make_agent("PREDICT", confidence, recommendation, f"Ước lượng thử nghiệm: có ít nhất 1 bàn hiệp 2 khoảng {p_over_05:.0f}%; Tài 1.5 khoảng {p_over_15:.0f}%. Chưa hiệu chỉnh theo giải/đội."),
        make_agent("CHIEF", confidence, recommendation, "Tổng hợp các chỉ báo hiện có. Không phải lời khuyên cá cược; không tự động đặt cược."),
    ]
    return {
        "home": home, "away": away, "gh": int(gh), "ga": int(ga), "elapsed": elapsed,
        "short": short, "status": fixture_status(f), "stats": {
            "Sút": f"{int(shots_h)} - {int(shots_a)}",
            "Sút trúng đích": f"{int(sot_h)} - {int(sot_a)}",
            "Phạt góc": f"{int(corners_h)} - {int(corners_a)}",
            "Kiểm soát bóng": f"{poss_h:.0f}% - {poss_a:.0f}%",
            "Thẻ đỏ": f"{int(red_h)} - {int(red_a)}",
            "xG": f"{xg_h:.2f} - {xg_a:.2f}" if xg_h or xg_a else "Nguồn chưa cung cấp",
        },
        "pressure_h": pressure_h, "pressure_a": pressure_a,
        "p_any_goal": p_over_05, "p_over_15": p_over_15, "p_over_25": p_over_25,
        "expected_2h": expected_2h, "data_quality": data_quality,
        "recommendation": recommendation, "confidence": confidence,
        "agents": agents, "advantage": advantage,
        "events": (details or {}).get("events", []),
        "lineups": (details or {}).get("lineups", []),
    }

# ----------------------------- Sidebar ---------------------------------------
st.sidebar.markdown("## ⚙️ CẤU HÌNH")
st.sidebar.caption("SECOND HALF AI · DEMO ONLY")
mode = st.sidebar.radio("Chế độ", ["LIVE", "LỊCH HÔM NAY", "LỊCH NGÀY CHỌN"], index=0)
selected_date = st.sidebar.date_input("Ngày thi đấu", value=datetime.now().date())
date_str = selected_date.isoformat()
auto_refresh = st.sidebar.toggle("Tự làm mới mỗi 60 giây", value=False)
show_all = st.sidebar.toggle("Hiển thị cả trận thiếu dữ liệu", value=True)
st.sidebar.divider()
st.sidebar.markdown("**Nguồn dữ liệu**")
st.sidebar.write("API-Football / API-Sports")
st.sidebar.caption("Giới hạn gói API phụ thuộc tài khoản. Dữ liệu live/odds không phủ mọi giải.")
if st.sidebar.button("🔄 Làm mới dữ liệu", use_container_width=True):
    st.cache_data.clear()
    st.rerun()

if auto_refresh:
    # Streamlit rerun-based refresh; app must remain open.
    st.markdown('<meta http-equiv="refresh" content="60">', unsafe_allow_html=True)

# ----------------------------- Main ------------------------------------------
st.markdown("# ⚽ SECOND HALF AI")
st.markdown("**PRE-MATCH · LIVE FIRST HALF · SECOND HALF ANALYSIS**")
st.markdown('<span class="tag">DEMO ONLY</span> <span class="tag">10 LOGICAL AGENTS</span> <span class="tag">NO AUTO BETTING</span>', unsafe_allow_html=True)

key = get_api_key()
if not key:
    st.warning("Chưa có API Key. Thêm API_FOOTBALL_KEY trong Streamlit Cloud → Settings → Secrets. Khi chưa có khóa, app không hiển thị dữ liệu giả.")
    with st.expander("Cách cấu hình API Key"):
        st.code('API_FOOTBALL_KEY = "DAN_API_KEY_CUA_BAN_VAO_DAY"', language="toml")
        st.write("Không dán API Key vào code công khai hoặc commit lên GitHub.")
    st.stop()

api_mode = "LIVE" if mode == "LIVE" else "DATE"
try:
    with st.spinner("Đang lấy danh sách trận từ API-Football..."):
        fixtures = get_fixtures(api_mode, date_str)
except Exception as e:
    st.error(f"Không lấy được danh sách trận: {e}")
    st.info("Kiểm tra API Key, hạn mức, kết nối mạng và quyền truy cập gói API.")
    st.stop()

# Filter selected mode
if mode == "LỊCH NGÀY CHỌN":
    fixtures = [f for f in fixtures if (f.get("fixture", {}).get("date", "")[:10] == date_str)]
elif mode == "LỊCH HÔM NAY":
    today = datetime.now().date().isoformat()
    fixtures = [f for f in fixtures if (f.get("fixture", {}).get("date", "")[:10] == today)]

live_count = sum(1 for f in fixtures if is_live(f))
upcoming_count = sum(1 for f in fixtures if (f.get("fixture", {}).get("status", {}) or {}).get("short") == "NS")
finished_count = sum(1 for f in fixtures if (f.get("fixture", {}).get("status", {}) or {}).get("short") in {"FT","AET","PEN"})
m1,m2,m3,m4 = st.columns(4)
m1.metric("Tổng trận tìm thấy", len(fixtures))
m2.metric("Đang diễn ra", live_count)
m3.metric("Sắp diễn ra", upcoming_count)
m4.metric("Đã kết thúc", finished_count)

if not fixtures:
    st.info("Nguồn dữ liệu hiện không trả về trận nào cho lựa chọn này. Hãy thử LỊCH HÔM NAY hoặc ngày khác.")
    st.stop()

# Build list, prioritize live then upcoming
def sort_key(f):
    s=(f.get("fixture",{}).get("status",{}) or {}).get("short","")
    return (0 if is_live(f) else 1, f.get("fixture",{}).get("date",""))
fixtures = sorted(fixtures, key=sort_key)
labels = [fixture_label(f) for f in fixtures]
chosen_idx = st.selectbox("Chọn trận để xem báo cáo chi tiết", range(len(fixtures)),
                          format_func=lambda i: f"{labels[i]} · {(fixtures[i].get('league') or {}).get('name','')}")
chosen = fixtures[chosen_idx]
fixture_id = (chosen.get("fixture") or {}).get("id")
league = (chosen.get("league") or {}).get("name", "Giải đấu")
country = (chosen.get("league") or {}).get("country", "")
date_time = (chosen.get("fixture") or {}).get("date", "")
home_logo = ((chosen.get("teams") or {}).get("home") or {}).get("logo")
away_logo = ((chosen.get("teams") or {}).get("away") or {}).get("logo")
teams_col = st.columns([1,3,1])
with teams_col[0]:
    if home_logo: st.image(home_logo, width=76)
with teams_col[1]:
    st.markdown(f"### {(chosen.get('teams') or {}).get('home',{}).get('name','Home')}  **vs**  {(chosen.get('teams') or {}).get('away',{}).get('name','Away')}")
    st.caption(f"{league} · {country} · {date_time} · {fixture_status(chosen)}")
with teams_col[2]:
    if away_logo: st.image(away_logo, width=76)

details = None
odds_payload = None
is_match_live = is_live(chosen)
try:
    if is_match_live or (chosen.get("fixture",{}).get("status",{}).get("short") in {"HT","FT","2H"}):
        with st.spinner("Đang lấy thống kê, đội hình và sự kiện..."):
            details = get_fixture_details(int(fixture_id))
    with st.spinner("Đang kiểm tra dữ liệu odds..."):
        odds_payload = get_odds(int(fixture_id))
except Exception as e:
    st.warning(f"Một phần dữ liệu chi tiết chưa lấy được: {e}")

analysis = analyze_match(chosen, details, odds_payload)
prematch = None
home_id = (chosen.get("teams") or {}).get("home", {}).get("id")
away_id = (chosen.get("teams") or {}).get("away", {}).get("id")
if (chosen.get("fixture", {}).get("status", {}).get("short") == "NS"
        and home_id and away_id):
    try:
        with st.spinner("Đang phân tích phong độ 5 trận gần nhất và đối đầu..."):
            pre_context = get_pre_match_context(int(home_id), int(away_id))
            prematch = pre_match_estimate(pre_context, int(home_id), int(away_id))
    except Exception as e:
        st.warning(f"Chưa lấy được dữ liệu phong độ trước trận: {e}")

tabs = st.tabs(["📊 TỔNG QUAN", "🧠 10 AGENTS", "📈 KÈO & ODDS", "📝 BÁO CÁO CHI TIẾT", "ℹ️ GIỚI HẠN V1"])
with tabs[0]:
    if prematch:
        st.subheader("🔮 PRE-MATCH · Dự đoán trước giờ bóng lăn")
        if prematch.get("ready"):
            p1,p2,p3 = st.columns(3)
            p1.metric(f"{analysis['home']} thắng", probability_label(prematch["p_home"]))
            p2.metric("Hòa", probability_label(prematch["p_draw"]))
            p3.metric(f"{analysis['away']} thắng", probability_label(prematch["p_away"]))
            st.write(f"Ước lượng tổng bàn theo mô hình đơn giản: **{prematch['expected_goals']:.2f}**.")
            st.write(f"Phong độ 5 trận: {analysis['home']} {prematch['home']['W']}W-{prematch['home']['D']}D-{prematch['home']['L']}L; "
                     f"{analysis['away']} {prematch['away']['W']}W-{prematch['away']['D']}D-{prematch['away']['L']}L.")
            st.caption(f"Đối đầu lấy được: {prematch['h2h_count']} trận. Xác suất 1X2 là ước lượng Poisson đơn giản từ bàn thắng ghi/thủng lưới gần đây, chưa hiệu chỉnh theo sức mạnh giải đấu.")
        else:
            st.warning(prematch.get("reason", "Không đủ dữ liệu trước trận."))
        st.divider()
    a,b,c,d = st.columns(4)
    a.metric("Trạng thái dữ liệu", analysis["data_quality"])
    b.metric("Có bàn hiệp 2 (ước lượng)", probability_label(analysis["p_any_goal"]))
    c.metric("Tài 1.5 hiệp 2 (ước lượng)", probability_label(analysis["p_over_15"]))
    d.metric("Tài 2.5 hiệp 2 (ước lượng)", probability_label(analysis["p_over_25"]))
    st.subheader("Kết luận hiện tại")
    if analysis["recommendation"] == "CHƯA ĐỦ DỮ LIỆU":
        st.warning(analysis["recommendation"])
    elif "KHÔNG" in analysis["recommendation"]:
        st.info(analysis["recommendation"])
    else:
        st.success(analysis["recommendation"])
    st.write(analysis["advantage"])
    st.caption("Các phần trăm trên là ước lượng heuristic chưa được hiệu chỉnh/backtest. Không dùng làm xác suất cá cược đã được chứng minh.")
    st.subheader("Thống kê hai đội")
    statdf = pd.DataFrame([
        {"Chỉ số": k, analysis["home"]: v.split(" - ")[0], analysis["away"]: v.split(" - ")[-1]}
        for k,v in analysis["stats"].items()
    ])
    st.dataframe(statdf, use_container_width=True, hide_index=True)
    st.subheader("Các bước tiếp theo")
    st.write("Đối chiếu dữ liệu hiệp 1, kiểm tra odds hiệp 2, sau đó đánh giá lại khi trận bước vào hiệp 2.")
with tabs[1]:
    st.subheader("Phòng họp 10 Agents")
    st.caption("Các agents V1 là mô-đun phân tích theo quy tắc, không phải 10 mô hình AI độc lập.")
    for agent in analysis["agents"]:
        with st.expander(f"{agent['Agent']} · {agent['Trạng thái']} · {agent['Phát hiện']}", expanded=(agent["Agent"]=="CHIEF")):
            st.write(agent["Giải thích"])
with tabs[2]:
    st.subheader("Dữ liệu kèo nhà cái")
    odds_rows = extract_odds_summary(odds_payload or {})
    if odds_rows:
        st.dataframe(pd.DataFrame(odds_rows), use_container_width=True, hide_index=True)
    else:
        st.warning("API không trả về odds cho trận này. Không suy diễn hoặc tự tạo kèo.")
    st.caption("Odds pre-match và live có thể khác nhau về độ phủ. V1 hiển thị dữ liệu API trả về, chưa có bộ máy lưu chuỗi odds theo thời gian.")
with tabs[3]:
    st.subheader("Báo cáo phân tích")
    if prematch:
        st.markdown("#### 0. Dự đoán trước trận")
        if prematch.get("ready"):
            st.write(f"1X2 ước lượng: {analysis['home']} thắng {prematch['p_home']:.1f}%, hòa {prematch['p_draw']:.1f}%, {analysis['away']} thắng {prematch['p_away']:.1f}%.")
            st.write(f"Phong độ gần đây: chủ nhà {prematch['home']}; đội khách {prematch['away']}.")
        else:
            st.write(prematch.get("reason"))
    st.markdown("#### 1. Tình hình trận đấu")
    st.write(f"{analysis['home']} {analysis['gh']} - {analysis['ga']} {analysis['away']}. Trạng thái: {analysis['status']}.")
    st.markdown("#### 2. Chỉ báo thống kê")
    st.write(analysis["stats"])
    st.markdown("#### 3. Đánh giá sức ép")
    st.write(analysis["advantage"])
    st.write(f"Chỉ số sức ép nội bộ: {analysis['home']} = {analysis['pressure_h']:.1f}; {analysis['away']} = {analysis['pressure_a']:.1f}. Đây là điểm quy ước để so sánh trong V1, không phải chỉ số chính thức.")
    st.markdown("#### 4. Dự đoán hiệp 2")
    st.write(f"- Có ít nhất 1 bàn: {analysis['p_any_goal']:.1f}% (ước lượng thử nghiệm)")
    st.write(f"- Tài 1.5 bàn: {analysis['p_over_15']:.1f}% (ước lượng thử nghiệm)")
    st.write(f"- Tài 2.5 bàn: {analysis['p_over_25']:.1f}% (ước lượng thử nghiệm)")
    st.markdown("#### 5. Phản biện và rủi ro")
    st.write("Chưa có dữ liệu chuỗi odds, đội hình đầy đủ hoặc mô hình đã kiểm định thì không thể khẳng định kèo có lợi thế. Thẻ đỏ, chấn thương, chiến thuật và chất lượng cơ hội có thể làm thay đổi hoàn toàn trận đấu.")
    st.markdown("#### 6. Kết luận")
    st.write(analysis["recommendation"])
with tabs[4]:
    st.subheader("Những gì V1 làm được và chưa làm được")
    st.markdown("""
**Đã có**
- Tự lấy danh sách trận live hoặc lịch theo ngày từ API-Football.
- Mở từng trận để xem tỷ số, thống kê, sự kiện, đội hình (nếu API cung cấp).
- Truy vấn odds trước trận và thử truy vấn odds live.
- Báo cáo giải thích, 10 mô-đun agents, cảnh báo thiếu dữ liệu.
- Không tự động đặt cược.

**Chưa có trong V1**
- Quét toàn bộ thế giới liên tục ở mọi giải: phụ thuộc hạn mức API.
- Thu thập lịch sử phong độ 5–10 trận, H2H và chấn thương chuyên sâu.
- Lưu odds theo chuỗi thời gian lâu dài.
- Model ML đã huấn luyện và kiểm định.
- Đánh giá ROI thực tế/backtest 100–200 dự đoán.
- Dịch vụ nền 24/7 khi ứng dụng không mở.

**Quan trọng:** Không được coi xác suất heuristic trong V1 là lợi thế cược. Cần thu thập dữ liệu, kiểm định calibration và paper-test trước.
""")

st.markdown("---")
st.caption(f"SECOND HALF AI V1 · DEMO ONLY · Không đặt cược tự động · Cập nhật giao diện: {datetime.now().strftime('%d/%m/%Y %H:%M:%S')}")
