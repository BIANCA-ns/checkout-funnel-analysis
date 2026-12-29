"""Build the packaged three-page Tableau workbook (.twbx) from outputs/funnel_users.csv.

The extract is one small table of counts. The `view` column says which chart a row belongs to,
so the page filters (period, region, device) can act on every chart. Rates are calculated in
Tableau as SUM(n) / SUM(base), so they stay correct under any filter.
Checked in Tableau Public 2026.3.
"""
import tempfile
import uuid
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape, quoteattr
import pandas as pd
from tableauhyperapi import (Connection, CreateMode, HyperProcess, Inserter, NULLABLE, SchemaName,
                             SqlType, TableDefinition, TableName, Telemetry)

ROOT = Path(__file__).resolve().parents[1]
NAME = "checkout_funnel"
DS = "federated.checkoutfunnel"
MAIN, GOLD, INK, SOFT, LINE, PANEL, MUTED = "#be185d", "#f6b93b", "#3b0a22", "#75566a", "#f0dde6", "#fdf4f8", "#dcc3cf"
FONT = "Arial"
# Format features the workbook relies on. Naming them keeps the file readable by older versions too.
FEATURES = ["BasicButtonObject", "BasicButtonObjectTextSupport", "SetMembershipControl", "SheetIdentifierTracking",
            "SortTagCleanup", "WindowsPersistSimpleIdentifiers", "ZoneBackgroundTransparency"]

# ====================== data ======================
FLAGS = ["viewed", "added_to_cart", "started_checkout", "submitted_shipping", "submitted_payment", "purchased"]
STEPS = ["Viewed", "Cart", "Checkout", "Shipping", "Payment", "Bought"]
MOVES = ["View to cart", "Cart to checkout", "Checkout to shipping", "Shipping to payment", "Payment to bought"]
SEGMENTS = {("Web", "Web"): (1, "Desktop"), ("iOS", "v5 (legacy)"): (2, "iOS, old app"),
            ("iOS", "v6 (redesign)"): (3, "iOS, new app"), ("Android", "v5 (legacy)"): (4, "Android, old app"),
            ("Android", "v6 (redesign)"): (5, "Android, new app")}
METHODS = {"card": "Card", "wallet": "Digital wallet", "paypal": "PayPal"}
ERRORS = {"wallet_token_timeout": "Wallet timed out", "card_declined": "Card declined",
          "insufficient_funds": "Insufficient funds", "network_timeout": "Network timeout",
          "address_mismatch": "Address mismatch", "not_logged": "No code logged"}
COLS = [("view", "Chart", "string"), ("period", "Period", "string"), ("region", "US region", "string"),
        ("device", "Device", "string"), ("segment", "Device and app", "string"), ("phase", "Phase", "string"),
        ("week", "Week of first visit", "string"), ("step", "Step", "string"), ("part", "Shape part", "string"),
        ("method", "First payment method", "string"), ("error", "First payment error", "string"),
        ("order", "Sort order", "integer"), ("vertex", "Shape vertex", "integer"), ("x", "Shape x", "real"),
        ("n", "Shoppers", "real"), ("base", "Shoppers in base", "real")]


def build_rows():
    users = pd.read_csv(ROOT / "outputs/funnel_users.csv")
    users["device"] = users.device.str.capitalize()
    rows = []
    add = lambda view, **kw: rows.append({"view": view, **kw})
    for (period, region, device), g in users.groupby(["period", "region", "device"]):
        key = dict(period=period, region=region, device=device)
        reached = [int(g[f].sum()) for f in FLAGS]
        for i, count in enumerate(reached):
            after = reached[i + 1] if i < 5 else count
            add("steps", **key, order=i + 1, step=STEPS[i], n=after, base=count)
            add("total", **key, order=i + 1, n=reached[5] if i == 0 else 0, base=count if i == 0 else 0)
            if i < 5:
                add("moves", **key, order=i + 1, step=MOVES[i], n=after, base=count)
            # shape: one block for those who keep going, one gold block above and one below for those who leave
            right = i + (1 if i < 5 else .895)
            blocks = [("Keeps going", "keep", i, right, -after / 2, after / 2)]
            if i < 5:
                blocks += [("Leaves", "top", i, i + .895, after / 2, count / 2), ("Leaves", "bottom", i, i + .895, -count / 2, -after / 2)]
            for kind, name, x0, x1, y0, y1 in blocks:
                for v, (x, y) in enumerate([(x0, y0), (x0, y1), (x1, y1), (x1, y0)], 1):
                    add("shape", **key, order=i + 1, step=STEPS[i], part=kind, segment=f"{i + 1} {name}", vertex=v, x=x, n=y)
    for (period, region, week, device), g in users.groupby(["period", "region", "entry_week", "device"]):
        add("weeks", period=period, region=region, device=device, week=pd.Timestamp(week).strftime("%b %-d"),
            phase="Before" if period.startswith("Before") else "New app checkout", order=pd.Timestamp(week).dayofyear, x=pd.Timestamp(week).dayofyear,
            n=int(g.purchased.sum()), base=int(g.started_checkout.sum()))
    paid = users[users.submitted_payment == 1]
    for (period, region, platform, version, method), g in paid.groupby(["period", "region", "platform", "version_group", "first_payment_method"]):
        order, segment = SEGMENTS[platform, version]
        key = dict(period=period, region=region, segment=segment)
        add("pay", **key, order=order, method=METHODS[method], n=int(g.purchased.sum()), base=len(g))
        latest = version.startswith("v6") if period.startswith("After") else True
        if platform == "Android" and method == "wallet" and latest:
            add("wallet", **key, order=order, n=int(g.had_payment_error.sum()), base=len(g))
            for code, count in g.first_error_code.dropna().value_counts().items():
                add("errors", **key, error=ERRORS[code], n=int(count))
    return pd.DataFrame(rows).reindex(columns=[c for c, *_ in COLS])


