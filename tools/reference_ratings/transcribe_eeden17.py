#!/usr/bin/env python3
"""EEDEN17 (EBLQ-CV3 data book) -> transcriptions/daikin_eeden17_eblq.csv (#1047).

The certification page (PDF 19, printed 17) has no readable text layer:
the values below were read from a 400 dpi render of the page. The
seasonal blocks (PDF 7 and 9) were read from the text layer and checked
against the render; merged cells are noted. Rows marked Tbiv repeat the
A or TOL condition and are not transcribed.
"""
import csv
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from extract import COLUMNS, _row  # noqa: E402
S = "daikin_eeden17_eblq"
rows = []
# PDF 19 (printed 17), table "Rated data for certification programmes - heating mode"
H = {
 "*(B/D)LQ05*": [
  ("EHPA", "10/8", 30, 35, 4.47, 5.12), ("EHPA, NF PAC, Microgeneration", "7/6", 30, 35, 4.40, 5.00),
  ("EHPA, NF PAC, Microgeneration, SPF", "2/1", "", 35, 3.27, 4.02), ("EHPA, NF PAC", "-7/-8", "", 35, 4.37, 2.71),
  ("EHPA", "-15", "", 35, 3.11, 1.74), ("EHPA, NF PAC", "7/6", 40, 45, 4.03, 3.58),
  ("EHPA, NF PAC", "-7/-8", "", 45, 4.20, 2.15), ("Danish incentive", "2/1", 47, 55, 4.20, 2.13),
  ("Danish incentive", "-7/-8", 47, 55, 3.81, 1.55), ("EHPA", "7/6", 47, 55, 4.20, 2.70),
  ("EHPA", "-7/-8", "", 55, 3.81, 1.55)],
 "*(B/D)LQ07*": [
  ("EHPA", "10/8", 30, 35, 7.00, 4.90), ("EHPA, NF PAC, Microgeneration", "7/6", 30, 35, 7.00, 4.52),
  ("EHPA, NF PAC, Microgeneration, SPF", "2/1", "", 35, 4.50, 3.71), ("EHPA, NF PAC", "-7/-8", "", 35, 6.40, 2.34),
  ("EHPA", "-15", "", 35, 4.81, 1.79), ("EHPA, NF PAC", "7/6", 40, 45, 6.90, 3.42),
  ("EHPA, NF PAC", "-7/-8", "", 45, 5.94, 2.02), ("Danish incentive", "2/1", 47, 55, 6.10, 2.20),
  ("Danish incentive", "-7/-8", 47, 55, 5.50, 1.69), ("EHPA", "7/6", 47, 55, 6.10, 2.75),
  ("EHPA", "-7/-8", "", 55, 5.50, 1.69)],
}
for model, lst in H.items():
    for used, amb, ewc, lwc, hc, cop in lst:
        db, _, wb = amb.partition("/")
        note = "capacity cell highlighted yellow in the source" if (model, amb, lwc, hc) == ("*(B/D)LQ07*", "-7/-8", 45, 5.94) else ""
        rows.append(_row(source=S, pdf_page=19, printed_page=17, table="Rated data for certification programmes - heating mode",
                         model=model, mode="heating", regime="en14511_rated", standard="EN 14511", t_out_db=float(db),
                         t_out_wb=float(wb) if wb else "", t_ewc=ewc, t_lwc=lwc, capacity_kw=hc, cop=cop, used_for=used, note=note))
for model, cc, eer in (("*BLQ05*", 3.88, 4.07), ("*BLQ07*", 5.20, 3.80)):
    rows.append(_row(source=S, pdf_page=19, printed_page=17, table="Rated data for certification programmes - cooling mode",
                     model=model, mode="cooling", regime="en14511_rated", standard="EN 14511", t_out_db=35.0, t_ewc=23,
                     t_lwc=18, capacity_kw=cc, cop=eer, used_for="IT 65% + D1 Tariff"))
# PDF 9 (printed 7): average climate, water outlet 35 C; PDF 7 (printed 5): average climate, water outlet 55 C.
SEAS = {
 (9, 7, "average climate, water outlet 35 C", 35): {
   "A": ("-7/-8", (2.90, 4.01), (2.57, 6.20), ""), "B": ("2/1", (4.21, 2.40), (4.00, 3.77), ""),
   "C": ("7/6", (5.85, 1.70), (5.75, 2.59), ""), "D": ("12/11", (7.71, 2.04), (7.27, 2.61), ""),
   "TOL": ("-10", (2.52, 4.36), (2.15, 5.81), "")},
 (7, 5, "average climate, water outlet 55 C", 55): {
   "A": ("-7/-8", (1.98, 3.60), (1.98, 5.50), "COPd printed once in a cell merged across both models"),
   "B": ("2/1", (3.10, 2.10), (3.17, 3.20), ""), "C": ("7/6", (4.27, 2.80), (4.20, 3.60), ""),
   "D": ("12/11", (6.33, 2.70), (5.82, 3.40), ""), "TOL": ("-10", (1.65, 4.20), (1.74, 3.10), "")},
}
for (pdf, printed, app, wtol), conds in SEAS.items():
    for cond, (amb, m5, m7, note) in conds.items():
        db, _, wb = amb.partition("/")
        for model, (copd, pdh) in (("EBLQ05CV3", m5), ("EBLQ07CV3", m7)):
            rows.append(_row(source=S, pdf_page=pdf, printed_page=printed, table="2-1 Technical Specifications", model=model,
                             mode="heating", regime="en14825_seasonal", standard="EN 14825", condition=cond, application=app,
                             t_out_db=float(db), t_out_wb=float(wb) if wb else "", t_lwc=wtol if cond == "TOL" else "",
                             capacity_kw=pdh, cop=copd,
                             note="; ".join(x for x in (note, "WTOL printed" if cond == "TOL" else "leaving water temperature not printed for this condition") if x)))
out = Path(__file__).resolve().parent / 'transcriptions' / 'daikin_eeden17_eblq.csv'
with open(out, 'w', newline='', encoding='utf-8') as fh:
    w = csv.DictWriter(fh, fieldnames=COLUMNS, lineterminator='\n')
    w.writeheader()
    w.writerows(rows)
print(len(rows))
