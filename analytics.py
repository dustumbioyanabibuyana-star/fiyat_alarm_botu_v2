"""
Price History Analytics and Fake Discount Detection for Fiyat Alarm Botu v2.
Analyzes rolling historical price medians to distinguish genuine deals
from artificial price spikes and deceptive retailer discount tactics.
"""

import statistics
from typing import Any, Dict, List, Optional
from database import Database


def analyze_discount(
    db: Database,
    product_id: int,
    new_price: float,
    claimed_old_price: float,
) -> Dict[str, Any]:
    """
    Evaluates whether a reported price decrease represents a genuine discount
    or an artificial price hike disguised as a promotional campaign.

    Criteria:
    - Calculates the median and lowest price from history.
    - If the claimed old price was an artificial spike (> 10% above median)
      and the 'new' discounted price is still >= median, the discount is flagged as fake/inflated.
    - If new price is below median, the real discount percentage against normal market baseline is computed.
    """
    history = db.get_product_history(product_id)
    recorded_prices: List[float] = [
        float(h["price"]) for h in history if h.get("price") and float(h["price"]) > 0
    ]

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
        "history_count": len(recorded_prices),
    }