def write_hyper(path, data):
    kinds = {"string": SqlType.text(), "integer": SqlType.big_int(), "real": SqlType.double()}
    cast = {"string": str, "integer": int, "real": float}
    table = TableDefinition(TableName("Extract", "Extract"), [TableDefinition.Column(c, kinds[t], NULLABLE) for c, _, t in COLS])
    with HyperProcess(Telemetry.DO_NOT_SEND_USAGE_DATA_TO_TABLEAU, parameters={"log_config": ""}) as hyper:
        with Connection(hyper.endpoint, str(path), CreateMode.CREATE_AND_REPLACE) as con:
            con.catalog.create_schema(SchemaName("Extract"))
            con.catalog.create_table(table)
            with Inserter(con, table) as ins:
                ins.add_rows([[None if pd.isna(v) else cast[t](v) for v, (_, _, t) in zip(row, COLS)]
                              for row in data.itertuples(index=False, name=None)])
                ins.execute()


# ====================== fields ======================
def comma(expr):
    """Whole number with thousands separators, independent of the computer's regional settings."""
    return (f"(IF {expr} >= 1000 THEN STR(INT(INT({expr}) / 1000)) + ',' + RIGHT('00' + STR(INT({expr}) % 1000), 3) "
            f"ELSE STR(INT({expr})) END)")


def pct(expr):
    """One-decimal percentage as text, also independent of regional settings."""
    return f"(STR(INT(ROUND(1000 * {expr}) / 10)) + '.' + STR(INT(ROUND(1000 * {expr})) % 10) + '%')"


N, BASE, LEFT = "SUM([n])", "SUM([base])", "(SUM([base]) - SUM([n]))"
DEV = lambda d: f"(SUM(IF [device] = '{d}' THEN [n] END) / SUM(IF [device] = '{d}' THEN [base] END))"
VIEWERS = "SUM({FIXED [period], [region], [device] : SUM(IF [view] = 'steps' AND [order] = 1 THEN [base] END)})"
CALCS = {  # name: (caption, type, formula, table calculation?)
    "rate": ("Rate", "real", f"{N} / {BASE}", False),
    "reached_text": ("Shoppers at step", "string", comma(BASE), False),
    "out_head": ("Left or bought", "string",
                 f"IF MIN([order]) = 6 THEN STR(INT(ROUND(100 * {BASE} / {VIEWERS}))) + ' in 100' ELSE {comma(LEFT)} + ' left' END", False),
    "out_note": ("Share of step", "string",
                 f"IF MIN([order]) = 6 THEN 'shoppers bought' ELSE {pct(LEFT + ' / ' + BASE)} + ' of this step' END", False),
    "rate_text": ("Rate label", "string", pct(f"{N} / {BASE}"), False),
    "mobile_rate": ("Mobile rate", "real", DEV("Mobile"), False),
    "gap": ("Desktop minus mobile", "real", f"{DEV('Desktop')} - {DEV('Mobile')}", False),
    "gap_text": ("Points behind", "string", f"STR(INT(ROUND(1000 * ({DEV('Desktop')} - {DEV('Mobile')})) / 10)) + '.' + "
                 f"STR(ABS(INT(ROUND(1000 * ({DEV('Desktop')} - {DEV('Mobile')})))) % 10)", False),
    "gap_kind": ("Gap", "string", "IF [gap] = WINDOW_MAX([gap]) THEN 'Widest gap' ELSE 'Other gaps' END", True),
    "full": ("All who tried", "real", "MIN(1.0)", False),
    # two versions of one label: white inside a long bar, dark and pushed onto the gold when the bar is too short
    "per100": ("Bought out of 100", "string", f"IF {N} / {BASE} >= 0.25 THEN STR(INT(ROUND(100 * {N} / {BASE}))) ELSE '' END", False),
    "per100_low": ("Bought out of 100 (low)", "string", f"IF {N} / {BASE} < 0.25 THEN '\u2003\u2003' + STR(INT(ROUND(100 * {N} / {BASE}))) ELSE '' END", False),
    "counts": ("Bought of tried", "string", f"{comma(N)} + ' of ' + {comma(BASE)}", False),
    "tried": ("Tried to pay", "string", comma(BASE) + " + ' tried'", False),
    "error_rank": ("Error rank", "string", "IF SUM([n]) = WINDOW_MAX(SUM([n])) THEN 'Top' ELSE 'Other' END", True),
    "error_text": ("Errors label", "string", comma(N), False),
    "error_note": ("Error share", "string",
                   f"IF MIN([order]) = 5 THEN 'New app: ' ELSEIF MAX([order]) = 4 THEN 'Old app: ' ELSE 'Both apps: ' END + {comma(N)} + ' of ' + {comma(BASE)} + ' saw an error'", False),
}
TYPES = {c: t for c, _, t in COLS}
DIMS = {c for c, _, t in COLS if t == "string"} | {"order", "vertex"}


