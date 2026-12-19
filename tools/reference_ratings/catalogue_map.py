"""Column map for the 'Max.' tables of the Daikin heating catalogue ECPEN27-500 (#1047).

PDF page -> (indoor series printed on that page, outdoor models in column
order). Each column list was checked against the page header; extract.py
refuses a row whose cell count differs. A column label is the outdoor code
exactly as printed (no revision letter is added).
"""
EPSKS = ["EPSKS04AV3", "EPSKS06AV3", "EPSKS07AV3"]
EPSK = ["EPSK06AV3", "EPSK08AV3", "EPSK10AV3", "EPSK08AW1", "EPSK10AW1", "EPSK12AW1", "EPSK14AW1"]
EPRA = ["EPRA08EV3", "EPRA10EV3", "EPRA12EV3", "EPRA08EW1", "EPRA10EW1", "EPRA12EW1",
        "EPRA14DV37", "EPRA16DV37", "EPRA18DV37", "EPRA14DW17", "EPRA16DW17", "EPRA18DW17"]
ERRA = ["ERRA08EV37", "ERRA10EV37", "ERRA12EV37", "ERRA08EW17", "ERRA10EW17", "ERRA12EW17"]
ERLA = ["ERLA11DV38", "ERLA14DV38", "ERLA16DV38", "ERLA11DW18", "ERLA14DW18", "ERLA16DW18"]
ERGA = ["ERGA04EV", "ERGA06EVH", "ERGA08EVH7"]
EDLA_S = ["EDLA04E(3)V3", "EDLA06E(3)V3", "EDLA08E(3)V3"]
EBLA_S = ["EBLA04E(3)V3", "EBLA06E(3)V3", "EBLA08E(3)V3"]
EDLA_L = ["EDLA09D(3)V3/D(3)W1", "EDLA11D(3)V3/D(3)W1", "EDLA14D(3)V3/D(3)W1", "EDLA16D(3)V3/D(3)W1"]
EBLA_L = ["EBLA09D(3)V3/D(3)W1", "EBLA11D(3)V3/D(3)W1", "EBLA14D(3)V3/D(3)W1", "EBLA16D(3)V3(7)/D(3)W1(7)"]
# PDF 70 (EBVH-D + ERLA) is left out: its text layer puts the values on
# other lines than the row labels; the eight other ERLA pages carry the
# same cells.
PAGES = {
    28: ("EPVX07A", EPSKS), 29: ("EPVX10-14A", EPSK), 30: ("EPSX07A", EPSKS), 31: ("EPSX10-14A", EPSK),
    32: ("EPSXB07A", EPSKS), 33: ("EPSXB10-14A", EPSK), 34: ("EPBX07A", EPSKS), 35: ("EPBX10-14A", EPSK),
    42: ("ETVH-E", EPRA), 43: ("ETVX-E", EPRA), 44: ("ETVZ-E", EPRA), 45: ("ETSH-E", EPRA), 46: ("ETSHB-E", EPRA),
    47: ("ETSX-E", EPRA), 48: ("ETSXB-E", EPRA), 49: ("ETBH-E", EPRA), 50: ("ETBX-E", EPRA),
    56: ("ELVH-E", ERRA), 57: ("ELVX-E", ERRA), 58: ("ELVZ-E", ERRA), 59: ("ELSH-E", ERRA), 60: ("ELSHB-E", ERRA),
    61: ("ELSX-E", ERRA), 62: ("ELSXB-E", ERRA), 63: ("ELBH-E", ERRA), 64: ("ELBX-E", ERRA),
    71: ("EBVX-D", ERLA), 72: ("EBVZ-D", ERLA), 74: ("EBSH-D", ERLA), 75: ("EBSHB-D", ERLA),
    76: ("EBSX-D", ERLA), 77: ("EBSXB-D", ERLA), 78: ("EBBH-D", ERLA), 79: ("EBBX-D", ERLA),
    84: ("EHVH-E", ERGA), 85: ("EHVX-E", ERGA), 86: ("EHVZ-E", ERGA), 87: ("EHSH-E", ERGA), 88: ("EHSHB-E", ERGA),
    89: ("EHSX-E", ERGA), 90: ("EHSXB-E", ERGA), 92: ("EHBH-E", ERGA), 93: ("EHBX-E", ERGA),
    98: (None, EDLA_S), 99: (None, EBLA_S), 100: (None, EDLA_L), 101: (None, EBLA_L),
}


# The printed page number is the PDF page + 76 (front matter): PDF 28 is
# printed page 104, PDF 56 is 132, PDF 98 is 174.
PRINTED_OFFSET = 76


def page_label(pdf_page: int) -> int:
    return pdf_page + PRINTED_OFFSET
