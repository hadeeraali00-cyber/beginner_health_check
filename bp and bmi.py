import io
import math
import urllib.request

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import streamlit as st

st.set_page_config(
    page_title="Beginner Health Check",
    page_icon="🩺",
    layout="wide",
)

st.markdown(
    """
    <style>
    .stApp {
        background-color: #F1F5F9;
    }
    .block-container {
        max-width: 1050px;
        padding-top: 1.5rem;
        padding-bottom: 2.5rem;
    }
    .health-header {
        background: #FFFFFF;
        border: 1px solid #E2E8F0;
        border-top: 4px solid #2563EB;
        border-radius: 14px;
        padding: 18px 24px;
        margin-bottom: 18px;
        box-shadow: 0 2px 10px rgba(15, 23, 42, 0.04);
    }
    .health-title {
        font-size: 1.75rem;
        font-weight: 800;
        color: #0F172A;
        margin: 0;
    }
    .health-sub {
        color: #64748B;
        font-size: 0.92rem;
        margin-top: 4px;
    }
    .kpi-card {
        background: #FFFFFF;
        border: 1px solid #E2E8F0;
        border-radius: 14px;
        padding: 16px 18px;
        box-shadow: 0 2px 10px rgba(15, 23, 42, 0.04);
        margin-bottom: 12px;
    }
    .kpi-blue { border-left: 4px solid #2563EB; }
    .kpi-teal { border-left: 4px solid #14B8A6; }
    .kpi-label {
        font-size: 0.8rem;
        font-weight: 700;
        color: #64748B;
        text-transform: uppercase;
        letter-spacing: 0.5px;
    }
    .kpi-value {
        font-size: 1.65rem;
        font-weight: 800;
        color: #0F172A;
        margin: 4px 0;
    }
    .kpi-tag {
        font-size: 0.85rem;
        font-weight: 600;
        color: #2563EB;
    }
    </style>

    <div class="health-header">
        <div class="health-title">Beginner Health Check</div>
        <div class="health-sub">Learning project — enter your age, weight, height, and blood pressure for a quick snapshot</div>
    </div>
    """,
    unsafe_allow_html=True,
)


# ---------- BP classification (AAP Table 1) ----------
def classify_bp(age, systolic, diastolic, p90=None, p95=None):
    """p90, p95 = (sys, dia) percentile values; needed for ages 1-12."""
    if age >= 13:
        if systolic >= 140 or diastolic >= 90:
            return "Stage 2 hypertension"
        if systolic >= 130 or diastolic >= 80:
            return "Stage 1 hypertension"
        if systolic >= 120:
            return "Elevated BP"
        return "Normal BP"

    def level(value, p90_v, p95_v, fixed):
        # "Whichever is lower" -> min()
        if value >= min(p95_v + 12, fixed["stage2"]):
            return 3
        if value >= min(p95_v, fixed["stage1"]):
            return 2
        if value >= min(p90_v, fixed["elevated"]):
            return 1
        return 0

    sys_lvl = level(systolic, p90[0], p95[0],
                    {"elevated": 120, "stage1": 130, "stage2": 140})
    dia_lvl = level(diastolic, p90[1], p95[1],
                    {"elevated": 80, "stage1": 80, "stage2": 90})

    categories = ["Normal BP", "Elevated BP",
                  "Stage 1 hypertension", "Stage 2 hypertension"]
    return categories[max(sys_lvl, dia_lvl)]