def column_xml(f):
    if f in CALCS:
        caption, dtype, formula, table_calc = CALCS[f]
        role, kind = ("measure", "nominal") if dtype == "string" else ("measure", "quantitative")
        inner = "<table-calc ordering-type='Columns'/>" if table_calc else ""
        return (f"<column caption={quoteattr(caption)} datatype='{dtype}' name='[{f}]' role='{role}' type='{kind}'>"
                f"<calculation class='tableau' formula={quoteattr(formula)}>{inner}</calculation></column>")
    caption = next(cap for c, cap, _ in COLS if c == f)
    role, kind = ("dimension", "ordinal" if TYPES[f] == "integer" else "nominal") if f in DIMS else ("measure", "quantitative")
    return f"<column caption={quoteattr(caption)} datatype='{TYPES[f]}' name='[{f}]' role='{role}' type='{kind}'/>"


def inst(f):
    if f in CALCS:
        kind, code = ("nominal", "nk") if CALCS[f][1] == "string" else ("quantitative", "qk")
        key, deriv = f"[usr:{f}:{code}]", "User"
        inner = "<table-calc ordering-type='Columns'/>" if CALCS[f][3] else ""
    elif f in DIMS:
        kind, code = ("ordinal", "ok") if TYPES[f] == "integer" else ("nominal", "nk")
        key, deriv, inner = f"[none:{f}:{code}]", "None", ""
    elif f == "x":
        kind, key, deriv, inner = "quantitative", f"[avg:{f}:qk]", "Avg", ""
    else:
        kind, key, deriv, inner = "quantitative", f"[sum:{f}:qk]", "Sum", ""
    return key, f"<column-instance column='[{f}]' derivation='{deriv}' name='{key}' pivot='key' type='{kind}'>{inner}</column-instance>"


ref = lambda f: f"[{DS}].{inst(f)[0]}"
uid = lambda s: "{" + str(uuid.uuid5(uuid.NAMESPACE_URL, "checkout-funnel/" + s)).upper() + "}"


# ====================== worksheets ======================
def member(field, value, group=None):
    key = inst(field)[0]
    shared = f" filter-group='{group}'" if group else ""
    if value is None:
        body = f"<groupfilter function='level-members' level='{key}' user:ui-enumeration='all' user:ui-marker='enumerate'/>"
    else:
        body = (f"<groupfilter function='member' level='{key}' member='&quot;{escape(value)}&quot;' user:ui-domain='database' "
                "user:ui-enumeration='inclusive' user:ui-marker='enumerate'/>")
    return f"<filter class='categorical' column='{ref(field)}'{shared}>{body}</filter>"


PERIOD, REGION, DEVICE = ("period", "After release", 2), ("region", None, 3), ("device", None, 4)
fmt = lambda attr, value, **kw: "<format attr='%s'%s value='%s'/>" % (attr, "".join(f" {k.strip('_')}='{v}'" for k, v in kw.items()), value)
rule = lambda element, *formats: f"<style-rule element='{element}'>{''.join(formats)}</style-rule>"


def run(content, size=11, color=INK, bold=False):
    b = " bold='true'" if bold else ""
    return f"<run{b} fontcolor='{color}' fontname='{FONT}' fontsize='{size}'>{escape(content)}</run>"


def field_run(f, **kw):
    return run(f"<{ref(f)}>", **kw)


