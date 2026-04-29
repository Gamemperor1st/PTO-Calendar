
import streamlit as st
import pandas as pd
from datetime import date, timedelta
import calendar

st.set_page_config(page_title="PTO Strategist", layout="wide")

# ----------------------------
# Helper Functions
# ----------------------------

def daterange(start_date, end_date):
    current = start_date
    while current <= end_date:
        yield current
        current += timedelta(days=1)

def parse_holiday_text(raw_text):
    holidays = {}
    for line in raw_text.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            if "," in line:
                date_part, name = line.split(",", 1)
                holidays[pd.to_datetime(date_part.strip()).date()] = name.strip()
            else:
                holidays[pd.to_datetime(line.strip()).date()] = "Holiday"
        except Exception:
            pass
    return holidays

def is_every_other_friday_rdo(day, anchor_rdo_friday):
    if day.weekday() != 4:
        return False
    delta_days = (day - anchor_rdo_friday).days
    return delta_days % 14 == 0

def get_work_hours(day, schedule_type, anchor_rdo_friday, holidays, custom_hours):
    # Weekend
    if day.weekday() >= 5:
        return 0, "Weekend"

    # Holiday / office closed
    if day in holidays:
        return 0, f"Holiday: {holidays[day]}"

    # 5/8
    if schedule_type == "5/8":
        return 8, "Workday"

    # 4/10
    if schedule_type == "4/10":
        if day.weekday() <= 3:
            return 10, "Workday"
        return 0, "Regular Friday Off"

    # 9/80
    if schedule_type == "9/80":
        if is_every_other_friday_rdo(day, anchor_rdo_friday):
            return 0, "RDO Friday"

        # Most 9/80 schedules have one 8-hour Friday on the non-RDO Friday
        if day.weekday() == 4:
            return 8, "8-Hour Friday"

        return 9, "9-Hour Workday"

    # Custom weekly schedule
    if schedule_type == "Custom":
        day_name = calendar.day_name[day.weekday()]
        return custom_hours.get(day_name, 0), "Custom Workday" if custom_hours.get(day_name, 0) > 0 else "Custom Day Off"

    return 8, "Workday"

def build_calendar(start_date, end_date, schedule_type, anchor_rdo_friday, holidays, custom_hours):
    rows = []
    for d in daterange(start_date, end_date):
        hours, status = get_work_hours(d, schedule_type, anchor_rdo_friday, holidays, custom_hours)
        rows.append({
            "Date": d,
            "Day": d.strftime("%A"),
            "Work Hours / PTO Needed": hours,
            "Status": status
        })
    return pd.DataFrame(rows)

def accrue_hours(starting_balance, annual_accrual, accrual_start, as_of_date, cap=None):
    if as_of_date < accrual_start:
        accrued = 0
    else:
        year_start = date(accrual_start.year, 1, 1)
        year_end = date(accrual_start.year, 12, 31)

        # If dates span beyond start year, accrue by actual days in each year.
        current = accrual_start
        accrued = 0

        while current <= as_of_date:
            end_of_year = date(current.year, 12, 31)
            segment_end = min(end_of_year, as_of_date)
            days_in_year = 366 if calendar.isleap(current.year) else 365
            days_accrued = (segment_end - current).days + 1
            accrued += annual_accrual * (days_accrued / days_in_year)
            current = segment_end + timedelta(days=1)

    projected = starting_balance + accrued
    if cap is not None:
        projected = min(projected, cap)

    return accrued, projected

def summarize_trip(df, starting_balance, annual_accrual, accrual_start, trip_start, trip_end, pto_cap, buffer_hours):
    pto_used = float(df["Work Hours / PTO Needed"].sum())
    accrued_by_start, balance_by_start = accrue_hours(starting_balance, annual_accrual, accrual_start, trip_start, pto_cap)
    accrued_by_end, balance_by_end_before_trip = accrue_hours(starting_balance, annual_accrual, accrual_start, trip_end, pto_cap)

    ending_balance = balance_by_end_before_trip - pto_used
    usable_balance_after_buffer = ending_balance - buffer_hours

    total_days = len(df)
    workdays_used = len(df[df["Work Hours / PTO Needed"] > 0])
    free_days = len(df[df["Work Hours / PTO Needed"] == 0])

    efficiency = total_days / pto_used if pto_used > 0 else 999

    return {
        "PTO Used": pto_used,
        "Calendar Days Off": total_days,
        "PTO-Charged Workdays": workdays_used,
        "Free Days Included": free_days,
        "Accrued by Trip Start": accrued_by_start,
        "Balance by Trip Start": balance_by_start,
        "Accrued by Trip End": accrued_by_end,
        "Balance Before Trip at Trip End": balance_by_end_before_trip,
        "Ending Balance After Trip": ending_balance,
        "Balance After Buffer": usable_balance_after_buffer,
        "Efficiency Score": efficiency,
    }

