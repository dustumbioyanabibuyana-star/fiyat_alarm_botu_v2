"""
Database module for Fiyat Alarm Botu (SQLite Persistence & Price History).
Handles storage of products, price history, lowest price tracking, and price drop detection.
"""

import os
import re
import sqlite3
from datetime import datetime
from typing import Dict, List, Optional, Tuple, Any, Union


def extract_model_token(title: str) -> Optional[str]:
    """
    Extracts a representative hardware model token from product title for peer benchmarking.
    Prioritizes high-value GPUs first, then enthusiast CPUs.
    Examples:
        'MSI GeForce RTX 5090 SUPRIM LIQUID 32GB' -> 'RTX 5090'
        'ASUS ROG Strix RTX 4080 Super 16GB' -> 'RTX 4080 SUPER'
        'AMD Ryzen 7 7800X3D 4.2GHz' -> '7800X3D'
    """
    patterns = [
        # RTX 50xx series
        r'\b(RTX\s*5090|RTX\s*5080|RTX\s*5070\s*TI|RTX\s*5070|RTX\s*5060\s*TI|RTX\s*5060)\b',
        # RTX 40xx series
        r'\b(RTX\s*4090|RTX\s*4080\s*SUPER|RTX\s*4080|RTX\s*4070\s*TI\s*SUPER|RTX\s*4070\s*TI|RTX\s*4070\s*SUPER|RTX\s*4070|RTX\s*4060\s*TI|RTX\s*4060)\b',
        # Radeon RX 7xxx series
        r'\b(RX\s*7900\s*XTX|RX\s*7900\s*XT|RX\s*7800\s*XT|RX\s*7700\s*XT|RX\s*7600\s*XT|RX\s*7600)\b',
        # AMD X3D / Ryzen processors
        r'\b(9800X3D|7800X3D|7950X3D|7900X3D|9950X|9900X|9700X|7700X|7600X)\b',
        # Intel Core processors
        r'\b(14900KS|14900KF|14900K|14700KF|14700K|14600KF|14600K|13900KS|13900KF|13900K|13700KF|13700K)\b',
    ]
    title_upper = title.upper()
    for pat in patterns:
        m = re.search(pat, title_upper, re.IGNORECASE)
        if m:
            return " ".join(m.group(1).upper().split())
    return None