def pane(mark, enc=(), label=None, color=None, axis=None, size=None, halign=None, valign=None, tooltip=None, pid=None, labels=None):
    e = "".join(f"<{kind} column='{ref(f)}'/>" for kind, f in enc)
    marks = [fmt("mark-labels-show", "true" if label else "false")]
    if label:
        marks.append(fmt("mark-labels-cull", "false"))
    if labels == "last":
        marks += [fmt("mark-labels-mode", "line-ends"), fmt("mark-labels-line-first", "false"), fmt("mark-labels-line-last", "true")]
    if color:
        marks.append(fmt("mark-color", color))
    if size:
        marks.append(fmt("size", size))
    align = [fmt("text-align", halign)] if halign else []
    align += [fmt("vertical-align", valign)] if valign else []
    attrs = (f" id='{pid}'" if pid is not None else "") + (f" {axis[0]}-axis-name='{ref(axis[1])}'" if axis else "")
    tip = f"<customized-tooltip><formatted-text>{tooltip}</formatted-text></customized-tooltip>" if tooltip else ""
    text = f"<customized-label><formatted-text>{label}</formatted-text></customized-label>" if label else ""
    cell = rule("cell", *align) if align else ""
    dl = rule("datalabel", fmt("font-family", FONT), fmt("color-mode", "user"), *align) if label else ""
    return (f"<pane{attrs} selection-relaxation-option='selection-relaxation-allow'><view><breakdown value='auto'/></view><mark class='{mark}'/>"
            f"<encodings>{e}</encodings>{tip}{text}<style>{cell}{dl}{rule('mark', *marks)}</style></pane>")


def axis_range(f, scope, low, high, **kw):
    extra = "".join(f" {k.replace('_', '-')}='{v}'" for k, v in kw.items())
    return (f"<encoding attr='space' class='0' field='{ref(f)}' field-type='quantitative' max='{high}' min='{low}' "
            f"range-type='fixed' scope='{scope}' type='space'{extra}/>")


HIDE_LINES = [rule(e, fmt("line-visibility", "off", scope="rows"), fmt("line-visibility", "off", scope="cols"))
              for e in ("gridline", "zeroline")]
HIDE_LINES += [rule(e, fmt("stroke-size", "0", scope="rows"), fmt("stroke-size", "0", scope="cols"),
                    fmt("line-visibility", "off", scope="rows"), fmt("line-visibility", "off", scope="cols"))
               for e in ("table-div", "header-div")]
HIDE_LINES += [rule(e, fmt("border-width", "0"), fmt("border-style", "none")) for e in ("pane", "header")]
NO_LABELS = rule("worksheet", fmt("display-field-labels", "false", scope="rows"), fmt("display-field-labels", "false", scope="cols"),
                 fmt("font-family", FONT), fmt("color", INK))
NO_BANDS = rule("pane", fmt("band-size", "0", scope="rows"), fmt("band-size", "0", scope="cols"))
hide_axis = lambda f, scope: fmt("display", "false", class_="0", field=ref(f), scope=scope)
hide_header = lambda f: rule("label", fmt("display", "false", field=ref(f)))


def worksheet(name, view, rows, cols, panes, filters=(), extra=(), axis=(), sorts=(), fields=(), keep_lines=False):
    filters = [("view", view, None), *filters]
    used = list(dict.fromkeys([*fields, *[f[0] for f in filters]]))
    needed = list(dict.fromkeys([*used, "view", "period", "region", "device", "order", "n", "base", *(["gap"] if "gap_kind" in used else [])]))
    deps = "".join(column_xml(f) for f in needed) + "".join(inst(f)[1] for f in used)
    slices = "".join(f"<column>{ref(f[0])}</column>" for f in filters)
    order = "".join(f"<computed-sort column='{ref(c)}' direction='{d}' using='{ref(u)}'/>" for c, d, u in sorts)
    lines = "" if keep_lines else "".join(HIDE_LINES)
    style = rule("axis", *axis) if axis else ""
    return f"""<worksheet name={quoteattr(name)}>
<table><view>
<datasources><datasource caption='Checkout funnel' name='{DS}'/></datasources>
<datasource-dependencies datasource='{DS}'>{deps}</datasource-dependencies>
{''.join(member(*f) for f in filters)}{order}<slices>{slices}</slices><aggregation value='true'/></view>
<style>{style}{''.join(extra)}{NO_LABELS}{lines}</style>
<panes>{''.join(panes)}</panes>
<rows>{rows}</rows><cols>{cols}</cols></table>
<simple-id uuid='{uid(name)}'/></worksheet>"""


def tip(*lines):
    out = []
    for i, parts in enumerate(lines):
        out += ([run("\u00c6\n", 10)] if i else []) + parts
    return "".join(out)


WEEK_GRID = [rule("gridline", fmt("line-visibility", "off", scope="cols"), fmt("line-visibility", "on", scope="rows"), fmt("stroke-color", LINE, scope="rows"))]
AXIS_TEXT = [fmt("font-size", "10"), fmt("color", SOFT), fmt("font-family", FONT)]