def find_best_windows(year, window_days, schedule_type, anchor_rdo_friday, holidays, custom_hours, min_calendar_days=7):
    start = date(year, 1, 1)
    end = date(year, 12, 31)

    results = []
    current = start
    while current + timedelta(days=window_days - 1) <= end:
        window_end = current + timedelta(days=window_days - 1)
        df = build_calendar(current, window_end, schedule_type, anchor_rdo_friday, holidays, custom_hours)
        pto_used = float(df["Work Hours / PTO Needed"].sum())
        free_days = len(df[df["Work Hours / PTO Needed"] == 0])
        efficiency = window_days / pto_used if pto_used > 0 else 999

        results.append({
            "Start": current,
            "End": window_end,
            "Calendar Days": window_days,
            "PTO Hours Needed": pto_used,
            "Free Days Included": free_days,
            "Efficiency Score": round(efficiency, 2)
        })
        current += timedelta(days=1)

    out = pd.DataFrame(results)
    out = out.sort_values(
        by=["Efficiency Score", "PTO Hours Needed", "Free Days Included"],
        ascending=[False, True, False]
    ).head(25)

    return out

# ----------------------------
# App UI
# ----------------------------

st.title("PTO Strategist")
st.caption("Plan vacations around PTO, holidays, 9/80 RDO Fridays, and accrual forecasting.")

with st.sidebar:
    st.header("PTO Setup")

    starting_balance = st.number_input("Current PTO Balance", min_value=0.0, value=88.0, step=1.0)
    annual_accrual = st.number_input("Annual Accrual Hours", min_value=0.0, value=176.0, step=1.0)
    pto_cap = st.number_input("PTO Cap", min_value=0.0, value=400.0, step=1.0)
    buffer_hours = st.number_input("Protected Buffer Hours", min_value=0.0, value=40.0, step=1.0)

    accrual_start = st.date_input("Accrual Start Date", value=date(date.today().year, 1, 1))

    st.header("Schedule")
    schedule_type = st.selectbox("Work Schedule", ["9/80", "5/8", "4/10", "Custom"])

    anchor_rdo_friday = st.date_input(
        "Known RDO Friday",
        value=date(2026, 1, 9),
        help="Pick one Friday you know is off. The app calculates every other Friday from that anchor."
    )

    if anchor_rdo_friday.weekday() != 4:
        st.warning("Your known RDO date is not a Friday. Pick a Friday for accurate 9/80 results.")

    custom_hours = {}
    if schedule_type == "Custom":
        st.subheader("Custom Weekly Hours")
        for day_name in calendar.day_name:
            custom_hours[day_name] = st.number_input(f"{day_name} Hours", min_value=0.0, value=8.0 if day_name not in ["Saturday", "Sunday"] else 0.0, step=0.5)

    st.header("Holidays / Office Closed")
    st.caption("Enter one per line as YYYY-MM-DD, Name")
    default_holidays = f"""2026-01-01, New Year's Day
2026-01-19, MLK Day
2026-02-16, Presidents' Day
2026-05-25, Memorial Day
2026-07-03, Independence Day Observed
2026-09-07, Labor Day
2026-11-11, Veterans Day
2026-11-26, Thanksgiving
2026-11-27, Day After Thanksgiving
2026-12-25, Christmas"""
    holiday_text = st.text_area("Holiday List", value=default_holidays, height=220)

holidays = parse_holiday_text(holiday_text)

tab1, tab2, tab3, tab4 = st.tabs(["Trip Calculator", "Accrual Forecast", "Best Vacation Windows", "Year Calendar"])

# ----------------------------
# Trip Calculator
# ----------------------------