# ---------- BMI-for-age (CDC 2000 growth charts, LMS method) ----------
@st.cache_data
def load_cdc_bmi_ref(path="bmiagerev.csv"):
    """Load the CDC BMI-for-age table. Returns None if the file is missing or unreadable."""
    try:
        with open(path, "rb") as f:
            head = f.read(200)
    except FileNotFoundError:
        return None

    if len(head) == 0:
        st.error("bmiagerev.csv is empty (0 bytes). Download it again from the CDC "
                 "and upload it to GitHub.")
        return None
    if head.lstrip().lower().startswith((b"<!doctype", b"<html")):
        st.error("bmiagerev.csv is a web page, not data. Download the CSV again "
                 "(use Save link as).")
        return None
    if head.startswith(b"PK") or head.startswith(b"\xd0\xcf\x11\xe0"):
        st.error("bmiagerev.csv is an Excel file renamed to .csv. Download the CSV version.")
        return None

    df = None
    for enc in ("utf-8-sig", "utf-16", "latin-1"):
        try:
            df = pd.read_csv(path, encoding=enc, sep=None, engine="python")
            if df.shape[1] > 1:
                break
        except Exception:
            df = None
    if df is None or df.shape[1] <= 1:
        st.error(f"Could not read bmiagerev.csv. First bytes of the file: {head[:80]!r}")
        return None

    df.columns = [str(c).strip().lower().lstrip("_") for c in df.columns]
    needed = {"sex", "agemos", "l", "m", "s"}
    if not needed.issubset(df.columns):
        st.error(f"Unexpected columns in bmiagerev.csv: {list(df.columns)}")
        return None

    df = df.apply(pd.to_numeric, errors="coerce").dropna(subset=["sex", "agemos", "l", "m", "s"])
    return df.sort_values(["sex", "agemos"])


def bmi_percentile(bmi, age_years, sex_code, ref):
    """Return the BMI-for-age percentile (0-100) using the LMS method."""
    months = age_years * 12 + 6  # mid-year, since age is whole years
    rows = ref[ref["sex"] == sex_code]
    if not rows["agemos"].min() <= months <= rows["agemos"].max():
        return None

    L = float(np.interp(months, rows["agemos"], rows["l"]))
    M = float(np.interp(months, rows["agemos"], rows["m"]))
    S = float(np.interp(months, rows["agemos"], rows["s"]))

    if L != 0:
        z = ((bmi / M) ** L - 1) / (L * S)
    else:
        z = math.log(bmi / M) / S
    return 0.5 * (1 + math.erf(z / math.sqrt(2))) * 100


def plot_bmi_chart(ref, sex_code, age_years, bmi):
    """Draw the CDC percentile curves with the person's BMI as a red dot."""
    rows = ref[ref["sex"] == sex_code]
    years = rows["agemos"] / 12
    fig, ax = plt.subplots(figsize=(6.5, 4.5))
    for col in ["p5", "p10", "p25", "p50", "p75", "p85", "p90", "p95"]:
        if col in rows.columns:
            bold = col in ("p5", "p50", "p85", "p95")
            ax.plot(years, rows[col], color="#2563EB",
                    lw=2 if bold else 0.8, alpha=1 if bold else 0.5)
            ax.text(years.iloc[-1] + 0.1, rows[col].iloc[-1],
                    col[1:], fontsize=8, va="center")
    ax.scatter([age_years + 0.5], [bmi], color="red", s=70, zorder=5,
               label="Your BMI")
    ax.set_xlabel("Age (years)")
    ax.set_ylabel("BMI (kg/m²)")
    ax.set_title("BMI-for-age percentiles: " + ("Boys" if sex_code == 1 else "Girls"))
    ax.set_xlim(2, 20.8)
    ax.grid(alpha=0.2)
    ax.legend(loc="upper left")
    return fig


def ordinal(n):
    n = int(round(n))
    if 10 <= n % 100 <= 20:
        suffix = "th"
    else:
        suffix = {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suffix}"


left_col, right_col = st.columns([1, 1.35], gap="large")

p90 = p95 = None
percentiles_missing = False