SHEETS = {
    "Step counts": worksheet("Step counts", "steps", "", ref("order"),
        [pane("Text", [("text", "reached_text")], label=field_run("reached_text", size=20, bold=True), halign="left", valign="center")],
        [PERIOD, REGION, DEVICE], [hide_header("order")], fields=["order", "reached_text"]),
    "Funnel shape": worksheet("Funnel shape", "shape", ref("n"), ref("x"),
        [pane("Polygon", [("color", "part"), ("lod", "segment"), ("path", "vertex"), ("lod", "step")],
              tooltip=tip([field_run("step", size=11, bold=True)], [field_run("part", size=10)]))],
        [PERIOD, REGION, DEVICE], axis=[axis_range("x", "cols", 0, 6), hide_axis("n", "rows"), hide_axis("x", "cols")],
        fields=["n", "x", "part", "segment", "vertex", "step"]),
    "Step losses": worksheet("Step losses", "steps", "", ref("order"),
        [pane("Text", [("text", "out_head"), ("text", "out_note")],
              label=field_run("out_head", size=13, bold=True) + run("\u00c6\n", 10) + field_run("out_note", size=10, color=SOFT), halign="left", valign="top")],
        [PERIOD, REGION, DEVICE], [hide_header("order")], fields=["order", "out_head", "out_note"]),
}
for device in ("Desktop", "Mobile"):
    SHEETS[f"{device} conversion"] = worksheet(f"{device} conversion", "total", "", ref("rate"),
        [pane("Bar", [("text", "rate_text")], label=field_run("rate_text", size=16, bold=True), color=MAIN, size="1.4",
              tooltip=tip([run(f"{device}: ", 11), field_run("counts", size=11, bold=True), run(" bought", 11)]))],
        [PERIOD, REGION, ("device", device, None)], axis=[axis_range("rate", "cols", 0, 0.3), hide_axis("rate", "cols")],
        fields=["rate", "rate_text", "counts"])
SHEETS["Gap by step"] = worksheet("Gap by step", "moves", f"({ref('order')} / {ref('step')})", f"({ref('mobile_rate')} + {ref('rate')})",
    [pane("Automatic", pid=0),
     pane("GanttBar", [("size", "gap"), ("color", "gap_kind")], axis=("x", "mobile_rate"), pid=1, size="0.4",
          tooltip=tip([field_run("step", size=11, bold=True)], [run("Mobile is ", 10), field_run("gap_text", size=10, bold=True), run(" points behind", 10)])),
     pane("Circle", [("color", "device")], axis=("x", "rate"), pid=2, size="1.6",
          tooltip=tip([field_run("step", size=11, bold=True)], [field_run("device", size=10), run(": ", 10), field_run("rate_text", size=10, bold=True)]))],
    [PERIOD, REGION], [hide_header("order"), rule("header", fmt("width", "190", field=ref("step"))),
     rule("label", fmt("font-size", "12", field=ref("step")), fmt("color", INK, field=ref("step")))],
    axis=[axis_range("mobile_rate", "cols", 0.15, 1),
          axis_range("rate", "cols", 0.15, 1, fold="true", synchronized="true"), hide_axis("mobile_rate", "cols"), hide_axis("rate", "cols")],
    fields=["order", "step", "mobile_rate", "rate", "gap", "gap_kind", "device", "gap_text", "rate_text"])
SHEETS["Points behind"] = worksheet("Points behind", "moves", ref("order"), "",
    [pane("Text", [("text", "gap_text")], label=field_run("gap_text", size=17, bold=True), halign="right", valign="center")],
    [PERIOD, REGION], [hide_header("order"), NO_BANDS], fields=["order", "gap_text"])
SHEETS["Weekly completion"] = worksheet("Weekly completion", "weeks", ref("rate"), f"({ref('phase')} / {ref('week')})",
    [pane("Line", [("color", "device"), ("text", "rate_text")], label=field_run("rate_text", size=11, bold=True), labels="last",
          tooltip=tip([run("Week of ", 10), field_run("week", size=10)], [field_run("device", size=11), run(": ", 11), field_run("rate_text", size=11, bold=True)]))],
    [REGION], WEEK_GRID + [rule("label", fmt("text-format", "p0%", field=ref("rate")), fmt("font-size", "9", field=ref("week")), fmt("color", SOFT, field=ref("week")), fmt("font-size", "11", field=ref("phase")))],
    axis=[axis_range("rate", "rows", 0.4, 1), *AXIS_TEXT, fmt("title", "", class_="0", field=ref("rate"), scope="rows")],
    sorts=[("week", "ASC", "x")], fields=["rate", "phase", "week", "device", "rate_text", "x"], keep_lines=True)
