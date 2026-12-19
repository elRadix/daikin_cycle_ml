#!/usr/bin/env python3
"""Manufacturer rating tables -> tools/reference_ratings/transcriptions/*.csv (#1047).

Reads the text layer of the Daikin documents listed in sources.json with
``pdftotext -layout`` and writes one CSV per source. It never invents a
value: a row whose number of cells does not match its column header is
reported and left out, and the caller fixes the parser, not the data.

The EEDEN17 (EBLQ-CV3) data book has an unreadable text layer on its
certification page; its CSV is a visual transcription that this script
does not touch (sources.json "extraction": "visual").

Usage (PDFs are not in the repository; their sha256 is checked):

    python3 tools/reference_ratings/extract.py --pdf-dir /path/to/pdfs
    python3 tools/reference_ratings/build.py

The PDF file names are the keys of sources.json plus ".pdf".
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
DATA = HERE / "transcriptions"
COLUMNS = (
    "source", "pdf_page", "printed_page", "table", "model", "indoor", "mode", "regime",
    "standard", "condition", "application", "t_out_db", "t_out_wb", "t_ewc", "t_ewc_note", "t_lwc",
    "plr_pct", "capacity_kw", "input_kw", "cop", "used_for", "shared_row", "quarantine", "note",
)
_NUM = r"-?\d+(?:[.,]\d+)?"


def _f(text: str) -> float:
    return float(text.replace(",", "."))


def _pages(pdf: Path) -> list[str]:
    out = subprocess.run(["pdftotext", "-layout", str(pdf), "-"], capture_output=True, text=True, check=True)
    return out.stdout.split("\f")


def _row(**kw: object) -> dict[str, object]:
    row: dict[str, object] = dict.fromkeys(COLUMNS, "")
    row.update(kw)
    return row


def _amb(text: str) -> tuple[float, float | str]:
    db, _, wb = text.partition("/")
    return _f(db), _f(wb) if wb else ""


def _ewc(text: str) -> tuple[float | str, str]:
    if text.startswith("("):
        return _f(text.strip("()")), "bracketed_in_source"
    return _f(text), ""


def _certification(page: str, *, header: str, stop: str, models: list[str], source: str, pdf_page: int,
                   printed_page: int | str, table: str, mode: str, used_col: bool = True,
                   standard: str = "EN 14511") -> list[dict[str, object]]:
    """Fixed-point rating rows: Tamb EWC LWC then (capacity, COP/EER) per model."""
    start = page.index(header)
    end = page.index(stop, start + len(header)) if stop else len(page)
    rx = re.compile(rf"^\s*(-?\d+(?:/-?\d+)?)\s+(\(?\d+\)?)\s+(\d+)\s+((?:{_NUM}(?:\s+|$))+)(.*)$")
    rows: list[dict[str, object]] = []
    for line in page[start:end].splitlines():
        m = rx.match(line)
        if not m:
            continue
        nums = m.group(4).split()
        if len(nums) != 2 * len(models):
            raise SystemExit(f"{source} p{pdf_page}: {len(nums)} cells for {len(models)} models: {line.strip()}")
        db, wb = _amb(m.group(1))
        ewc, ewc_note = _ewc(m.group(2))
        used = m.group(5).strip() if used_col else ""
        for i, model in enumerate(models):
            rows.append(_row(
                source=source, pdf_page=pdf_page, printed_page=printed_page, table=table, model=model, mode=mode,
                regime="en14511_rated", standard=standard, t_out_db=db, t_out_wb=wb, t_ewc=ewc,
                t_ewc_note=ewc_note, t_lwc=int(m.group(3)), capacity_kw=_f(nums[2 * i]),
                cop=_f(nums[2 * i + 1]), used_for=re.sub(r"\s{2,}", "; ", used),
            ))
    return rows


def _uni(page: str, *, header: str, stop: str, models: list[str], source: str, pdf_page: int,
         printed_page: int | str, table: str, mode: str) -> list[dict[str, object]]:
    """UNI/TS 11300 rows: condition, Tamb, LWC/LWE, PLR, then (capacity, COP/EER) per model."""
    start = page.index(header)
    end = page.index(stop, start + len(header))
    rx = re.compile(rf"^\s*([A-D])\*?\s+(-?\d+(?:/-?\d+)?)\s+(\d+)\s+(\d+)\s+((?:{_NUM}\s*)+)$")
    rows: list[dict[str, object]] = []
    for line in page[start:end].splitlines():
        m = rx.match(line)
        if not m:
            continue
        nums = m.group(5).split()
        if len(nums) != 2 * len(models):
            raise SystemExit(f"{source} p{pdf_page}: {len(nums)} cells for {len(models)} models: {line.strip()}")
        db, wb = _amb(m.group(2))
        for i, model in enumerate(models):
            rows.append(_row(
                source=source, pdf_page=pdf_page, printed_page=printed_page, table=table, model=model, mode=mode,
                regime="uni_ts_11300", standard="UNI/TS 11300", condition=m.group(1), t_out_db=db, t_out_wb=wb,
                t_lwc=int(m.group(3)), plr_pct=int(m.group(4)), capacity_kw=_f(nums[2 * i]),
                cop=_f(nums[2 * i + 1]),
            ))
    return rows


def _mark_shared(rows: list[dict[str, object]], note: str) -> None:
    """A row printed with the same values for every model is common, not per-model."""
    groups: dict[tuple[object, ...], list[dict[str, object]]] = {}
    for r in rows:
        key = (r["table"], r["mode"], r["condition"], r["t_out_db"], r["t_ewc_note"], r["t_lwc"], r["plr_pct"],
               r["used_for"])
        groups.setdefault(key, []).append(r)
    for group in groups.values():
        if len(group) > 2 and len({(r["capacity_kw"], r["cop"]) for r in group}) == 1:
            for r in group:
                r["shared_row"] = "1"
                r["note"] = note


def extract_4d126945e(pages: list[str]) -> list[dict[str, object]]:
    models = ["EPRA14DAV3", "EPRA16DAV3", "EPRA18DAV3", "EPRA14DAW1", "EPRA16DAW1", "EPRA18DAW1"]
    pg = pages[0]
    kw = {"models": models, "source": "daikin_4d126945e", "pdf_page": 1, "printed_page": "", "table": "4D126945E"}
    return (_certification(pg, header="heating mode", stop="cooling mode", mode="heating", **kw)
            + _certification(pg, header="cooling mode", stop="domestic hot water", mode="cooling", **kw))


def extract_eeden22a_ebla04_08(pages: list[str]) -> list[dict[str, object]]:
    pg = pages[33]
    src = {"source": "daikin_eeden22a_ebla04_08", "pdf_page": 34, "printed_page": 34, "table": "3D139368"}
    heat = _certification(pg, header="heating mode", stop="cooling mode", mode="heating", used_col=False,
                          models=["E(B/D)LA04E2(3)V3", "E(B/D)LA06E2(3)V3", "E(B/D)LA08E2(3)V3"], **src)
    cool = _certification(pg, header="cooling mode", stop="Seasonal data", mode="cooling", used_col=False,
                          models=["EBLA04E2(3)V3", "EBLA06E2(3)V3", "EBLA08E2(3)V3"], **src)
    return heat + cool


_EBLA_L = ["E(B/D)LA09DA(V3/3V3)", "E(B/D)LA11DA(V3/3V3)", "E(B/D)LA14DA(V3/3V3)", "E(B/D)LA16DA(V3/3V3)(7)",
           "E(B/D)LA09DA(W1/3W1)", "E(B/D)LA11DA(W1/3W1)", "E(B/D)LA14DA(W1/3W1)", "E(B/D)LA16DA(W1/3W1)(7)"]


def extract_eeden22_ebla09_16(pages: list[str]) -> list[dict[str, object]]:
    pg = pages[105]
    src = {"source": "daikin_eeden22_ebla09_16", "pdf_page": 106, "printed_page": 106, "table": "3D130658C"}
    first = _certification(pg, header="heating mode", stop="E(B/D)LA14DA(W1/3W1)", mode="heating", used_col=False,
                           models=_EBLA_L[:6], **src)
    second = _certification(pg, header="E(B/D)LA14DA(W1/3W1)", stop="cooling mode", mode="heating",
                            models=_EBLA_L[6:], **src)
    # The second block carries the "Used for" column of both blocks (same row order).
    for i, r in enumerate(first):
        r["used_for"] = second[(i // 6) * 2]["used_for"]
    heat = first + second
    _mark_shared(heat, "same values printed for every model (BAFA row), not a per-model rating")
    cool = _certification(pg, header="Nominal cooling capacity", stop="Seasonal data", mode="cooling",
                          models=["EBLA09DA(3)(V3/W1)", "EBLA11DA(3)(V3/W1)", "EBLA14DA(3)(V3/W1)",
                                  "EBLA16DA(3)(V3/W1)(7)"], **src)
    for r in cool:
        r["used_for"] = str(r["used_for"]).split(";")[0]
    pg = pages[106]
    src = {"source": "daikin_eeden22_ebla09_16", "pdf_page": 107, "printed_page": 107, "table": "3D130658C"}
    uni_heat = _uni(pg, header="heating mode", stop="cooling mode", mode="heating", models=_EBLA_L, **src)
    uni_cool = _uni(pg, header="cooling mode", stop="standby power", mode="cooling",
                    models=[m.replace("E(B/D)LA", "EBLA") for m in _EBLA_L], **src)
    for r in uni_cool:
        if r["condition"] == "D" and r["t_lwc"] == 18:
            r["note"] = "source footnote: minimum CC the unit can deliver in part load D"
    _mark_shared(uni_heat + uni_cool, "same values printed for every model, not a per-model rating")
    return heat + cool + uni_heat + uni_cool


_EPSK = ["EPSK06ARV3", "EPSK08ARV3", "EPSK08ARW1", "EPSK10ARV3", "EPSK10ARW1", "EPSK12ARW1", "EPSK14ARW1"]


def extract_eeden25_epsk(pages: list[str]) -> list[dict[str, object]]:
    pg = pages[39]
    src = {"source": "daikin_eeden25_epsk", "pdf_page": 40, "printed_page": 40, "table": "4D155514",
           "models": _EPSK}
    heat = _certification(pg, header="heating mode", stop="cooling mode", mode="heating", **src)
    cool = _certification(pg, header="Nominal cooling capacity", stop="Seasonal data", mode="cooling", **src)
    for r in cool:
        r["used_for"] = str(r["used_for"]).split(";")[0]
    pg = pg[pg.index("4D155514") + len("4D155514"):]  # second table on the same page
    uni_heat = _uni(pg, header="heating mode", stop="cooling mode", mode="heating", **src)
    uni_cool = _uni(pg, header="cooling mode", stop="4D155514", mode="cooling", **src)
    _mark_shared(uni_heat + uni_cool, "same values printed for every model, not a per-model rating")
    return heat + cool + uni_heat + uni_cool


def extract_eeden22a_epra14_18(pages: list[str]) -> list[dict[str, object]]:
    pg = pages[14]
    models = ["EPRA14DV37", "EPRA16DV37", "EPRA18DV37"]
    src = {"source": "daikin_eeden22a_epra14_18", "pdf_page": 15, "printed_page": 15,
           "table": "Technical specifications ETBX16E6V7"}
    cap = re.search(r"Heating capacity\s+Min\.\s+kW\s+(.*)\n.*\n\s+Max\.\s+kW\s+(.*)", pg)
    inp = re.search(r"Heating\s+Min\.\s+kW\s+(.*)\n.*\n\s+Max\.\s+kW\s+(.*)", pg)
    if not cap or not inp:
        raise SystemExit("EPRA p15: min/max rows not found")
    rows: list[dict[str, object]] = []
    for regime, cap_line, inp_line in (("min_output", cap.group(1), inp.group(1)),
                                       ("max_output", cap.group(2), inp.group(2))):
        caps = re.findall(rf"({_NUM}) \(1\)", cap_line)
        inps = re.findall(rf"({_NUM}) \(5\)", inp_line)
        if len(caps) != 3 or len(inps) != 3:
            raise SystemExit(f"EPRA p15: {regime} cells {caps} {inps}")
        for model, c, p in zip(models, caps, inps):
            rows.append(_row(
                model=model, indoor="ETBX16E6V7", mode="heating", regime=regime, standard="EN 14511",
                t_out_db=7, capacity_kw=_f(c), input_kw=_f(p),
                note="footnote (1): EN14511, heated water dT 3~8 C at Ta 7 C; leaving water temperature not stated; "
                     "input footnote (5): total indoor + outdoor incl. circulation pump",
                **src))
    return rows


def extract_ecpen27_500(pages: list[str]) -> list[dict[str, object]]:
    sys.path.insert(0, str(HERE))
    from catalogue_map import PAGES, page_label  # noqa: PLC0415

    rx = re.compile(r"A\s*(-?\d+)°C/W\s*(\d+)°C\s+Max\.\s+(?:kW\s+)?(.*)$")
    cells: dict[tuple[str, int, int], dict[str, object]] = {}
    for pdf_page, (indoor, models) in PAGES.items():
        found = 0
        for line in pages[pdf_page - 1].splitlines():
            m = rx.search(line)
            if not m:
                continue
            vals = m.group(3).split()
            if len(vals) != len(models):
                raise SystemExit(f"catalogue p{pdf_page}: {len(vals)} cells for {len(models)} models")
            found += 1
            for model, val in zip(models, vals):
                if val == "-":
                    continue
                cap, _, inp = val.partition("/")
                key = (model, int(m.group(1)), int(m.group(2)))
                rec = cells.get(key)
                if rec is None:
                    cells[key] = _row(
                        source="daikin_ecpen27_500_heating", pdf_page=pdf_page, printed_page=page_label(pdf_page),
                        table="Efficiency data", model=model, indoor=indoor or "", mode="heating",
                        regime="max_output", standard="EN 14511", t_out_db=int(m.group(1)), t_lwc=int(m.group(2)),
                        capacity_kw=_f(cap), input_kw=_f(inp),
                    )
                elif (rec["capacity_kw"], rec["input_kw"]) != (_f(cap), _f(inp)):
                    raise SystemExit(f"catalogue {key}: p{rec['pdf_page']} and p{pdf_page} disagree")
                else:
                    rec["indoor"] = "; ".join(x for x in (str(rec["indoor"]), indoor or "") if x)
                    rec["pdf_page"] = f"{rec['pdf_page']};{pdf_page}"
        if not found:
            raise SystemExit(f"catalogue p{pdf_page}: no rows")
    rows = list(cells.values())
    for r in rows:
        r["printed_page"] = ";".join(str(page_label(int(p))) for p in str(r["pdf_page"]).split(";"))
    return rows + _erra_min_nom(pages, PAGES[56][1], page_label(56))


def _erra_min_nom(pages: list[str], models: list[str], printed: int) -> list[dict[str, object]]:
    """ERRA Min./Nom./Max. rows (PDF p56). Max duplicates the A7/W35 Max. cell; min and nominal are kept.

    Footnotes on the page: (1) capacity EN14511, heated water dT 3~8 C at Ta 7 C (no leaving water
    temperature); (2) Ta DB/WB 7/6 C, LWC 35 C (dT 5 C); (3) total input of indoor and outdoor units
    including the circulation pump.
    """
    page = pages[55]
    cap = re.search(r"Heating capacity\s+Min\./Nom\./Max\.\s+kW\s+(.*)", page)
    inp = re.search(r"Power input\s+Heating\s+Min\./Nom\./Max\.\s+kW\s+(.*)", page)
    if not cap or not inp:
        raise SystemExit("catalogue p56: Min./Nom./Max. rows not found")
    cell = re.compile(rf"({_NUM})\(\d\)/({_NUM})\(\d\)/({_NUM})\(\d\)")
    caps, inps = cell.findall(cap.group(1)), cell.findall(inp.group(1))
    if len(caps) != len(models) or len(inps) != len(models):
        raise SystemExit("catalogue p56: Min./Nom./Max. cell count")
    src = {"source": "daikin_ecpen27_500_heating", "pdf_page": 56, "printed_page": printed,
           "table": "Technical specifications", "mode": "heating", "standard": "EN 14511", "indoor": "ELVH-E"}
    rows: list[dict[str, object]] = []
    for model, c, p in zip(models, caps, inps):
        rows.append(_row(model=model, regime="min_output", t_out_db=7, capacity_kw=_f(c[0]), input_kw=_f(p[0]),
                         note="footnote (1): leaving water temperature not stated; input footnote (3)", **src))
        rows.append(_row(model=model, regime="en14511_rated", t_out_db=7, t_out_wb=6, t_lwc=35,
                         capacity_kw=_f(c[1]), input_kw=_f(p[1]), note="nominal, footnote (2)", **src))
    return rows


EXTRACTORS = {
    "daikin_4d126945e": extract_4d126945e,
    "daikin_eeden22a_ebla04_08": extract_eeden22a_ebla04_08,
    "daikin_eeden22_ebla09_16": extract_eeden22_ebla09_16,
    "daikin_eeden25_epsk": extract_eeden25_epsk,
    "daikin_eeden22a_epra14_18": extract_eeden22a_epra14_18,
    "daikin_ecpen27_500_heating": extract_ecpen27_500,
}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--pdf-dir", type=Path, required=True)
    args = ap.parse_args(argv)
    sources = json.loads((HERE / "sources.json").read_text(encoding="utf-8"))
    DATA.mkdir(exist_ok=True)
    for key, fn in EXTRACTORS.items():
        pdf = args.pdf_dir / f"{key}.pdf"
        digest = hashlib.sha256(pdf.read_bytes()).hexdigest()
        if digest != sources[key]["sha256"]:
            raise SystemExit(f"{pdf}: sha256 {digest} does not match sources.json")
        rows = fn(_pages(pdf))
        with (DATA / f"{key}.csv").open("w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=COLUMNS, lineterminator="\n")
            w.writeheader()
            w.writerows(rows)
        print(f"{key}: {len(rows)} rows")
    return 0


if __name__ == "__main__":
    sys.exit(main())