with left_col:
    with st.container(border=True):
        st.subheader("Your Measurements")
        age = st.number_input("Age (years)", min_value=1, max_value=100, value=25)
        if age < 20:
            sex = st.selectbox("Sex (for BMI-for-age)", ["Male", "Female"])
        weight = st.number_input("Weight (kg)", min_value=10.0, max_value=250.0, value=70.0)
        height_cm = st.number_input("Height (cm)", min_value=60.0, max_value=220.0, value=170.0)
        systolic = st.number_input("Top blood pressure number (systolic)",
                                   min_value=50, max_value=250, value=120)
        diastolic = st.number_input("Bottom blood pressure number (diastolic)",
                                    min_value=30, max_value=150, value=80)

        if age < 13:
            st.divider()
            st.subheader("Percentile values (age 1-12)")
            st.caption("Look these up for your child's age, sex and height: "
                       "www.mdcalc.com/aap-pediatric-hypertension-guidelines")
            c1, c2 = st.columns(2)
            with c1:
                p90_sys = st.number_input("90th percentile systolic", min_value=0, max_value=200, value=0)
                p95_sys = st.number_input("95th percentile systolic", min_value=0, max_value=200, value=0)
            with c2:
                p90_dia = st.number_input("90th percentile diastolic", min_value=0, max_value=150, value=0)
                p95_dia = st.number_input("95th percentile diastolic", min_value=0, max_value=150, value=0)
            p90 = (p90_sys, p90_dia)
            p95 = (p95_sys, p95_dia)
            percentiles_missing = 0 in (p90_sys, p90_dia, p95_sys, p95_dia)

# ---------- BMI percentile (BMI itself is only used internally) ----------
height_m = height_cm / 100
bmi = weight / (height_m * height_m)

pct = None
if age >= 20:
    pct_display = "N/A"
    if bmi < 18.5:
        bmi_group = "adult: underweight"
    elif bmi < 25.0:
        bmi_group = "adult: normal weight"
    elif bmi < 30.0:
        bmi_group = "adult: overweight"
    else:
        bmi_group = "adult: obesity range"
elif age < 2:
    pct_display = "N/A"
    bmi_group = "CDC charts start at age 2 (use WHO charts)"
else:
    ref = load_cdc_bmi_ref()
    if ref is None:
        pct_display = "—"
        bmi_group = "add bmiagerev.csv to this folder"
    else:
        sex_code = 1 if sex == "Male" else 2
        pct = bmi_percentile(bmi, age, sex_code, ref)
        if pct is None:
            pct_display = "—"
            bmi_group = "age outside chart range"
        else:
            pct_display = ordinal(pct)
            if pct < 5:
                bmi_group = "underweight"
            elif pct < 85:
                bmi_group = "healthy weight"
            elif pct < 95:
                bmi_group = "overweight"
            else:
                bmi_group = "obesity range"

# ---------- BP result ----------
if systolic > 180 or diastolic > 120:
    bp_group = "very high: seek immediate medical advice"
elif age < 13 and percentiles_missing:
    bp_group = "enter percentile values"
else:
    bp_group = classify_bp(age, systolic, diastolic, p90, p95)

# ---------- Results ----------
with right_col:
    st.subheader("Your Results")
    m1, m2 = st.columns(2)
    with m1:
        st.markdown(
            f"""
            <div class="kpi-card kpi-blue">
                <div class="kpi-label">BMI Percentile</div>
                <div class="kpi-value">{pct_display}</div>
                <div class="kpi-tag">{bmi_group}</div>
            </div>
            """,
            unsafe_allow_html=True,
        )
    with m2:
        st.markdown(
            f"""
            <div class="kpi-card kpi-teal">
                <div class="kpi-label">Blood Pressure</div>
                <div class="kpi-value">{systolic}/{diastolic}</div>
                <div class="kpi-tag">{bp_group}</div>
            </div>
            """,
            unsafe_allow_html=True,
        )

    # Chart (only for ages 2-19 when the percentile was calculated)
    if pct is not None:
        st.pyplot(plot_bmi_chart(ref, sex_code, age, bmi))

st.divider()
st.caption("Educational learning project only — not medical advice or a clinical diagnosis.")