PAY_TIP = tip([field_run("segment", size=11, bold=True)], [field_run("method", size=10), run(": ", 10), field_run("counts", size=10, bold=True), run(" bought", 10)])
SHEETS["Payment success"] = worksheet("Payment success", "pay", f"({ref('order')} / {ref('segment')})",
    f"({ref('method')} * ({ref('full')} + {ref('rate')}))",
    [pane("Automatic", pid=0),
     pane("Bar", [("text", "tried"), ("tooltip", "counts")], label=field_run("tried", size=9, color=SOFT), color=GOLD, axis=("x", "full"), pid=1, size="1.1", tooltip=PAY_TIP),
     pane("Bar", [("text", "per100"), ("text", "per100_low")],
         label=field_run("per100", size=12, color="#ffffff", bold=True) + field_run("per100_low", size=12, bold=True), color=MAIN, axis=("x", "rate"), pid=2, size="1.1", halign="left", tooltip=PAY_TIP)],
    [PERIOD, REGION], [hide_header("order"), rule("header", fmt("width", "165", field=ref("segment")), fmt("height", "34", field=ref("method"))),
     rule("label", fmt("font-size", "11", field=ref("segment")), fmt("font-size", "11", field=ref("method")))],
    axis=[axis_range("full", "cols", 0, 1.95), axis_range("rate", "cols", 0, 1.95, fold="true", synchronized="true"), hide_axis("full", "cols"), hide_axis("rate", "cols")],
    fields=["order", "segment", "method", "full", "rate", "counts", "tried", "per100", "per100_low"])
SHEETS["Wallet errors"] = worksheet("Wallet errors", "errors", ref("error"), ref("n"),
    [pane("Bar", [("color", "error_rank"), ("text", "error_text")], label=field_run("error_text", size=13, bold=True), size="1.1")],
    [PERIOD, REGION], [rule("header", fmt("width", "165", field=ref("error"))), rule("label", fmt("font-size", "11", field=ref("error")))],
    axis=[hide_axis("n", "cols")], sorts=[("error", "DESC", "n")], fields=["error", "n", "error_rank", "error_text"])
SHEETS["Wallet error share"] = worksheet("Wallet error share", "wallet", "", "",
    [pane("Text", [("text", "error_note")], label=field_run("error_note", size=11, color=SOFT), halign="left", valign="center")],
    [PERIOD, REGION], fields=["error_note"])

# ====================== dashboards (1300 x 760, floating objects) ======================
W, H = 1300, 760
PAGES = [("Journey", "Where do shoppers leave?", "Most leave while browsing. Once checkout starts, payment loses the most."),
         ("Mobile gap", "Why does mobile sell less?", "Payment is where mobile falls furthest behind desktop."),
         ("Payment", "What breaks at payment?", "Digital wallet on the new Android app. A strong lead, not proof of cause.")]


class Page:
    def __init__(self, index):
        self.index, self.zones, self.sheets, self.next = index, [], [], 2

    def zone(self, x, y, w, h, attrs="", inner="", bg=None, border=None):
        px = lambda v, total: round(v * 100000 / total)
        style = [fmt("border-color", border or "#000000"), fmt("border-style", "solid" if border else "none"),
                 fmt("border-width", "3" if border else "0"), fmt("margin", "0"), fmt("padding", "0")]
        if bg:
            style.append(fmt("background-color", bg))
        self.zones.append(f"<zone h='{px(h, H)}' id='{self.next}' {attrs} w='{px(w, W)}' x='{px(x, W)}' y='{px(y, H)}'>{inner}"
                          f"<zone-style>{''.join(style)}</zone-style></zone>")
        self.next += 1

    def text(self, x, y, w, h, *runs, bg=None):
        self.boxes = getattr(self, "boxes", []) + [(w, h, runs)]
        self.zone(x, y, w, h, "type-v2='text'", f"<formatted-text>{''.join(runs)}</formatted-text>", bg)

    def block(self, x, y, w, h, color):
        self.zone(x, y, w, h, "type-v2='empty'", bg=color)

    def icon(self, name, x, y, s=26):
        self.zone(x, y, s, s, f"is-centered='1' is-scaled='1' param='Image/{name}.png' type-v2='bitmap'")

    def sheet(self, name, x, y, w, h):
        self.sheets.append(name)
        self.zone(x, y, w, h, f"name={quoteattr(name)} show-title='false'")

    def dropdown(self, field, sheet, x, y, w):
        self.zone(x, y, w, 60, f"mode='dropdown' name={quoteattr(sheet)} param='{ref(field)}' type-v2='filter'")

    def button(self, target, x, w, active):
        color, back = (MAIN, "#ffffff") if active else ("#ffffff", MAIN)
        self.zone(x, 0, w, 58, "type-v2='dashboard-object'",
                  f"<button action='tabdoc:goto-sheet window-id=&quot;{uid('window ' + target)}&quot;' button-type='text'><button-visual-state>"
                  f"<caption>{target}</caption><button-caption-font-style fontcolor='{color}' fontname='{FONT}' fontsize='12' bold='true'/>"
                  f"{fmt('background-color', back)}</button-visual-state></button>", bg=back)

    def key(self, x, y, items):
        for color, label, width in items:
            self.block(x, y + 5, 13, 13, color)
            self.text(x + 16, y - 2, width, 28, run(label, 10, SOFT))
            x += width + 18

    def frame(self, filters):
        name, question, answer = PAGES[self.index]
        self.block(0, 0, W, 58, MAIN)
        self.icon("bag", 36, 16)
        self.text(70, 14, 300, 32, run("Marlowe Vale Beauty", 14, "#ffffff", True))
        for i, (target, *_) in enumerate(PAGES):
            self.button(target, 832 + i * 146, 144, i == self.index)
        self.text(32, 68, 690, 52, run(question, 22, INK, True))
        self.text(32, 118, 836, 30, run(answer, 12, SOFT))
        x = W - 36
        for field, sheet, w in reversed(filters):
            x -= w
            self.dropdown(field, sheet, x, 72, w)
            x -= 12
        self.text(32, 726, 1240, 26, run("Fictional company, synthetic data. After release: Sep 28 to Oct 25, 2026. Before release: Aug 31 to Sep 27. "
                                         "Headlines: all regions, after release.", 9, SOFT))

    def xml(self):
        name = PAGES[self.index][0]
        fields = ["period", "region", "device"]
        deps = "".join(column_xml(f) for f in fields) + "".join(inst(f)[1] for f in fields)
        root = "<zone h='100000' id='1' type-v2='layout-basic' w='100000' x='0' y='0'><zone-style>" + fmt("background-color", "#ffffff") + "</zone-style></zone>"
        return f"""<dashboard name='{name}'><style>{rule('table', fmt('background-color', '#ffffff'))}</style>
<size maxheight='{H}' maxwidth='{W}' minheight='{H}' minwidth='{W}' sizing-mode='fixed'/>
<datasources><datasource caption='Checkout funnel' name='{DS}'/></datasources>
<datasource-dependencies datasource='{DS}'>{deps}</datasource-dependencies>
<zones>{root}{''.join(self.zones)}</zones><simple-id uuid='{uid('dashboard ' + name)}'/></dashboard>"""


