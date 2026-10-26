"""
Visual Price History Chart Generator for Fiyat Alarm Botu v2.
Renders sleek, dark-themed price trend charts using Matplotlib (Agg backend)
and returns PNG binary bytes optimized for direct Telegram photo dispatch.
"""

from datetime import datetime
import io
import threading
from typing import Any, Dict, List
import matplotlib
matplotlib.use("Agg")
import matplotlib.dates as mdates
import matplotlib.pyplot as plt
import matplotlib.ticker as ticker

_chart_lock = threading.Lock()


def format_lira(val: float, pos: Any = None) -> str:
    """Formats numeric axis value into Turkish Lira string (e.g. 58.000 TL)."""
    return f"{int(round(val)):,} TL".replace(",", ".")


def generate_price_chart(
    product: Dict[str, Any],
    history: List[Dict[str, Any]]
) -> bytes:
    """
    Renders a high-resolution dark-themed price history graph.
    Highlights current price, all-time record low, and historical trend.
    Returns raw PNG image bytes.
    """
    # Extract timestamps and prices
    dates: List[datetime] = []
    prices: List[float] = []

    for entry in history:
        raw_date = entry.get("recorded_at") or entry.get("first_seen_at")
        price = float(entry.get("price") or entry.get("current_price") or 0.0)
        if price <= 0:
            continue

        if isinstance(raw_date, datetime):
            dt = raw_date
        elif isinstance(raw_date, str):
            try:
                # Handle ISO 8601 or standard SQLite format
                clean_date = raw_date.replace("T", " ").split(".")[0]
                dt = datetime.strptime(clean_date, "%Y-%m-%d %H:%M:%S")
            except Exception:
                dt = datetime.now()
        else:
            dt = datetime.now()

        dates.append(dt)
        prices.append(price)

    # If only 1 data point or empty, duplicate point slightly offset in time for a visible line
    if len(dates) == 1:
        dates.insert(0, datetime.fromtimestamp(dates[0].timestamp() - 3600 * 24))
        prices.insert(0, prices[0])
    elif not dates:
        dates = [datetime.now()]
        prices = [float(product.get("current_price") or 0.0)]
        dates.insert(0, datetime.fromtimestamp(dates[0].timestamp() - 3600 * 24))
        prices.insert(0, prices[0])

    with _chart_lock:
        # Plot styling
        plt.style.use("dark_background")
        fig, ax = plt.subplots(figsize=(10, 5), dpi=140, facecolor="#0e1621")
        ax.set_facecolor("#17212b")
    
        # Plot price trajectory
        ax.plot(
            dates,
            prices,
            color="#38bdf8",
            linewidth=2.4,
            marker="o",
            markersize=6,
            markerfacecolor="#38bdf8",
            markeredgecolor="#ffffff",
            markeredgewidth=1.2,
            label="Fiyat",
            zorder=3,
        )
    
        # Shaded gradient fill beneath price curve
        ax.fill_between(
            dates,
            prices,
            min(prices) * 0.95,
            color="#38bdf8",
            alpha=0.12,
            zorder=2,
        )
    
        # Lowest price milestone line
        lowest = min(prices)
        ax.axhline(
            y=lowest,
            color="#22c55e",
            linestyle="--",
            linewidth=1.5,
            alpha=0.85,
            label=f"Dip Fiyat: {format_lira(lowest)}",
            zorder=2,
        )
    
        # Latest price annotation
        latest_price = prices[-1]
        latest_date = dates[-1]
        ax.scatter(
            [latest_date],
            [latest_price],
            color="#eab308",
            s=80,
            zorder=4,
        )
        ax.annotate(
            f" Güncel: {format_lira(latest_price)}",
            (latest_date, latest_price),
            textcoords="offset points",
            xytext=(-20, 12),
            ha="right",
            fontsize=9,
            fontweight="bold",
            color="#fef08a",
            bbox=dict(boxstyle="round,pad=0.3", fc="#1e293b", ec="#eab308", lw=1),
        )
    
        # Formatting axes and labels
        store_name = product.get("store") or "Fiyat Alarm Botu"
        title_text = product.get("title") or "Ürün Fiyat Geçmişi"
        if len(title_text) > 48:
            title_text = title_text[:45] + "..."
    
        ax.set_title(
            f"[{store_name}] {title_text}",
            fontsize=12,
            fontweight="bold",
            color="#f8fafc",
            pad=15,
        )
    
        ax.yaxis.set_major_formatter(ticker.FuncFormatter(format_lira))
        ax.xaxis.set_major_formatter(mdates.DateFormatter("%d.%m"))
        fig.autofmt_xdate(rotation=0, ha="center")
    
        # Grid styling
        ax.grid(True, linestyle=":", alpha=0.25, color="#64748b", zorder=1)
        for spine in ax.spines.values():
            spine.set_color("#334155")
            spine.set_linewidth(1.0)
    
        ax.tick_params(colors="#94a3b8", labelsize=9)
        ax.legend(
            loc="upper left",
            frameon=True,
            facecolor="#1e293b",
            edgecolor="#334155",
            fontsize=9,
            labelcolor="#cbd5e1",
        )
    
        plt.tight_layout()
    
        buf = io.BytesIO()
        fig.savefig(buf, format="png", bbox_inches="tight", facecolor=fig.get_facecolor())
        plt.close(fig)
    
        return buf.getvalue()
