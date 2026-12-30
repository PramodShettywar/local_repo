"""Render a chart spec to PNG for PDF reports."""
import io

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.colors import LinearSegmentedColormap
from matplotlib.ticker import FuncFormatter

SERIES = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647"]
INK, SOFT, GRID, AXIS, MUTED = "#191919", "#666666", "#e7e7e7", "#c2c2c2", "#9aa5b1"
BLUES = LinearSegmentedColormap.from_list("blues", ["#cce3fd", "#84b9f3", "#338ced", "#1b64be", "#0e3d7e"])
DIVERGE = LinearSegmentedColormap.from_list("div", ["#ec4647", "#efefef", "#257de0"])


def compact(v: float, unit: str = "") -> str:
    a = abs(v)
    b = f"{a / 1e9:g}B" if a >= 1e9 else f"{a / 1e6:.3g}M" if a >= 1e6 else f"{a / 1e3:.3g}K" if a >= 1e4 else f"{a:,.6g}"
    return ("-" if v < 0 else "") + ("$" if unit == "USD" else "") + b + ("%" if unit == "%" else "")


def render_png(spec: dict, width=7.0, height=3.4) -> bytes:
    kind, data, x, y, ser = spec["type"], spec["data"], spec["x"], spec["y"], spec["series"]
    plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 8, "text.color": INK, "axes.labelcolor": SOFT, "xtick.color": SOFT, "ytick.color": SOFT})
    if spec.get("horizontal"):
        height = max(2.4, .27 * len(data) * (1 if len(ser) == 1 else 1.5) + 1.1)
    fig, ax = plt.subplots(figsize=(width, min(height, 7.5)), dpi=170)
    for s in ("top", "right", "left"):
        ax.spines[s].set_visible(False)
    ax.spines["bottom"].set_color(AXIS)
    ax.tick_params(length=0)
    ax.set_axisbelow(True)
    lab = [str(r[x["key"]]) for r in data] if kind != "heatmap" else []
    pre = len(ser) == 2 and ser[0]["key"].startswith("previous_")
    col = [MUTED, SERIES[0]] if pre else SERIES
    fy = FuncFormatter(lambda v, _: compact(v, y.get("unit", "")))
    if kind == "line":
        for i, s in enumerate(ser):
            v = [r.get(s["key"]) for r in data]
            ax.plot(lab, [float("nan") if q is None else q for q in v], color=col[i], lw=2, label=s["label"], marker="o" if len(data) <= 12 else None, ms=4, mec="white", mew=.8)
        ax.yaxis.set_major_formatter(fy)
        ax.grid(axis="y", color=GRID, lw=.8)
        ax.xaxis.set_major_locator(plt.MaxNLocator(12, integer=True))
        ax.margins(y=.15)
    elif kind == "bar":
        w = .62 / len(ser)
        for i, s in enumerate(ser):
            pos = [j + (i - (len(ser) - 1) / 2) * w for j in range(len(data))]
            v = [r.get(s["key"]) or 0 for r in data]
            (ax.barh if spec.get("horizontal") else ax.bar)(pos, v, w * .94, color=col[i], label=s["label"])
            if len(ser) == 1 and len(data) <= 12:
                bars = ax.containers[-1]
                ax.bar_label(bars, labels=[compact(q, y.get("unit", "")) for q in v], padding=3, color=INK, fontsize=7)
                ax.margins(**{"x" if spec.get("horizontal") else "y": .12})
        if spec.get("horizontal"):
            ax.set_yticks(range(len(data)), lab)
            ax.invert_yaxis()
            ax.xaxis.set_major_formatter(fy)
            ax.grid(axis="x", color=GRID, lw=.8)
            ax.axvline(0, color=AXIS, lw=1)
        else:
            ax.set_xticks(range(len(data)), lab, rotation=30 if len(data) > 7 else 0, ha="right" if len(data) > 7 else "center")
            ax.yaxis.set_major_formatter(fy)
            ax.grid(axis="y", color=GRID, lw=.8)
    elif kind == "histogram":
        w = spec["bin_width"]
        ax.bar([r[x["key"]] for r in data], [r[ser[0]["key"]] for r in data], w * .94, align="edge", color=SERIES[0])
        ax.xaxis.set_major_formatter(FuncFormatter(lambda v, _: compact(v, x.get("unit", ""))))
        ax.grid(axis="y", color=GRID, lw=.8)
    elif kind == "scatter":
        ax.scatter([r[x["key"]] for r in data], [r[ser[0]["key"]] for r in data], s=26, color=SERIES[0], alpha=.75, edgecolor="white", lw=.6)
        ax.xaxis.set_major_formatter(FuncFormatter(lambda v, _: compact(v, x.get("unit", ""))))
        ax.yaxis.set_major_formatter(fy)
        ax.grid(color=GRID, lw=.8)
    elif kind == "pie":
        v = [r[ser[0]["key"]] or 0 for r in data]
        tot = sum(v) or 1
        ax.pie(v, colors=SERIES, startangle=90, counterclock=False, wedgeprops=dict(edgecolor="white", linewidth=1.5))
        ax.legend([f"{a}  {q / tot:.0%}" for a, q in zip(lab, v)], loc="center left", bbox_to_anchor=(1, .5), frameon=False)
    elif kind == "heatmap":
        xs, ys = list(dict.fromkeys(str(r[x["key"]]) for r in data)), list(dict.fromkeys(str(r[y["key"]]) for r in data))
        k = ser[0]["key"]
        cell = {(str(r[x["key"]]), str(r[y["key"]])): r[k] for r in data}
        grid = [[float("nan") if cell.get((a, b)) is None else cell[a, b] for a in xs] for b in ys]
        div = spec.get("diverging")
        im = ax.imshow(grid, cmap=DIVERGE if div else BLUES, aspect="auto", **({"vmin": -1, "vmax": 1} if div else {}))
        ax.set_xticks(range(len(xs)), xs, rotation=30, ha="right")
        ax.set_yticks(range(len(ys)), ys)
        cb = fig.colorbar(im, ax=ax, format=FuncFormatter(lambda v, _: compact(v, spec.get("value_unit", ""))))
        cb.set_label(ser[0]["label"])
        cb.outline.set_visible(False)
    if kind != "pie":
        a, b = (y["label"], x["label"]) if spec.get("horizontal") else (x["label"], y["label"])
        ax.set_xlabel(a)
        ax.set_ylabel(b)
        if len(ser) > 1:
            ax.legend(frameon=False, loc="lower left", bbox_to_anchor=(0, 1), ncols=min(len(ser), 4))
    buf = io.BytesIO()
    fig.savefig(buf, format="png", bbox_inches="tight", facecolor="white")
    plt.close(fig)
    return buf.getvalue()
