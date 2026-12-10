"""Figure 1 (workflow). Writes fig1_workflow.drawio (editable in draw.io) and fig1_preview.html (rendered to PNG)."""
from xml.sax.saxutils import escape, quoteattr

INK, MUTED = "#1f2937", "#4b5563"
OFF_FC, OFF_E = "#eef3fb", "#3b6fb6"
ON_FC, ON_E = "#fdf2e6", "#c86f1c"
IMP_FC, IMP_E = "#fff4d6", "#b7791f"

# id: (x, y, w, h, title, body lines, kind)   kind: imp / std / chain
W, H = 220, 115
NODES = {
    "s1": (45, 65, W, H, "Step 1: Data and checks",
           ["FinSurvival Borrow -> Liquidation", "(Aave V2, Zenodo .rds files)", "join checks, conflicting ids removed"], "std"),
    "s2": (315, 65, W, H, "Step 2: Labels, split, features  [RQ1]",
           ["label 1/0 within 17.43 days, else unknown", "windows end one horizon before use", "KS filter (compared in RQ1)"], "imp"),
    "s3": (585, 65, W, H, "Step 3: Models  [RQ1]",
           ["XGBoost: PCA / no PCA / no PCA + KS", "5 seeds, fixed parameters", "early stopping on its own window"], "imp"),
    "s4": (855, 65, W, H, "Step 4: Probabilities  [RQ2]",
           ["isotonic map: fitted once or", "updated each quarter (complete labels)", "vs. past liquidation rate"], "imp"),
    "s5": (855, 265, W, H, "Step 5: Tiers and policy  [RQ2, RQ3]",
           ["cut-offs chosen on a held-out window", "tier per borrow, at its own time", "policies at equal collateral"], "imp"),
    "s6": (585, 265, W, H, "Step 6: Oracle script",
           ["Ape script, signs with oracle key", "batches of 100 tiers", "model version + SHA-256 hash"], "std"),
    "s8": (315, 265, W, H, "Step 8: Tests and evaluation  [RQ4]",
           ["stateful tests vs. reference model", "same sequences on v1 and v2", "gas at the same state; demo"], "imp"),
    "so": (585, 490, W, 170, "Step 6: ScoreOracle.vy",
           ["register_model(hash, version)", "set_score(wallet, tier, version)", "only the oracle may write",
            "stale or old version = tier B", "event ScoreUpdated"], "chain"),
    "lp": (315, 490, W, 170, "Step 7: LendingPool.vy (v2)  [RQ4]",
           ["per-tranche terms: A 120/110%,", "B 150/130%, C rejected", "borrow, withdraw: value >= sum required",
            "liquidate: value < sum maintenance", "repay/liquidate reduce terms pro rata"], "chain"),
    "po": (45, 490, W, 75, "PriceOracle.vy", ["mock ETH/USD price (set_price)"], "chain2"),
    "tk": (45, 585, W, 75, "Test ERC-20 tokens", ["mWETH (collateral), mUSDC (loan)"], "chain2"),
}
ZONES = [
    ("zoff", 20, 20, 1080, 390, OFF_FC, OFF_E,
     "OFF-CHAIN  (Python: pandas, scikit-learn, XGBoost, Ape, Hypothesis, Streamlit)"),
    ("zon", 20, 440, 1080, 245, ON_FC, ON_E, "ON-CHAIN  (Vyper 0.4.3 contracts; Anvil and Ethereum Sepolia)"),
]
# (id, [points], dashed, both ends)
EDGES = [
    ("e1", [(265, 122), (315, 122)], False, False),
    ("e2", [(535, 122), (585, 122)], False, False),
    ("e3", [(805, 122), (855, 122)], False, False),
    ("e4", [(965, 180), (965, 265)], False, False),
    ("e5", [(855, 322), (805, 322)], False, False),
    ("e6", [(695, 380), (695, 490)], False, False),
    ("e7", [(585, 575), (535, 575)], False, False),
    ("e8", [(265, 527), (315, 527)], False, False),
    ("e9", [(265, 622), (315, 622)], False, False),
    ("e10", [(425, 380), (425, 490)], False, True),
    ("e11", [(900, 180), (900, 222), (480, 222), (480, 265)], True, False),
]
# (text, center x, center y, background)
LABELS = [
    ("raw<br>tables", 290, 95, OFF_FC), ("train / val /<br>test sets", 560, 95, OFF_FC),
    ("model<br>scores", 830, 95, OFF_FC), ("calibrated<br>P(liquidation)", 1025, 222, OFF_FC),
    ("tier +<br>model hash", 830, 295, OFF_FC), ("predictions, metrics", 690, 222, OFF_FC),
    ("tx: register_model,<br>set_score", 770, 425, "#ffffff"), ("get_tier()", 560, 555, ON_FC),
    ("price", 290, 512, ON_FC), ("tokens", 290, 607, ON_FC),
    ("tx + receipts<br>(gas used)", 352, 425, "#ffffff"),
]
LEGEND = [(45, 280, IMP_FC, IMP_E, "Step that answers a research question"),
          (45, 310, "#ffffff", INK, "Standard step"),
          (45, 340, "#ffffff", ON_E, "Smart contract")]


