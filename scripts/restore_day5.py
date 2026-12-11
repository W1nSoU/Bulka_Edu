#!/usr/bin/env python3
"""
Безпечне відновлення матеріалу:
Посада: "Продавець-приймальник", День: 5, Тип: "text"

Порядок пошуку оригіналу:
1. Папка backups/backup_*/users.db (шукає найсвіжіший бекап, де сторінок > 2).
2. Інші посади в поточній database/users.db на День 5 (де є 12 сторінок / "Інструкція по роботі з цінниками").

Перед будь-яким записом створює резервну копію поточної бази!
"""
import glob
import json
import os
import shutil
import sqlite3
from datetime import datetime
from typing import List, Optional, Tuple

ROLE = "Продавець-приймальник"
DAY = 5
CTYPE = "text"

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB_PATH = os.path.join(BASE_DIR, "database", "users.db")
BACKUPS_DIR = os.path.join(BASE_DIR, "backups")


def count_pages(content: str) -> int:
    if not content:
        return 0
    try:
        data = json.loads(content)
        if isinstance(data, list):
            return len(data)
    except Exception:
        pass
    return 1


def find_in_backups() -> Tuple[Optional[str], Optional[str]]:
    if not os.path.isdir(BACKUPS_DIR):
        return None, None
    candidates = sorted(glob.glob(os.path.join(BACKUPS_DIR, "backup_*", "users.db")), reverse=True)
    for bdb in candidates:
        try:
            conn = sqlite3.connect(bdb)
            row = conn.execute(
                "SELECT content FROM materials WHERE role=? AND day=? AND content_type=?",
                (ROLE, DAY, CTYPE),
            ).fetchone()
            conn.close()
            if row and count_pages(row[0]) > 2:
                return bdb, row[0]
        except Exception:
            continue
    return None, None


def find_in_other_roles(conn: sqlite3.Connection) -> List[Tuple[str, int, str]]:
    rows = conn.execute(
        "SELECT role, content FROM materials WHERE day=? AND content_type=?",
        (DAY, CTYPE),
    ).fetchall()
    matches = []
    for r_name, cnt in rows:
        if r_name == ROLE or not cnt:
            continue
        p_count = count_pages(cnt)
        if p_count >= 10 and ("цінник" in cnt.lower() or "надзвичайних ситуацій" in cnt.lower()):
            matches.append((r_name, p_count, cnt))
    return matches


def main():
    if not os.path.exists(DB_PATH):
        print(f"❌ Базу не знайдено за шляхом: {DB_PATH}")
        return

    conn = sqlite3.connect(DB_PATH)
    cur_row = conn.execute(
        "SELECT id, content FROM materials WHERE role=? AND day=? AND content_type=?",
        (ROLE, DAY, CTYPE),
    ).fetchone()
    print(f"Поточний запис у БД: id={cur_row[0] if cur_row else None}, сторінок={count_pages(cur_row[1]) if cur_row else 0}")

    src_desc = None
    restored_content = None

    bdb, b_content = find_in_backups()
    if b_content:
        src_desc = f"Бекап {bdb} ({count_pages(b_content)} сторінок)"
        restored_content = b_content
    else:
        others = find_in_other_roles(conn)
        if others:
            # Беремо першу роль з найбільшою кількістю сторінок (найчастіше 12, як у Приймальника)
            others.sort(key=lambda x: x[1], reverse=True)
            best_role, best_cnt, best_content = others[0]
            src_desc = f"Ідентичний матеріал із посади '{best_role}' ({best_cnt} сторінок)"
            restored_content = best_content

    if not restored_content:
        print("❌ Не знайдено ані бекапу в backups/, ані ідентичного Дня 5 в інших посадах.")
        print("Перевірте вручну: ls -la backups/ та systemctl status bulka-edu")
        conn.close()
        return

    print(f"✅ Знайдено джерело відновлення: {src_desc}")
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    safety_bak = f"{DB_PATH}.bak_{ts}"
    shutil.copy2(DB_PATH, safety_bak)
    print(f"🛡 Збережено страхувальну копію: {safety_bak}")

    conn.execute(
        "UPDATE materials SET content=?, summary=NULL, updated_at=CURRENT_TIMESTAMP WHERE role=? AND day=? AND content_type=?",
        (restored_content, ROLE, DAY, CTYPE),
    )
    conn.commit()
    conn.close()
    print(f"🎉 Успішно відновлено '{ROLE}' (День {DAY}, {count_pages(restored_content)} сторінок)!")
    print("Тепер перевірте в боті, чи все повернулося на місце.")


if __name__ == "__main__":
    main()
