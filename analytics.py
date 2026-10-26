"""
Price History Analytics and Fake Discount Detection for Fiyat Alarm Botu v2.
Analyzes rolling historical price medians to distinguish genuine deals
from artificial price spikes and deceptive retailer discount tactics.
Provides ultra-compact, high-velocity badges for instant Telegram comprehension.
"""

from datetime import datetime
import statistics
from typing import Any, Dict, List, Optional

try:
    from .database import Database
except (ImportError, ValueError):
    try:
        from database import Database
    except (ImportError, ValueError):
        from fiyat_alarm_botu.database import Database

TR_MONTHS = {
    1: "Oca", 2: "Şub", 3: "Mar", 4: "Nis", 5: "May", 6: "Haz",
    7: "Tem", 8: "Ağu", 9: "Eyl", 10: "Eki", 11: "Kas", 12: "Ara"
}


def parse_dt(date_val: Any) -> Optional[datetime]:
    """Safely converts an ISO or SQLite string timestamp to a datetime object."""
    if not date_val:
        return None
    if isinstance(date_val, datetime):
        return date_val
    if isinstance(date_val, str):
        try:
            clean_str = date_val.replace("Z", "").split(".")[0]
            if "T" in clean_str:
                return datetime.strptime(clean_str, "%Y-%m-%dT%H:%M:%S")
            return datetime.strptime(clean_str, "%Y-%m-%d %H:%M:%S")
        except Exception:
            try:
                return datetime.fromisoformat(date_val)
            except Exception:
                return None
    return None


def format_tr_date(date_val: Any) -> str:
    """Formats a datetime/string timestamp into clean Turkish day-month format ('11 Eki')."""
    dt = parse_dt(date_val)
    if not dt:
        return ""
    m_name = TR_MONTHS.get(dt.month, "")
    return f"{dt.day} {m_name}".strip()


def format_price_tr(price: Optional[float]) -> str:
    """Formats numeric price into standard Turkish representation with dot thousands separator."""
    if price is None:
        return "0 TL"
    try:
        val = float(price)
    except (ValueError, TypeError):
        return "0 TL"
    if round(val, 2).is_integer():
        int_val = int(round(val))
        return f"{int_val:,}".replace(",", ".") + " TL"
    else:
        return f"{val:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".") + " TL"