def style_of(kind):
    if kind == "imp":
        return IMP_FC, IMP_E
    if kind == "std":
        return "#ffffff", INK
    return ("#ffffff", ON_E) if kind == "chain2" else (IMP_FC, ON_E)


def label_html(title, lines):
    return f"<b style='font-size:12px'>{title}</b><br><span style='color:{MUTED}'>" + "<br>".join(lines) + "</span>"


# ---------------- draw.io ----------------
cells = ['<mxCell id="0"/>', '<mxCell id="1" parent="0"/>']
for zid, x, y, w, h, fc, ec, title in ZONES:
    cells.append(f'<mxCell id="{zid}" value="" style="rounded=1;arcSize=3;whiteSpace=wrap;html=1;fillColor={fc};'
                 f'strokeColor={ec};strokeWidth=1.5;" vertex="1" parent="1"><mxGeometry x="{x}" y="{y}" width="{w}" '
                 f'height="{h}" as="geometry"/></mxCell>')
    cells.append(f'<mxCell id="{zid}t" value={quoteattr(f"<b>{escape(title)}</b>")} style="text;html=1;align=left;'
                 f'verticalAlign=middle;fontSize=12;fontColor={ec};" vertex="1" parent="1"><mxGeometry x="{x + 12}" '
                 f'y="{y + 6}" width="700" height="24" as="geometry"/></mxCell>')
for nid, (x, y, w, h, title, lines, kind) in NODES.items():
    fc, ec = style_of(kind)
    cells.append(f'<mxCell id="{nid}" value={quoteattr(label_html(title, lines))} style="rounded=1;arcSize=8;'
                 f'whiteSpace=wrap;html=1;fillColor={fc};strokeColor={ec};strokeWidth=1.5;fontSize=10;'
                 f'fontColor={INK};spacing=6;" vertex="1" parent="1"><mxGeometry x="{x}" y="{y}" width="{w}" '
                 f'height="{h}" as="geometry"/></mxCell>')
for eid, pts, dashed, both in EDGES:
    st = (f"edgeStyle=none;html=1;endArrow=block;endFill=1;strokeColor={'#9ca3af' if dashed else INK};strokeWidth=1.2;"
          + ("dashed=1;" if dashed else "") + ("startArrow=block;startFill=1;" if both else ""))
    (sx, sy), (tx, ty), mids = pts[0], pts[-1], pts[1:-1]
    way = "".join(f'<mxPoint x="{a}" y="{b}"/>' for a, b in mids)
    cells.append(f'<mxCell id="{eid}" style="{st}" edge="1" parent="1"><mxGeometry relative="1" as="geometry">'
                 f'<mxPoint x="{sx}" y="{sy}" as="sourcePoint"/><mxPoint x="{tx}" y="{ty}" as="targetPoint"/>'
                 + (f'<Array as="points">{way}</Array>' if mids else "") + '</mxGeometry></mxCell>')
for i, (txt, cx, cy, bg) in enumerate(LABELS):
    w, h = 110, 30
    cells.append(f'<mxCell id="l{i}" value={quoteattr(f"<i>{txt}</i>")} style="text;html=1;align=center;'
                 f'verticalAlign=middle;fontSize=9;fontColor={INK};labelBackgroundColor={bg};" vertex="1" parent="1">'
                 f'<mxGeometry x="{cx - w / 2}" y="{cy - h / 2}" width="{w}" height="{h}" as="geometry"/></mxCell>')
for i, (x, y, fc, ec, txt) in enumerate(LEGEND):
    cells.append(f'<mxCell id="g{i}" value="" style="rounded=1;arcSize=15;html=1;fillColor={fc};strokeColor={ec};'
                 f'strokeWidth=1.5;" vertex="1" parent="1"><mxGeometry x="{x}" y="{y}" width="28" height="18" '
                 f'as="geometry"/></mxCell>')
    cells.append(f'<mxCell id="gt{i}" value={quoteattr(txt)} style="text;html=1;align=left;verticalAlign=middle;'
                 f'fontSize=10;fontColor={INK};" vertex="1" parent="1"><mxGeometry x="{x + 36}" y="{y - 3}" '
                 f'width="200" height="24" as="geometry"/></mxCell>')