with tab1:
    st.subheader("Trip Calculator")

    col1, col2 = st.columns(2)
    with col1:
        trip_start = st.date_input("Trip Start", value=date(2026, 11, 20))
    with col2:
        trip_end = st.date_input("Trip End", value=date(2026, 11, 29))

    if trip_end < trip_start:
        st.error("Trip end date cannot be before trip start date.")
    else:
        trip_df = build_calendar(trip_start, trip_end, schedule_type, anchor_rdo_friday, holidays, custom_hours)
        summary = summarize_trip(
            trip_df,
            starting_balance,
            annual_accrual,
            accrual_start,
            trip_start,
            trip_end,
            pto_cap,
            buffer_hours
        )

        m1, m2, m3, m4 = st.columns(4)
        m1.metric("PTO Used", f"{summary['PTO Used']:.1f} hrs")
        m2.metric("Calendar Days Off", f"{summary['Calendar Days Off']}")
        m3.metric("Free Days Included", f"{summary['Free Days Included']}")
        m4.metric("Efficiency", f"{summary['Efficiency Score']:.2f} days/hr")

        m5, m6, m7 = st.columns(3)
        m5.metric("Balance by Trip Start", f"{summary['Balance by Trip Start']:.1f} hrs")
        m6.metric("Ending Balance After Trip", f"{summary['Ending Balance After Trip']:.1f} hrs")
        m7.metric("After Protected Buffer", f"{summary['Balance After Buffer']:.1f} hrs")

        if summary["Balance After Buffer"] < 0:
            st.error("This trip dips into your protected buffer or exceeds available PTO.")
        elif summary["Ending Balance After Trip"] < 0:
            st.error("This trip would put PTO negative.")
        else:
            st.success("This trip works with your PTO setup.")

        st.dataframe(trip_df, use_container_width=True)

# ----------------------------
# Accrual Forecast
# ----------------------------

with tab2:
    st.subheader("Accrual Forecast")

    forecast_date = st.date_input("Forecast Date", value=date(date.today().year, 12, 31))
    accrued, projected = accrue_hours(starting_balance, annual_accrual, accrual_start, forecast_date, pto_cap)

    c1, c2, c3 = st.columns(3)
    c1.metric("Starting Balance", f"{starting_balance:.1f} hrs")
    c2.metric("Accrued by Forecast Date", f"{accrued:.1f} hrs")
    c3.metric("Projected Balance", f"{projected:.1f} hrs")

    if projected >= pto_cap:
        st.warning("Projected balance hits the PTO cap. You may stop gaining value unless you use time.")

# ----------------------------
# Best Vacation Windows
# ----------------------------

with tab3:
    st.subheader("Best Vacation Windows")

    col1, col2 = st.columns(2)
    with col1:
        optimize_year = st.number_input("Year", min_value=2024, max_value=2035, value=2026, step=1)
    with col2:
        window_days = st.selectbox("Trip Length", [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 21, 22, 23, 24, 25, 26, 27, 28, 29, 30, 31], index=3)


    best_df = find_best_windows(
        int(optimize_year),
        int(window_days),
        schedule_type,
        anchor_rdo_friday,
        holidays,
        custom_hours
    )

    st.dataframe(best_df, use_container_width=True)

    st.caption("Efficiency Score = Calendar days off divided by PTO hours needed. Higher is better.")

# ----------------------------
# Year Calendar
# ----------------------------

with tab4:
    st.subheader("Year Calendar")

    year_to_view = st.number_input("Calendar Year", min_value=2024, max_value=2035, value=2026, step=1, key="year_view")
    year_df = build_calendar(
        date(int(year_to_view), 1, 1),
        date(int(year_to_view), 12, 31),
        schedule_type,
        anchor_rdo_friday,
        holidays,
        custom_hours
    )

    filter_choice = st.selectbox("Filter", ["All Days", "Only PTO-Charged Workdays", "Only Free Days", "Only Holidays", "Only RDO Fridays"])
    view_df = year_df.copy()

    if filter_choice == "Only PTO-Charged Workdays":
        view_df = view_df[view_df["Work Hours / PTO Needed"] > 0]
    elif filter_choice == "Only Free Days":
        view_df = view_df[view_df["Work Hours / PTO Needed"] == 0]
    elif filter_choice == "Only Holidays":
        view_df = view_df[view_df["Status"].str.contains("Holiday", case=False, na=False)]
    elif filter_choice == "Only RDO Fridays":
        view_df = view_df[view_df["Status"].str.contains("RDO", case=False, na=False)]

    st.dataframe(view_df, use_container_width=True)

    csv = year_df.to_csv(index=False).encode("utf-8")
    st.download_button(
        "Download Year Calendar CSV",
        csv,
        file_name=f"pto_calendar_{year_to_view}.csv",
        mime="text/csv"
    )