def analyze_discount(
    db: Database,
    product_id: int,
    new_price: float,
    claimed_old_price: float,
) -> Dict[str, Any]:
    """
    Evaluates whether a reported price decrease represents a genuine discount
    or an artificial price hike disguised as a promotional campaign.
    Also produces an ultra-compact single-line badge for instant Telegram comprehension.
    """
    history = db.get_product_history(product_id)
    valid_history = [
        h for h in history if h.get("price") and float(h["price"]) > 0
    ]

    recorded_prices: List[float] = [float(h["price"]) for h in valid_history]

    if not recorded_prices:
        recorded_prices = [claimed_old_price, new_price]

    median_price = float(statistics.median(recorded_prices))
    min_recorded = min(recorded_prices)
    max_recorded = max(recorded_prices)
    all_time_lowest = min(min_recorded, new_price)

    # Check for artificial spike / fake discount:
    # 1. Claimed old price was inflated > 10% above regular median
    # 2. New price is still greater than or equal to the regular median
    is_fake = False
    verdict = ""
    real_discount_pct = 0.0

    if claimed_old_price > (median_price * 1.10) and new_price >= median_price:
        is_fake = True
        diff = new_price - median_price
        diff_str = f"+{diff:,.2f} TL" if diff > 0 else "0 TL"
        verdict = (
            f"⚠️ <b>ŞÜPHELİ / SUNİ İNDİRİM:</b> Mağaza liste fiyatını suni olarak şişirmiş! "
            f"İndirimli denen fiyat ({new_price:,.2f} TL), normal piyasa medyanına ({median_price:,.2f} TL) göre {diff_str} seviyesinde."
        )
    elif new_price < median_price:
        is_fake = False
        real_saving = median_price - new_price
        real_discount_pct = (real_saving / median_price * 100.0) if median_price > 0 else 0.0
        verdict = (
            f"✅ <b>GERÇEK FIRSAT:</b> Ürün normal medyan fiyatından ({median_price:,.2f} TL) "
            f"%{real_discount_pct:.1f} daha ucuza düştü!"
        )
    else:
        is_fake = False
        real_discount_pct = 0.0
        verdict = "⚖️ <b>NORMAL FİYAT:</b> Fiyat geçmiş medyan piyasa seviyesinde."

    # -------------------------------------------------------------
    # Compact Single-Line Badge Generation (Option 1)
    # -------------------------------------------------------------
    now = datetime.now()
    compact_badge = ""

    # Find the historical entry with the lowest price
    min_entry = min(valid_history, key=lambda h: float(h["price"])) if valid_history else None
    lowest_date_str = format_tr_date(min_entry.get("recorded_at")) if min_entry else ""

    if is_fake:
        diff = new_price - median_price
        if diff > 0.01:
            status_text = f"Normalden pahalı (+{format_price_tr(diff)})"
        else:
            status_text = "Normal medyan fiyatta"

        if min_recorded < median_price and lowest_date_str:
            compact_badge = (
                f"⚠️ <b>SAHTE İNDİRİM:</b> {status_text} | "
                f"Gerçek dip: {format_price_tr(min_recorded)} ({lowest_date_str})"
            )
        else:
            compact_badge = (
                f"⚠️ <b>SAHTE İNDİRİM:</b> {status_text} | "
                f"Piyasa medyanı: {format_price_tr(median_price)}"
            )
    else:
        # Genuine deal: determine if All-Time Low, Window Low, or Returning Low
        if new_price < (min_recorded - 0.01):
            compact_badge = "🏆 <b>REKOR DİP:</b> Tüm zamanların en ucuzu!"
        elif new_price <= (min_recorded + 0.01):
            min_dt = parse_dt(min_entry.get("recorded_at")) if min_entry else None
            days_ago = (now - min_dt).days if min_dt else 0
            if days_ago >= 1 and lowest_date_str:
                compact_badge = f"🏆 <b>REKOR DİP:</b> En son {days_ago} gün önce ({lowest_date_str}) bu fiyattaydı!"
            else:
                compact_badge = "🏆 <b>REKOR DİP:</b> Tüm zamanların en ucuzu!"
        else:
            # new_price > min_recorded: check when was the last time price <= new_price
            lower_entries = [
                h for h in valid_history
                if float(h["price"]) <= new_price and parse_dt(h.get("recorded_at"))
            ]
            if lower_entries:
                most_recent_lower = max(
                    lower_entries, key=lambda h: parse_dt(h.get("recorded_at"))
                )
                dt_lower = parse_dt(most_recent_lower.get("recorded_at"))
                days_ago = max(1, (now - dt_lower).days) if dt_lower else 0
                date_str = format_tr_date(dt_lower)
                if days_ago >= 7 and date_str:
                    compact_badge = f"🏆 <b>REKOR DİP:</b> Son {days_ago} günün en ucuzu! (Önceki dip: {date_str})"
                elif date_str:
                    compact_badge = f"💎 <b>DİP FİYAT:</b> En son {days_ago} gün önce ({date_str}) bu fiyattaydı"
                else:
                    compact_badge = f"💎 <b>DİP FİYAT:</b> Normal medyanın %{real_discount_pct:.1f} altında"
            else:
                # Never saw a price this low in historical tracking window
                first_dt = min(
                    (parse_dt(h.get("recorded_at")) for h in valid_history if parse_dt(h.get("recorded_at"))),
                    default=None
                )
                days_tracked = (now - first_dt).days if first_dt else 0
                if days_tracked >= 7:
                    compact_badge = f"🏆 <b>REKOR DİP:</b> Son {days_tracked} günün en ucuzu!"
                else:
                    compact_badge = "🏆 <b>REKOR DİP:</b> Tüm zamanların en ucuzu!"

    return {
        "product_id": product_id,
        "new_price": new_price,
        "claimed_old_price": claimed_old_price,
        "median_price": median_price,
        "all_time_lowest": all_time_lowest,
        "max_recorded": max_recorded,
        "is_fake": is_fake,
        "real_discount_pct": real_discount_pct,
        "verdict": verdict,
        "compact_badge": compact_badge,
        "history_count": len(recorded_prices),
    }