def build_pages():
    one, two, three = Page(0), Page(1), Page(2)
    one.frame([("device", "Funnel shape", 120), ("period", "Funnel shape", 150), ("region", "Funnel shape", 120)])
    one.key(36, 154, [(MAIN, "Keeps going", 124), (GOLD, "Leaves", 80)])
    for i, (name, icon) in enumerate(zip(STEPS, ["view", "cart", "checkout", "shipping", "payment", "bought"])):
        one.icon(icon, 36 + 208 * i, 190)
        one.text(66 + 208 * i, 188, 150, 30, run(name, 13, INK, True))
    one.sheet("Step counts", 36, 218, 1248, 44)
    one.sheet("Funnel shape", 36, 264, 1248, 324)
    one.sheet("Step losses", 36, 594, 1248, 52)
    one.block(36, 656, 1228, 1, LINE)
    for x, name, icon in ((36, "Desktop", "desktop"), (668, "Mobile", "mobile")):
        one.icon(icon, x, 678, 28)
        one.text(x + 36, 674, 112, 36, run(name, 13, INK, True))
        one.sheet(f"{name} conversion", x + 150, 670, 440, 44)

    two.frame([("period", "Gap by step", 150), ("region", "Gap by step", 120)])
    two.text(32, 160, 340, 34, run("Who keeps going", 13, INK, True))
    two.key(300, 166, [(INK, "Desktop", 82), (MAIN, "Mobile", 68), (GOLD, "Widest", 68)])
    two.text(650, 166, 130, 28, run("Points behind", 10, SOFT))
    two.sheet("Gap by step", 32, 206, 610, 500)
    two.sheet("Points behind", 642, 206, 80, 500)
    two.text(800, 160, 460, 34, run("Checkouts that end in a purchase", 13, INK, True))
    two.sheet("Weekly completion", 796, 206, 468, 500)

    three.frame([("period", "Payment success", 150), ("region", "Payment success", 120)])
    three.text(32, 160, 340, 34, run("Out of 100 who tried to pay", 13, INK, True))
    three.key(378, 166, [(MAIN, "Bought", 72), (GOLD, "Did not buy", 106)])
    three.sheet("Payment success", 32, 206, 760, 500)
    three.text(846, 160, 430, 34, run("What stopped Android wallets?", 13, INK, True))
    three.sheet("Wallet error share", 846, 194, 418, 32)
    three.sheet("Wallet errors", 846, 240, 418, 310)
    three.block(850, 590, 414, 96, PANEL)
    three.icon("phone", 870, 622, 32)
    three.text(916, 606, 340, 66, run("Check first: digital wallet", 13, INK, True), run("\u00c6\n", 13), run("on the new Android app", 13, INK, True))
    return [one, two, three]