class Database:
    """Manages SQLite operations for products and their price history."""

    def __init__(self, db_path: str = "fiyat_alarm_botu/price_tracker.db") -> None:
        self.db_path = db_path
        if self.db_path != ":memory:":
            abs_dir = os.path.dirname(os.path.abspath(self.db_path))
            if abs_dir:
                os.makedirs(abs_dir, exist_ok=True)

    def _get_connection(self) -> sqlite3.Connection:
        """Helper to get a SQLite connection with Row factory enabled."""
        conn = sqlite3.connect(self.db_path, timeout=30.0)
        conn.row_factory = sqlite3.Row
        return conn

    def init_db(self) -> None:
        """Initializes database tables and indexes if they do not exist."""
        with self._get_connection() as conn:
            cursor = conn.cursor()
            if self.db_path != ":memory:":
                cursor.execute("PRAGMA journal_mode=WAL;")
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS products (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    url TEXT UNIQUE NOT NULL,
                    store TEXT NOT NULL,
                    title TEXT NOT NULL,
                    category TEXT DEFAULT '',
                    current_price REAL NOT NULL,
                    normal_price REAL NOT NULL,
                    campaign_price REAL,
                    campaign_name TEXT,
                    lowest_price REAL NOT NULL,
                    is_in_stock INTEGER NOT NULL DEFAULT 1,
                    first_seen_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    last_checked_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                );
            """)

            cursor.execute("""
                CREATE TABLE IF NOT EXISTS price_history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    product_id INTEGER NOT NULL,
                    price REAL NOT NULL,
                    campaign_name TEXT,
                    recorded_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    FOREIGN KEY (product_id) REFERENCES products (id) ON DELETE CASCADE
                );
            """)

            cursor.execute("""
                CREATE TABLE IF NOT EXISTS custom_targets (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    url TEXT UNIQUE NOT NULL,
                    category TEXT DEFAULT '',
                    target_price REAL,
                    added_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                );
            """)

            cursor.execute("CREATE INDEX IF NOT EXISTS idx_products_url ON products(url);")
            cursor.execute("CREATE INDEX IF NOT EXISTS idx_history_product_id ON price_history(product_id);")
            cursor.execute("CREATE INDEX IF NOT EXISTS idx_custom_targets_url ON custom_targets(url);")
            conn.commit()

    def record_history(
        self,
        product_id: int,
        price: float,
        campaign_name: Optional[str] = None,
        recorded_at: Optional[str] = None
    ) -> None:
        """Records a price snapshot into price_history table."""
        if recorded_at is None:
            recorded_at = datetime.now().isoformat()

        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("""
                INSERT INTO price_history (product_id, price, campaign_name, recorded_at)
                VALUES (?, ?, ?, ?)
            """, (product_id, price, campaign_name, recorded_at))
            conn.commit()

    def get_product_history(self, product_id: int) -> List[Dict[str, Any]]:
        """Returns price history records for a specific product ID in ascending order."""
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("""
                SELECT id, product_id, price, campaign_name, recorded_at
                FROM price_history
                WHERE product_id = ?
                ORDER BY id ASC
            """, (product_id,))
            return [dict(row) for row in cursor.fetchall()]

    def get_product_by_url(self, url: str) -> Optional[Dict[str, Any]]:
        """Returns product record by url if exists, else None."""
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT * FROM products WHERE url = ?", (url,))
            row = cursor.fetchone()
            return dict(row) if row else None

    def get_all_products(self) -> List[Dict[str, Any]]:
        """Returns all products in database."""
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT * FROM products ORDER BY id DESC")
            return [dict(row) for row in cursor.fetchall()]

    def upsert_product(
        self,
        url: str,
        title: str,
        store: str,
        normal_price: float,
        campaign_price: Optional[float],
        campaign_name: Optional[str],
        is_in_stock: bool,
        category: str = ""
    ) -> Tuple[Dict[str, Any], bool, bool]:
        """
        Inserts or updates product data.
        Calculates effective price, lowest price, price drop flag, and maintains history.

        Returns:
            Tuple[product_dict, is_new_product, is_price_drop]
        """
        effective_price = (
            campaign_price
            if (campaign_price is not None and campaign_price > 0)
            else normal_price
        )
        now_str = datetime.now().isoformat()
        stock_int = 1 if is_in_stock else 0

        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT * FROM products WHERE url = ?", (url,))
            existing = cursor.fetchone()

            if existing is None:
                is_new_product = True
                is_price_drop = False
                has_valid_price = bool(effective_price is not None and effective_price > 0)
                lowest_price = effective_price if has_valid_price else 0.0
                current_price = effective_price if has_valid_price else 0.0

                cursor.execute("""
                    INSERT INTO products (
                        url, store, title, category,
                        current_price, normal_price, campaign_price, campaign_name,
                        lowest_price, is_in_stock, first_seen_at, last_checked_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, (
                    url, store, title, category,
                    current_price, normal_price, campaign_price, campaign_name,
                    lowest_price, stock_int, now_str, now_str
                ))
                product_id = cursor.lastrowid

                # Initial history record only if price is valid (> 0)
                if has_valid_price:
                    cursor.execute("""
                        INSERT INTO price_history (product_id, price, campaign_name, recorded_at)
                        VALUES (?, ?, ?, ?)
                    """, (product_id, effective_price, campaign_name, now_str))

            else:
                is_new_product = False
                old_current_price = existing["current_price"]
                old_lowest_price = existing["lowest_price"]
                product_id = existing["id"]

                has_valid_price = bool(effective_price is not None and effective_price > 0)
                if has_valid_price:
                    is_price_drop = bool(
                        old_current_price is not None
                        and old_current_price > 0
                        and effective_price < old_current_price
                    )
                    new_lowest_price = (
                        min(old_lowest_price, effective_price)
                        if (old_lowest_price is not None and old_lowest_price > 0)
                        else effective_price
                    )
                    saved_current_price = effective_price
                else:
                    is_price_drop = False
                    new_lowest_price = old_lowest_price
                    saved_current_price = (
                        old_current_price
                        if (old_current_price is not None and old_current_price > 0)
                        else 0.0
                    )

                prod_category = category if category else existing["category"]

                cursor.execute("""
                    UPDATE products SET
                        title = ?,
                        store = ?,
                        category = ?,
                        current_price = ?,
                        normal_price = ?,
                        campaign_price = ?,
                        campaign_name = ?,
                        lowest_price = ?,
                        is_in_stock = ?,
                        last_checked_at = ?
                    WHERE id = ?
                """, (
                    title, store, prod_category,
                    saved_current_price, normal_price, campaign_price, campaign_name,
                    new_lowest_price, stock_int, now_str, product_id
                ))

                # Record history only if valid price changed
                if has_valid_price and effective_price != old_current_price:
                    cursor.execute("""
                        INSERT INTO price_history (product_id, price, campaign_name, recorded_at)
                        VALUES (?, ?, ?, ?)
                    """, (product_id, effective_price, campaign_name, now_str))

            conn.commit()

            cursor.execute("SELECT * FROM products WHERE id = ?", (product_id,))
            updated_row = dict(cursor.fetchone())

        return (updated_row, is_new_product, is_price_drop)

    def find_peer_benchmark(
        self,
        title: str,
        exclude_url: Optional[str] = None
    ) -> Optional[Dict[str, Any]]:
        """
        Finds the lowest price among existing products in database sharing the same hardware model.
        Used to detect severe below-market pricing on newly listed products (Zero History Price Errors).
        """
        model_key = extract_model_token(title)
        if not model_key:
            return None

        # Prepare SQL LIKE pattern (e.g., '%RTX%5090%')
        words = model_key.split()
        sql_like = "%" + "%".join(words) + "%"

        with self._get_connection() as conn:
            cursor = conn.cursor()
            if exclude_url:
                cursor.execute("""
                    SELECT current_price, lowest_price
                    FROM products
                    WHERE UPPER(title) LIKE UPPER(?) AND url != ? AND current_price > 0
                """, (sql_like, exclude_url))
            else:
                cursor.execute("""
                    SELECT current_price, lowest_price
                    FROM products
                    WHERE UPPER(title) LIKE UPPER(?) AND current_price > 0
                """, (sql_like,))

            rows = cursor.fetchall()
            if not rows:
                return None

            prices = [float(r["current_price"]) for r in rows if r["current_price"] and float(r["current_price"]) > 0]
            if not prices:
                return None

            min_price = min(prices)
            avg_price = sum(prices) / len(prices)

            return {
                "model_key": model_key,
                "count": len(prices),
                "min_price": min_price,
                "avg_price": avg_price,
            }

    def delete_product(self, url_or_id: Union[int, str]) -> bool:
        """Deletes a product and its associated price history by id or url."""
        with self._get_connection() as conn:
            cursor = conn.cursor()
            is_id = False
            if isinstance(url_or_id, int):
                is_id = True
            elif isinstance(url_or_id, str) and url_or_id.isdigit():
                is_id = True

            if is_id:
                cursor.execute("DELETE FROM products WHERE id = ?", (int(url_or_id),))
            else:
                cursor.execute("DELETE FROM products WHERE url = ?", (str(url_or_id),))
            conn.commit()
            return cursor.rowcount > 0

    def search_products(self, query: str, limit: int = 15) -> List[Dict[str, Any]]:
        """Searches products by title or url."""
        pattern = f"%{query.strip()}%"
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("""
                SELECT * FROM products
                WHERE title LIKE ? OR url LIKE ?
                ORDER BY current_price ASC
                LIMIT ?
            """, (pattern, pattern, limit))
            return [dict(r) for r in cursor.fetchall()]

    def add_custom_target(
        self,
        url: str,
        category: str = "",
        target_price: Optional[float] = None
    ) -> bool:
        """Adds a custom tracking target (product or category) if not already present."""
        clean_url = url.strip()
        with self._get_connection() as conn:
            cursor = conn.cursor()
            try:
                cursor.execute("""
                    INSERT INTO custom_targets (url, category, target_price)
                    VALUES (?, ?, ?)
                """, (clean_url, category.strip(), target_price))
                conn.commit()
                return True
            except sqlite3.IntegrityError:
                return False

    def get_custom_targets(self) -> List[Dict[str, Any]]:
        """Returns all dynamically tracked custom targets."""
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT * FROM custom_targets ORDER BY id ASC")
            return [dict(r) for r in cursor.fetchall()]

    def delete_custom_target(self, url_or_id: Union[int, str]) -> bool:
        """Removes a custom tracking target by url or id."""
        with self._get_connection() as conn:
            cursor = conn.cursor()
            is_id = isinstance(url_or_id, int) or (isinstance(url_or_id, str) and url_or_id.isdigit())
            if is_id:
                cursor.execute("DELETE FROM custom_targets WHERE id = ?", (int(url_or_id),))
            else:
                cursor.execute("DELETE FROM custom_targets WHERE url = ?", (str(url_or_id),))
            conn.commit()
            return cursor.rowcount > 0
