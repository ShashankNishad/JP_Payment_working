import streamlit as st
import pandas as pd
import numpy as np
from JP_Database import jhon_player  # corrected DB import

# =========================
# PAGE CONFIG
# =========================
st.set_page_config(page_title="John Player Payment Working", layout="wide")

# =========================
# TITLE
# =========================
st.markdown(
    "<h1 style='text-align:center;color:green;font-weight:bold;'>John Player Payment Working</h1>",
    unsafe_allow_html=True
)

# =========================
# FILE UPLOAD
# =========================
uploaded_file = st.file_uploader("Upload John Player Excel File", type=["xlsx"])

if uploaded_file:

    df = pd.read_excel(uploaded_file)

    # =========================
    # DATE COLUMN FIX
    # =========================
    if "newdate" in df.columns:
        df["newdate"] = pd.to_datetime(df["newdate"], errors="coerce")

    # =========================
    # SIDEBAR FILTERS
    # =========================
    st.sidebar.header("Filters")
    party_list = sorted(df["TERTIARYNAMEfromDSR"].dropna().unique())
    selected_party = st.sidebar.selectbox("Select Party", ["All"] + party_list)

    from_date_str = st.sidebar.text_input("From Date (DD-MM-YYYY)")
    to_date_str = st.sidebar.text_input("To Date (DD-MM-YYYY)")

    view_summary = st.sidebar.checkbox("Show Summary", True)
    view_report = st.sidebar.checkbox("Show Full Report", True)

    # =========================
    # DATE PARSE
    # =========================
    from_date = to_date = None
    try:
        if from_date_str:
            from_date = pd.to_datetime(from_date_str, format="%d-%m-%Y")
        if to_date_str:
            to_date = pd.to_datetime(to_date_str, format="%d-%m-%Y")
    except:
        st.sidebar.error("❌ Date format must be DD-MM-YYYY")

    # =========================
    # CALCULATION FUNCTION
    # =========================
    def calculate(df):
        df = df.copy()
        df["Qty"] = pd.to_numeric(df["Qty"], errors="coerce").fillna(0)

        # =========================
        # BASE MARGIN % (Fresh / EOSS)
        # =========================
        def get_base_margin(row):
            party = str(row.get("TERTIARYNAMEfromDSR", "")).strip()
            remark = str(row.get("Remark", "")).strip().upper()  # uppercase to match Levis style
            party_data = jhon_player.get("Active_jhon_player", {}).get(party, {})

            if remark == "FRESH":
                val = party_data.get("Fresh", 0)
                return float(val)
            elif remark == "EOSS":
                val = party_data.get("EOSS", 0)
                return float(val)
            return 0.0  # default if remark doesn't match

        df["BASE MARGIN %"] = df.apply(get_base_margin, axis=1)
        df["BASE MARGIN FACTOR"] = df["BASE MARGIN %"]

        # =========================
        # BASE MARGIN FACTOR (ALWAYS Fresh)
        # =========================
        def get_fresh_margin(row):
            try:
                return jhon_player["Active_jhon_player"][row["TERTIARYNAMEfromDSR"]]["Fresh"]
            except Exception:
                return np.nan

        df["BASE MARGIN FACTOR"] = df.apply(get_fresh_margin, axis=1)

        # =========================
        # BASIC VALUES
        # =========================
        df["MRP VALUE"] = df["TotalMRP"]
        df["DISC AMT"] = df["TotalMRP"] - df["RealisedValue"]
        df.loc[df["DISC AMT"].abs() < 10, "DISC AMT"] = 0
        df["NET AMT"] = df["MRP VALUE"] - df["DISC AMT"]

        calc_cols = [
            "GST AMT", "MARGIN AMT", "FACTOR(MRP)",
            "AMOUNT(MRP-FACTOR)", "INPUT", "PAYABLE", "billed amt"
        ]
        df[calc_cols] = np.nan

        old_mask = df["Stock remark"].str.upper() == "OLD"
        new_mask = df["Stock remark"].str.upper() == "NEW"
        valid_mask = old_mask | new_mask

        # =========================
        # GST PER PIECE
        # =========================
        def gst_calc(row):
            qty = row["Qty"] if row["Qty"] > 0 else 1  # avoid div by 0
            per_piece = abs(row["NET AMT"]) / qty
            if per_piece >= 2625:
                return 18 * row["NET AMT"] / 118  # 18% slab
            else:
                return 5 * row["NET AMT"] / 105   # 5% slab

        df.loc[valid_mask, "GST AMT"] = df.loc[valid_mask].apply(gst_calc, axis=1)

        # =========================
        # MARGIN AMT (NET AMT minus GST then apply base margin %)
        # =========================
        df.loc[valid_mask, "MARGIN AMT"] = (
            (df.loc[valid_mask, "NET AMT"] - df.loc[valid_mask, "GST AMT"].fillna(0))
            * df.loc[valid_mask, "BASE MARGIN %"] / 100
        )

        # =========================
        # FACTOR(MRP) – OLD / NEW
        # =========================
        def get_factor(row):
            base_margin = row["BASE MARGIN FACTOR"]   # e.g. 32
            remark = str(row["Stock remark"]).upper()

            # ----- Amount to check -----
            mrp = abs(row["old MRP sum"]) if remark == "OLD" else abs(row["MRP VALUE"])

            # ----- GST slab -----
            if remark == "OLD":
                gst_percent = 5 if mrp < 1000 else 12 # OLD logic
            else:
                gst_percent = 5 if mrp < 2625 else 18 # NEW logic
                    
                # NEW logic

            # ----- Net amount = MRP only (discount ignored) -----
            net_amt = mrp

            # ----- Remove GST -----
            gst_amt = net_amt * gst_percent / (100 + gst_percent)
            net_without_gst = net_amt - gst_amt

            # ----- Margin on net (without GST) -----
            margin_value = net_without_gst * base_margin / 100

            # ----- Remaining amount -----
            remaining_amt = net_without_gst - margin_value

            # ----- Remaining % on TOTAL MRP -----
            remaining_pct = (remaining_amt / mrp) * 100 if mrp else 0

            # ----- Total MRP % CUT (FACTOR) -----
            factor_mrp = 100 - remaining_pct

            return round(factor_mrp, 2)

        df.loc[valid_mask, "FACTOR(MRP)"] = df.loc[valid_mask].apply(get_factor, axis=1)

        # =========================
        # AMOUNT AFTER FACTOR
        # =========================
        # Preserve the sign of the original MRP values (do not use abs())
        # Use MRP VALUE for both OLD and NEW rows as requested
        df.loc[old_mask, "AMOUNT(MRP-FACTOR)"] = (
            df.loc[old_mask, "MRP VALUE"] * (1 - df.loc[old_mask, "FACTOR(MRP)"] / 100)
        )
        df.loc[new_mask, "AMOUNT(MRP-FACTOR)"] = (
            df.loc[new_mask, "MRP VALUE"] * (1 - df.loc[new_mask, "FACTOR(MRP)"] / 100)
        )

        # =========================
        # INPUT TAX
        # =========================
        df.loc[old_mask, "INPUT"] = np.where(
            (df.loc[old_mask, "AMOUNT(MRP-FACTOR)"] / df.loc[old_mask, "Qty"]).abs() >= 1000,
            df.loc[old_mask, "AMOUNT(MRP-FACTOR)"] * 0.12,
            df.loc[old_mask, "AMOUNT(MRP-FACTOR)"] * 0.05
        )

        df.loc[new_mask, "INPUT"] = np.where(
            (df.loc[new_mask, "AMOUNT(MRP-FACTOR)"] / df.loc[new_mask, "Qty"]).abs() >= 2500,
            df.loc[new_mask, "AMOUNT(MRP-FACTOR)"] * 0.18,
            df.loc[new_mask, "AMOUNT(MRP-FACTOR)"] * 0.05
        )

        # =========================
        # PAYABLE & BILLED
        # =========================
        df.loc[valid_mask, "PAYABLE"] = (
            df.loc[valid_mask, "NET AMT"]
            - df.loc[valid_mask, "GST AMT"]
            - df.loc[valid_mask, "MARGIN AMT"]
            + df.loc[valid_mask, "INPUT"]
        )
        df.loc[valid_mask, "billed amt"] = (
            df.loc[valid_mask, "AMOUNT(MRP-FACTOR)"]
            + df.loc[valid_mask, "INPUT"]
        )

        return df.round(2)

    # =========================
    # APPLY FILTERS
    # =========================
    df_f = df.copy()
    if selected_party != "All":
        df_f = df_f[df_f["TERTIARYNAMEfromDSR"] == selected_party]
    if from_date and to_date and "newdate" in df_f.columns:
        df_f = df_f[(df_f["newdate"] >= from_date) & (df_f["newdate"] <= to_date)]

    final_df = calculate(df_f)
    num_cols = final_df.select_dtypes(include="number").columns

    # =========================
    # SUMMARY
    # =========================
    if view_summary:
        st.subheader("Summary Report")
        summary = final_df.groupby("Stock remark")[num_cols].sum().reset_index()
        st.dataframe(summary, use_container_width=True)

    # =========================
    # FULL REPORT
    # =========================
    if view_report:
        st.subheader("Full Report")
        st.dataframe(final_df, use_container_width=True)
        st.subheader("Grand Total")
        st.dataframe(final_df[num_cols].sum().to_frame().T, use_container_width=True)