def windows(pages):
    cards = ("<cards><edge name='left'><strip size='160'><card type='pages'/><card type='filters'/><card type='marks'/></strip></edge>"
             "<edge name='top'><strip size='2147483647'><card type='columns'/></strip><strip size='2147483647'><card type='rows'/></strip>"
             "<strip size='31'><card type='title'/></strip></edge></cards>")
    out = ""
    for i, page in enumerate(pages):
        name = PAGES[i][0]
        views = "".join(f"<viewpoint name={quoteattr(s)}><zoom type='entire-view'/></viewpoint>" for s in page.sheets)
        top = " maximized='true'" if i == 0 else ""
        out += f"<window class='dashboard'{top} name='{name}'><viewpoints>{views}</viewpoints><active id='-1'/><simple-id uuid='{uid('window ' + name)}'/></window>"
    out += "".join(f"<window class='worksheet' hidden='true' name={quoteattr(n)}>{cards}<simple-id uuid='{uid('window ' + n)}'/></window>" for n in SHEETS)
    return f"<windows source-height='30'>{out}</windows>"


def palette(field, mapping):
    maps = "".join(f"<map to='{c}'><bucket>&quot;{v}&quot;</bucket></map>" for v, c in mapping.items())
    return f"<encoding attr='color' field='{inst(field)[0]}' type='palette'>{maps}</encoding>"


def workbook():
    kinds = {"string": ("129", "Count"), "integer": ("20", "Sum"), "real": ("5", "Sum")}
    metadata = "".join(
        f"<metadata-record class='column'><remote-name>{c}</remote-name><remote-type>{kinds[t][0]}</remote-type><local-name>[{c}]</local-name>"
        f"<parent-name>[Extract]</parent-name><remote-alias>{c}</remote-alias><ordinal>{i}</ordinal><local-type>{t}</local-type>"
        f"<aggregation>{kinds[t][1]}</aggregation><contains-null>true</contains-null></metadata-record>" for i, (c, _, t) in enumerate(COLS))
    colors = (palette("part", {"Keeps going": MAIN, "Leaves": GOLD}) + palette("device", {"Desktop": INK, "Mobile": MAIN})
              + palette("gap_kind", {"Widest gap": GOLD, "Other gaps": MUTED}) + palette("error_rank", {"Top": GOLD, "Other": MUTED}))
    pages = build_pages()
    colored = "".join(inst(f)[1] for f in ("part", "device", "gap_kind", "error_rank"))
    return f"""<?xml version='1.0' encoding='utf-8' ?>
<workbook locale='en_US' original-version='18.1' source-build='2024.1.0 (20241.24.0312.1557)' source-platform='win' version='18.1' xmlns:user='http://www.tableausoftware.com/xml/user'>
<document-format-change-manifest>{''.join(f'<{f} />' for f in FEATURES)}</document-format-change-manifest>
<preferences><preference name='ui.encoding.shelf.height' value='24'/><preference name='ui.shelf.height' value='26'/></preferences>
<datasources><datasource caption='Checkout funnel' inline='true' name='{DS}' version='18.1'>
<connection class='federated'><named-connections><named-connection caption='{NAME}' name='hyper.checkoutfunnel'>
<connection authentication='auth-none' author-locale='en_US' class='hyper' dbname='Data/{NAME}.hyper' default-settings='yes' schema='Extract' sslmode='' tablename='Extract' username='tableau_internal_user'/>
</named-connection></named-connections>
<relation connection='hyper.checkoutfunnel' name='Extract' table='[Extract].[Extract]' type='table'/>
<metadata-records>{metadata}</metadata-records></connection>
<aliases enabled='yes'/>
{''.join(column_xml(c) for c, *_ in COLS)}{''.join(column_xml(c) for c in CALCS)}{colored}
<layout dim-ordering='alphabetic' dim-percentage='0.5' measure-ordering='alphabetic' measure-percentage='0.4' show-structure='true'/>
<style><style-rule element='mark'>{colors}</style-rule></style>
</datasource></datasources>
<worksheets>{''.join(SHEETS.values())}</worksheets>
<dashboards>{''.join(p.xml() for p in pages)}</dashboards>
{windows(pages)}
</workbook>
"""


if __name__ == "__main__":
    data = build_rows()
    out = ROOT / "tableau" / f"{NAME}.twbx"
    with tempfile.TemporaryDirectory() as tmp:
        hyper = Path(tmp) / f"{NAME}.hyper"
        write_hyper(hyper, data)
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr(f"{NAME}.twb", workbook())
            z.write(hyper, f"Data/{NAME}.hyper")
            for icon in sorted((ROOT / "tableau/icons").glob("*.png")):
                z.write(icon, f"Image/{icon.name}")
    print(f"{out.relative_to(ROOT)} written, {len(data):,} rows")