xml = ('<mxfile host="app.diagrams.net"><diagram name="Figure 1" id="fig1"><mxGraphModel dx="1100" dy="720" grid="1" '
       'gridSize="10" page="1" pageWidth="1120" pageHeight="720" math="0" shadow="0"><root>'
       + "".join(cells) + "</root></mxGraphModel></diagram></mxfile>")
open("fig1_workflow.drawio", "w", encoding="utf-8").write(xml)

# ---------------- HTML preview (same geometry) ----------------
F = "font-family:Helvetica,Arial,sans-serif;"
divs = []
for zid, x, y, w, h, fc, ec, title in ZONES:
    divs.append(f'<div style="position:absolute;left:{x}px;top:{y}px;width:{w}px;height:{h}px;background:{fc};'
                f'border:1.5px solid {ec};border-radius:10px;box-sizing:border-box"></div>')
    divs.append(f'<div style="position:absolute;left:{x + 12}px;top:{y + 10}px;font-size:12px;font-weight:bold;'
                f'color:{ec}">{escape(title)}</div>')
for nid, (x, y, w, h, title, lines, kind) in NODES.items():
    fc, ec = style_of(kind)
    divs.append(f'<div style="position:absolute;left:{x}px;top:{y}px;width:{w}px;height:{h}px;background:{fc};'
                f'border:1.5px solid {ec};border-radius:8px;box-sizing:border-box;display:flex;align-items:center;'
                f'justify-content:center;text-align:center;font-size:10px;line-height:1.35;color:{INK};padding:6px">'
                f'<div>{label_html(title, lines)}</div></div>')
for txt, cx, cy, bg in LABELS:
    divs.append(f'<div style="position:absolute;left:{cx - 55}px;top:{cy - 15}px;width:110px;height:30px;display:flex;'
                f'align-items:center;justify-content:center;text-align:center;font-size:9px;font-style:italic;'
                f'color:{INK}"><span style="background:{bg};line-height:1.25">{txt}</span></div>')
for x, y, fc, ec, txt in LEGEND:
    divs.append(f'<div style="position:absolute;left:{x}px;top:{y}px;width:28px;height:18px;background:{fc};'
                f'border:1.5px solid {ec};border-radius:4px;box-sizing:border-box"></div>'
                f'<div style="position:absolute;left:{x + 36}px;top:{y + 2}px;font-size:10px;color:{INK}">{txt}</div>')
paths = []
for eid, pts, dashed, both in EDGES:
    col = "#9ca3af" if dashed else INK
    d = " ".join(f"{a},{b}" for a, b in pts)
    paths.append(f'<polyline points="{d}" fill="none" stroke="{col}" stroke-width="1.2" '
                 + ('stroke-dasharray="5,4" ' if dashed else "")
                 + f'marker-end="url(#m{"g" if dashed else ""})" ' + ('marker-start="url(#ms)" ' if both else "") + "/>")
svg = ('<svg style="position:absolute;left:0;top:0" width="1120" height="700"><defs>'
       f'<marker id="m" viewBox="0 0 10 10" refX="10" refY="5" markerWidth="7" markerHeight="7" orient="auto">'
       f'<path d="M0,0 L10,5 L0,10 z" fill="{INK}"/></marker>'
       f'<marker id="mg" viewBox="0 0 10 10" refX="10" refY="5" markerWidth="7" markerHeight="7" orient="auto">'
       f'<path d="M0,0 L10,5 L0,10 z" fill="#9ca3af"/></marker>'
       f'<marker id="ms" viewBox="0 0 10 10" refX="0" refY="5" markerWidth="7" markerHeight="7" orient="auto">'
       f'<path d="M10,0 L0,5 L10,10 z" fill="{INK}"/></marker></defs>' + "".join(paths) + "</svg>")
# labels and boxes above zones, arrows above zones but below labels
html = (f'<html><body style="margin:0;background:white;{F}"><div style="position:relative;width:1120px;height:700px">'
        + "".join(divs[:4]) + svg + "".join(divs[4:]) + "</div></body></html>")
open("fig1_preview.html", "w", encoding="utf-8").write(html)
print("ok")
