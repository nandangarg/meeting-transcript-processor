"""Build an MOM Excel file from a JSON content file.

Usage: python3 mom_xlsx.py moms/<name>.json [out.xlsx]
JSON keys: title, details[[k,v]], summary[[topic,text]], actions[[#,action,owner,support,due,priority,status,notes]], assumptions[str].
Requires openpyxl (outside the stdlib-only core; this is a standalone helper).
"""
import json, sys
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill, Border, Side

src = sys.argv[1]
out = sys.argv[2] if len(sys.argv) > 2 else src.rsplit(".", 1)[0] + ".xlsx"
d = json.load(open(src))
wb = Workbook()
HDR = PatternFill("solid", fgColor="1F3864"); thin = Side(style="thin", color="BFBFBF")
B = Border(left=thin, right=thin, top=thin, bottom=thin)
wrap = Alignment(wrap_text=True, vertical="top")

def header(ws, row, labels):
    for i, l in enumerate(labels, 1):
        c = ws.cell(row=row, column=i, value=l)
        c.font = Font(bold=True, color="FFFFFF"); c.fill = HDR; c.alignment = wrap; c.border = B

def widths(ws, ws_w):
    for i, w in enumerate(ws_w):
        ws.column_dimensions[chr(65 + i)].width = w

ws = wb.active; ws.title = "Discussion Summary"
ws["A1"] = d["title"]; ws["A1"].font = Font(bold=True, size=14)
r = 3
for k, v in d["details"]:
    ws.cell(r, 1, k).font = Font(bold=True); ws.cell(r, 1).alignment = wrap
    ws.cell(r, 2, v).alignment = wrap; r += 1
r += 1; header(ws, r, ["Topic", "Discussion"]); r += 1
for k, v in d["summary"]:
    ws.cell(r, 1, k).font = Font(bold=True)
    ws.cell(r, 2, v)
    for c in (1, 2): ws.cell(r, c).alignment = wrap; ws.cell(r, c).border = B
    r += 1
widths(ws, [34, 120])

wa = wb.create_sheet("Action Items")
header(wa, 1, ["#", "Action Item", "Owner", "Support / Follow-up", "Due / Timing", "Priority", "Status", "Notes"])
for i, row in enumerate(d["actions"], 2):
    for j, v in enumerate(row, 1):
        c = wa.cell(i, j, v); c.alignment = wrap; c.border = B
wa.freeze_panes = "A2"; wa.auto_filter.ref = wa.dimensions
widths(wa, [5, 60, 26, 24, 24, 10, 10, 60])

wn = wb.create_sheet("Notes & Assumptions")
header(wn, 1, ["Notes & Assumptions"])
for i, t in enumerate(d["assumptions"], 2):
    wn.cell(i, 1, t).alignment = wrap
widths(wn, [140])
wb.save(out); print(out)
