import os
import datetime
import sqlite3
from zoneinfo import ZoneInfo

# ==========================================
# パス・タイムゾーン定義
# ==========================================
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
JST = ZoneInfo("Asia/Tokyo")
DB_FILE = os.path.join(BASE_DIR, "live_forums.db")

REGION_AREAS = [
    "那須エリア",
    "日光エリア",
    "県央エリア",
    "県東エリア",
    "県南エリア",
]


# ==========================================
# データベース初期化・マイグレーション
# ==========================================
def init_db():
    """SQLiteデータベースおよび必要なテーブル・カラムを初期化する。"""
    try:
        conn = sqlite3.connect(DB_FILE, timeout=10)
        conn.execute("PRAGMA busy_timeout = 10000")
        conn.execute("PRAGMA journal_mode = WAL")
        c = conn.cursor()

        # ライブ感想投稿管理
        c.execute("""
            CREATE TABLE IF NOT EXISTS posts (
                thread_id INTEGER PRIMARY KEY,
                forum_channel_id INTEGER,
                live_name TEXT,
                open_time TEXT,
                is_unlocked INTEGER DEFAULT 0,
                scheduled_event_id INTEGER
            )
        """)
        c.execute("PRAGMA table_info(posts)")
        post_columns = {col[1] for col in c.fetchall()}
        if "scheduled_event_id" not in post_columns:
            c.execute("ALTER TABLE posts ADD COLUMN scheduled_event_id INTEGER")

        # サーバー設定
        c.execute("""
            CREATE TABLE IF NOT EXISTS guild_settings (
                guild_id INTEGER PRIMARY KEY,
                forum_channel_id INTEGER,
                support_category_id INTEGER,
                support_role_id INTEGER,
                ticket_counter INTEGER DEFAULT 0,
                verify_role_id INTEGER,
                welcome_channel_id INTEGER,
                mod_log_channel_id INTEGER,
                verify_channel_id INTEGER,
                first_verify_category_id INTEGER,
                first_verify_role_id INTEGER,
                first_verify_staff_role_id INTEGER,
                stats_total_channel_id INTEGER,
                stats_staff_channel_id INTEGER,
                stats_verify_channel_id INTEGER,
                simultaneous_watch_category_id INTEGER,
                simultaneous_watch_archive_category_id INTEGER
            )
        """)

        c.execute("PRAGMA table_info(guild_settings)")
        columns = [col[1] for col in c.fetchall()]
        migrations = {
            "forum_channel_id": "INTEGER",
            "support_category_id": "INTEGER",
            "support_role_id": "INTEGER",
            "ticket_counter": "INTEGER DEFAULT 0",
            "verify_role_id": "INTEGER",
            "welcome_channel_id": "INTEGER",
            "mod_log_channel_id": "INTEGER",
            "verify_channel_id": "INTEGER",
            "first_verify_category_id": "INTEGER",
            "first_verify_role_id": "INTEGER",
            "first_verify_staff_role_id": "INTEGER",
            "stats_total_channel_id": "INTEGER",
            "stats_staff_channel_id": "INTEGER",
            "stats_verify_channel_id": "INTEGER",
            "simultaneous_watch_category_id": "INTEGER",
            "simultaneous_watch_archive_category_id": "INTEGER",
        }
        for col_name, col_type in migrations.items():
            if col_name not in columns:
                c.execute(f"ALTER TABLE guild_settings ADD COLUMN {col_name} {col_type}")

        # 地域ロール設定管理（エリア名 -> ロールID）
        c.execute("""
            CREATE TABLE IF NOT EXISTS region_roles (
                guild_id INTEGER,
                region_name TEXT,
                role_id INTEGER,
                PRIMARY KEY (guild_id, region_name)
            )
        """)

        # お問い合わせチケット管理
        c.execute("""
            CREATE TABLE IF NOT EXISTS support_tickets (
                channel_id INTEGER PRIMARY KEY,
                guild_id INTEGER,
                ticket_number INTEGER,
                creator_id INTEGER,
                subject TEXT,
                detail TEXT,
                status TEXT DEFAULT 'open',
                created_at TEXT
            )
        """)

        c.execute("""
            CREATE TABLE IF NOT EXISTS first_verify_channels (
                channel_id INTEGER PRIMARY KEY,
                guild_id INTEGER,
                user_id INTEGER,
                status TEXT DEFAULT 'open',
                created_at TEXT,
                question_key TEXT,
                answer_text TEXT
            )
        """)
        c.execute("PRAGMA table_info(first_verify_channels)")
        first_verify_columns = {col[1] for col in c.fetchall()}
        if "question_key" not in first_verify_columns:
            c.execute("ALTER TABLE first_verify_channels ADD COLUMN question_key TEXT")
        if "answer_text" not in first_verify_columns:
            c.execute("ALTER TABLE first_verify_channels ADD COLUMN answer_text TEXT")

        c.execute("""
            CREATE TABLE IF NOT EXISTS second_verify_codes (
                guild_id INTEGER,
                user_id INTEGER,
                code_salt TEXT NOT NULL,
                code_hash TEXT NOT NULL,
                expires_at INTEGER NOT NULL,
                issued_at INTEGER NOT NULL,
                used_at INTEGER,
                PRIMARY KEY (guild_id, user_id)
            )
        """)

        c.execute("""
            CREATE TABLE IF NOT EXISTS simultaneous_watch_events (
                category_id INTEGER PRIMARY KEY,
                guild_id INTEGER NOT NULL,
                event_name TEXT NOT NULL,
                stream_url TEXT NOT NULL,
                start_time TEXT NOT NULL,
                text_channel_id INTEGER NOT NULL,
                voice_channel_id INTEGER NOT NULL,
                renamed INTEGER DEFAULT 0,
                chat_unlocked INTEGER DEFAULT 0,
                scheduled_event_id INTEGER,
                status TEXT DEFAULT 'active'
            )
        """)
        c.execute("""
            CREATE TABLE IF NOT EXISTS bot_status_history (
                date TEXT PRIMARY KEY,
                bot_up INTEGER DEFAULT 0,
                bot_down INTEGER DEFAULT 0,
                discord_up INTEGER DEFAULT 0,
                discord_down INTEGER DEFAULT 0,
                ping_total INTEGER DEFAULT 0,
                ping_samples INTEGER DEFAULT 0
            )
        """)
        c.execute("PRAGMA table_info(simultaneous_watch_events)")
        watch_columns = {col[1] for col in c.fetchall()}
        if "scheduled_event_id" not in watch_columns:
            c.execute("ALTER TABLE simultaneous_watch_events ADD COLUMN scheduled_event_id INTEGER")

        conn.commit()
        conn.close()
    except sqlite3.Error as e:
        print(f"[DB初期化エラー] {e}")
        raise


def ensure_guild_row(guild_id: int):
    """指定サーバーの設定行が存在しない場合に作成する。"""
    conn = sqlite3.connect(DB_FILE, timeout=10)
    conn.execute("PRAGMA busy_timeout = 10000")
    c = conn.cursor()
    c.execute("INSERT OR IGNORE INTO guild_settings (guild_id) VALUES (?)", (guild_id,))
    conn.commit()
    conn.close()


def record_bot_status(bot_is_up: bool, discord_is_connected: bool, ping_ms: int):
    """BOTステータスを当日分の履歴へ記録する。"""
    date = datetime.datetime.now(JST).strftime("%Y-%m-%d")
    conn = sqlite3.connect(DB_FILE, timeout=10)
    conn.execute("PRAGMA busy_timeout = 10000")
    c = conn.cursor()
    c.execute("""
        INSERT INTO bot_status_history (
            date, bot_up, bot_down, discord_up, discord_down,
            ping_total, ping_samples
        )
        VALUES (?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(date) DO UPDATE SET
            bot_up = bot_up + excluded.bot_up,
            bot_down = bot_down + excluded.bot_down,
            discord_up = discord_up + excluded.discord_up,
            discord_down = discord_down + excluded.discord_down,
            ping_total = ping_total + excluded.ping_total,
            ping_samples = ping_samples + excluded.ping_samples
    """, (
        date,
        1 if bot_is_up else 0,
        0 if bot_is_up else 1,
        1 if discord_is_connected else 0,
        0 if discord_is_connected else 1,
        max(0, ping_ms),
        1,
    ))
    c.execute("""
        DELETE FROM bot_status_history
        WHERE date < ?
    """, ((datetime.datetime.now(JST) - datetime.timedelta(days=90)).strftime("%Y-%m-%d"),))
    conn.commit()
    conn.close()


def get_bot_status_history(days: int = 90) -> list[tuple]:
    """直近指定日数分のBOTステータス履歴を古い順に取得する。"""
    today = datetime.datetime.now(JST)
    start_date = (today - datetime.timedelta(days=days - 1)).strftime("%Y-%m-%d")
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute("""
        SELECT date, bot_up, bot_down, discord_up, discord_down,
               ping_total, ping_samples
        FROM bot_status_history
        WHERE date >= ?
        ORDER BY date ASC
    """, (start_date,))
    rows = c.fetchall()
    conn.close()
    return rows


# ==========================================
# ライブ感想フォーラム設定・投稿管理
# ==========================================
def get_target_forum_id(guild_id: int) -> int | None:
    """ライブ感想投稿を作成するフォーラムチャンネルIDを取得する。"""
    ensure_guild_row(guild_id)
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute("SELECT forum_channel_id FROM guild_settings WHERE guild_id = ?", (guild_id,))
    row = c.fetchone()
    conn.close()
    return row[0] if row else None


def set_target_forum_id(guild_id: int, forum_channel_id: int | None):
    """ライブ感想投稿を作成するフォーラムチャンネルIDを保存する。"""
    ensure_guild_row(guild_id)
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute(
        "UPDATE guild_settings SET forum_channel_id = ? WHERE guild_id = ?",
        (forum_channel_id, guild_id)
    )
    conn.commit()
    conn.close()


def save_live_post(
    thread_id: int,
    forum_channel_id: int,
    live_name: str,
    open_time_iso: str,
    is_unlocked: int,
    scheduled_event_id: int | None = None
):
    """ライブ感想投稿レコードを保存または更新する。"""
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute(
        """
        INSERT OR REPLACE INTO posts
        (thread_id, forum_channel_id, live_name, open_time, is_unlocked, scheduled_event_id)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (thread_id, forum_channel_id, live_name, open_time_iso, is_unlocked, scheduled_event_id)
    )
    conn.commit()
    conn.close()


def get_locked_posts():
    """未解除（ロック中）のライブ感想投稿一覧を取得する。"""
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute(
        "SELECT thread_id, forum_channel_id, live_name, open_time FROM posts WHERE is_unlocked = 0"
    )
    rows = c.fetchall()
    conn.close()
    return rows


def mark_post_unlocked(thread_id: int):
    """指定スレッドのライブ感想投稿を解除済みに更新する。"""
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute("UPDATE posts SET is_unlocked = 1 WHERE thread_id = ?", (thread_id,))
    conn.commit()
    conn.close()


def save_simultaneous_watch(
    guild_id: int,
    event_name: str,
    stream_url: str,
    start_time: str,
    category_id: int,
    text_channel_id: int,
    voice_channel_id: int,
    renamed: bool,
    chat_unlocked: bool,
    scheduled_event_id: int | None = None
):
    """同時視聴予約を保存する。"""
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute(
        """
        INSERT OR REPLACE INTO simultaneous_watch_events
        (
            category_id,
            guild_id,
            event_name,
            stream_url,
            start_time,
            text_channel_id,
            voice_channel_id,
            renamed,
            chat_unlocked,
            scheduled_event_id,
            status
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'active')
        """,
        (
            category_id,
            guild_id,
            event_name,
            stream_url,
            start_time,
            text_channel_id,
            voice_channel_id,
            1 if renamed else 0,
            1 if chat_unlocked else 0,
            scheduled_event_id
        )
    )
    conn.commit()
    conn.close()


def get_simultaneous_watch_events():
    """自動更新対象の同時視聴予約一覧を取得する。"""
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute(
        """
        SELECT guild_id, event_name, stream_url, start_time,
               category_id, text_channel_id, voice_channel_id,
               renamed, chat_unlocked, scheduled_event_id
        FROM simultaneous_watch_events
        WHERE status = 'active'
        """
    )
    rows = c.fetchall()
    conn.close()
    return rows


def mark_simultaneous_watch_renamed(category_id: int):
    """同時視聴カテゴリの名前変更済みを保存する。"""
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute(
        "UPDATE simultaneous_watch_events SET renamed = 1 WHERE category_id = ?",
        (category_id,)
    )
    conn.commit()
    conn.close()


def mark_simultaneous_watch_chat_unlocked(category_id: int):
    """同時視聴チャットの解禁済みを保存する。"""
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute(
        "UPDATE simultaneous_watch_events SET chat_unlocked = 1 WHERE category_id = ?",
        (category_id,)
    )
    conn.commit()
    conn.close()


def mark_simultaneous_watch_archived(category_id: int):
    """同時視聴イベントをアーカイブ済みにする。"""
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute(
        "UPDATE simultaneous_watch_events SET status = 'archived' WHERE category_id = ?",
        (category_id,)
    )
    conn.commit()
    conn.close()


def mark_simultaneous_watch_cancelled(category_id: int):
    """同時視聴イベントをキャンセル済みにする。"""
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute(
        "UPDATE simultaneous_watch_events SET status = 'cancelled' WHERE category_id = ?",
        (category_id,)
    )
    conn.commit()
    conn.close()


def get_managed_posts(forum_channel_id: int | None = None, limit: int = 25):
    """Botが管理しているライブ感想投稿の一覧を取得する。"""
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    if forum_channel_id:
        c.execute(
            """
            SELECT thread_id, forum_channel_id, live_name, open_time, is_unlocked
            FROM posts
            WHERE forum_channel_id = ?
            ORDER BY thread_id DESC
            LIMIT ?
            """,
            (forum_channel_id, limit)
        )
    else:
        c.execute(
            """
            SELECT thread_id, forum_channel_id, live_name, open_time, is_unlocked
            FROM posts
            ORDER BY thread_id DESC
            LIMIT ?
            """,
            (limit,)
        )
    rows = c.fetchall()
    conn.close()
    return rows


def delete_post_record(thread_id: int):
    """DBから指定スレッドのライブ投稿レコードを削除する。"""
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute("DELETE FROM posts WHERE thread_id = ?", (thread_id,))
    conn.commit()
    conn.close()


# ==========================================
# お問い合わせチケット設定・採番・履歴管理
# ==========================================
def get_support_settings(guild_id: int) -> tuple[int | None, int | None]:
    """お問い合わせカテゴリIDと運営チームロールIDを取得する。"""
    ensure_guild_row(guild_id)
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute(
        "SELECT support_category_id, support_role_id FROM guild_settings WHERE guild_id = ?",
        (guild_id,)
    )
    row = c.fetchone()
    conn.close()
    if not row:
        return None, None
    return row[0], row[1]


def set_support_category_id(guild_id: int, category_id: int | None):
    """お問い合わせカテゴリIDを保存する。"""
    ensure_guild_row(guild_id)
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute(
        "UPDATE guild_settings SET support_category_id = ? WHERE guild_id = ?",
        (category_id, guild_id)
    )
    conn.commit()
    conn.close()


def set_support_role_id(guild_id: int, role_id: int | None):
    """運営チームロールIDを保存する。"""
    ensure_guild_row(guild_id)
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute(
        "UPDATE guild_settings SET support_role_id = ? WHERE guild_id = ?",
        (role_id, guild_id)
    )
    conn.commit()
    conn.close()


def allocate_next_ticket_number(guild_id: int) -> int:
    """0000 から始まる昇順のチケット番号を払い出し、カウンタをインクリメントする。
    チケットを削除・クローズしても欠番を埋めたり番号を戻したりせず、常に単調増加させる。
    """
    ensure_guild_row(guild_id)
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    try:
        c.execute("BEGIN IMMEDIATE")
        c.execute("SELECT ticket_counter FROM guild_settings WHERE guild_id = ?", (guild_id,))
        row = c.fetchone()
        raw_current = row[0] if (row and row[0] is not None) else 0
        current = raw_current if isinstance(raw_current, int) and raw_current >= 0 else 0

        next_number = current
        updated_counter = next_number + 1
        c.execute(
            "UPDATE guild_settings SET ticket_counter = ? WHERE guild_id = ?",
            (updated_counter, guild_id)
        )
        conn.commit()
        return next_number
    except Exception as e:
        conn.rollback()
        print(f"[チケット番号採番エラー] guild_id={guild_id}: {e}")
        raise
    finally:
        conn.close()


def create_support_ticket_record(
    channel_id: int,
    guild_id: int,
    ticket_number: int,
    creator_id: int,
    subject: str,
    detail: str,
    created_at: str
):
    """新規お問い合わせチケットレコードをDBに保存する。"""
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute(
        """
        INSERT INTO support_tickets (
            channel_id, guild_id, ticket_number, creator_id, subject, detail, status, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, 'open', ?)
        """,
        (channel_id, guild_id, ticket_number, creator_id, subject, detail, created_at)
    )
    conn.commit()
    conn.close()


def mark_ticket_closed(channel_id: int):
    """指定チケットチャンネルのステータスを closed に更新する。"""
    try:
        conn = sqlite3.connect(DB_FILE)
        c = conn.cursor()
        c.execute("UPDATE support_tickets SET status = 'closed' WHERE channel_id = ?", (channel_id,))
        conn.commit()
        conn.close()
    except sqlite3.Error as e:
        print(f"[チケットDB更新エラー] channel_id={channel_id}: {e}")


def get_support_ticket_creator_id(channel_id: int) -> int | None:
    """チケットチャンネルの作成者IDを取得する。"""
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute("SELECT creator_id FROM support_tickets WHERE channel_id = ?", (channel_id,))
    row = c.fetchone()
    conn.close()
    return row[0] if row else None


# ==========================================
# ウェルカム・認証・モデレーションログ・地域ロール設定
# ==========================================
def get_verify_role_id(guild_id: int) -> int | None:
    """認証ロールIDを取得する。"""
    ensure_guild_row(guild_id)
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute("SELECT verify_role_id FROM guild_settings WHERE guild_id = ?", (guild_id,))
    row = c.fetchone()
    conn.close()
    return row[0] if row else None


def set_verify_role_id(guild_id: int, role_id: int | None):
    """認証ロールIDを保存する。"""
    ensure_guild_row(guild_id)
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute(
        "UPDATE guild_settings SET verify_role_id = ? WHERE guild_id = ?",
        (role_id, guild_id)
    )
    conn.commit()
    conn.close()


def get_verify_channel_id(guild_id: int) -> int | None:
    """専用認証チャンネルIDを取得する。"""
    ensure_guild_row(guild_id)
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute("SELECT verify_channel_id FROM guild_settings WHERE guild_id = ?", (guild_id,))
    row = c.fetchone()
    conn.close()
    return row[0] if row else None


def set_verify_channel_id(guild_id: int, channel_id: int | None):
    """専用認証チャンネルIDを保存する。"""
    ensure_guild_row(guild_id)
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute(
        "UPDATE guild_settings SET verify_channel_id = ? WHERE guild_id = ?",
        (channel_id, guild_id)
    )
    conn.commit()
    conn.close()


def get_simultaneous_watch_category_id(guild_id: int) -> int | None:
    """同時視聴に使用する既存カテゴリIDを取得する。"""
    ensure_guild_row(guild_id)
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute(
        "SELECT simultaneous_watch_category_id FROM guild_settings WHERE guild_id = ?",
        (guild_id,)
    )
    row = c.fetchone()
    conn.close()
    return row[0] if row else None


def set_simultaneous_watch_category_id(guild_id: int, category_id: int | None):
    """同時視聴に使用する既存カテゴリIDを保存する。"""
    ensure_guild_row(guild_id)
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute(
        "UPDATE guild_settings SET simultaneous_watch_category_id = ? WHERE guild_id = ?",
        (category_id, guild_id)
    )
    conn.commit()
    conn.close()


def get_simultaneous_watch_archive_category_id(guild_id: int) -> int | None:
    """同時視聴の連携チャンネルを移動するアーカイブカテゴリIDを取得する。"""
    ensure_guild_row(guild_id)
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute(
        "SELECT simultaneous_watch_archive_category_id FROM guild_settings WHERE guild_id = ?",
        (guild_id,)
    )
    row = c.fetchone()
    conn.close()
    return row[0] if row else None


def set_simultaneous_watch_archive_category_id(guild_id: int, category_id: int | None):
    """同時視聴の連携チャンネルを移動するアーカイブカテゴリIDを保存する。"""
    ensure_guild_row(guild_id)
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute(
        "UPDATE guild_settings SET simultaneous_watch_archive_category_id = ? WHERE guild_id = ?",
        (category_id, guild_id)
    )
    conn.commit()
    conn.close()


def issue_second_verify_code(
    guild_id: int,
    user_id: int,
    code_salt: str,
    code_hash: str,
    issued_at: int,
    expires_at: int
):
    """第二認証コードを発行し、既存コードを上書きする。"""
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute(
        """
        INSERT OR REPLACE INTO second_verify_codes
        (guild_id, user_id, code_salt, code_hash, expires_at, issued_at, used_at)
        VALUES (?, ?, ?, ?, ?, ?, NULL)
        """,
        (guild_id, user_id, code_salt, code_hash, expires_at, issued_at)
    )
    conn.commit()
    conn.close()


def get_second_verify_code(guild_id: int, user_id: int) -> tuple[str, str, int, int | None, int] | None:
    """コードのソルト、ハッシュ、有効期限、使用日時、発行日時を取得する。"""
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute(
        """
        SELECT code_salt, code_hash, expires_at, used_at, issued_at
        FROM second_verify_codes
        WHERE guild_id = ? AND user_id = ?
        """,
        (guild_id, user_id)
    )
    row = c.fetchone()
    conn.close()
    return tuple(row) if row else None


def mark_second_verify_code_used(guild_id: int, user_id: int, used_at: int):
    """第二認証コードを使用済みにする。"""
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute(
        """
        UPDATE second_verify_codes
        SET used_at = ?
        WHERE guild_id = ? AND user_id = ?
        """,
        (used_at, guild_id, user_id)
    )
    conn.commit()
    conn.close()


def revoke_second_verify_code(guild_id: int, user_id: int):
    """第二認証コードを無効化する。"""
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute(
        "DELETE FROM second_verify_codes WHERE guild_id = ? AND user_id = ?",
        (guild_id, user_id)
    )
    conn.commit()
    conn.close()


def get_first_verify_settings(guild_id: int) -> tuple[int | None, int | None, int | None]:
    """第一認証のカテゴリ・付与ロール・運営ロールを取得する。"""
    ensure_guild_row(guild_id)
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute(
        """
        SELECT first_verify_category_id, first_verify_role_id, first_verify_staff_role_id
        FROM guild_settings WHERE guild_id = ?
        """,
        (guild_id,)
    )
    row = c.fetchone()
    conn.close()
    return tuple(row) if row else (None, None, None)


def set_first_verify_category_id(guild_id: int, category_id: int | None):
    ensure_guild_row(guild_id)
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute(
        "UPDATE guild_settings SET first_verify_category_id = ? WHERE guild_id = ?",
        (category_id, guild_id)
    )
    conn.commit()
    conn.close()


def set_first_verify_role_id(guild_id: int, role_id: int | None):
    ensure_guild_row(guild_id)
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute(
        "UPDATE guild_settings SET first_verify_role_id = ? WHERE guild_id = ?",
        (role_id, guild_id)
    )
    conn.commit()
    conn.close()


def set_first_verify_staff_role_id(guild_id: int, role_id: int | None):
    ensure_guild_row(guild_id)
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute(
        "UPDATE guild_settings SET first_verify_staff_role_id = ? WHERE guild_id = ?",
        (role_id, guild_id)
    )
    conn.commit()
    conn.close()


def create_first_verify_channel_record(
    channel_id: int,
    guild_id: int,
    user_id: int,
    created_at: str
):
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute(
        """
        INSERT OR REPLACE INTO first_verify_channels
        (channel_id, guild_id, user_id, status, created_at)
        VALUES (?, ?, ?, 'open', ?)
        """,
        (channel_id, guild_id, user_id, created_at)
    )
    conn.commit()
    conn.close()


def get_open_first_verify_channel(guild_id: int, user_id: int) -> int | None:
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute(
        """
        SELECT channel_id FROM first_verify_channels
        WHERE guild_id = ? AND user_id = ? AND status = 'open'
        ORDER BY created_at DESC LIMIT 1
        """,
        (guild_id, user_id)
    )
    row = c.fetchone()
    conn.close()
    return row[0] if row else None


def mark_first_verify_channel_closed(channel_id: int):
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute(
        "UPDATE first_verify_channels SET status = 'closed' WHERE channel_id = ?",
        (channel_id,)
    )
    conn.commit()
    conn.close()


def get_first_verify_channel_user_id(channel_id: int) -> int | None:
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute(
        "SELECT user_id FROM first_verify_channels WHERE channel_id = ?",
        (channel_id,)
    )
    row = c.fetchone()
    conn.close()
    return row[0] if row else None


def set_first_verify_question(channel_id: int, question_key: str):
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute(
        "UPDATE first_verify_channels SET question_key = ?, answer_text = NULL WHERE channel_id = ?",
        (question_key, channel_id)
    )
    conn.commit()
    conn.close()


def get_first_verify_question(channel_id: int) -> str | None:
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute(
        "SELECT question_key FROM first_verify_channels WHERE channel_id = ?",
        (channel_id,)
    )
    row = c.fetchone()
    conn.close()
    return row[0] if row else None


def set_first_verify_answer(channel_id: int, answer_text: str):
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute(
        "UPDATE first_verify_channels SET answer_text = ? WHERE channel_id = ?",
        (answer_text, channel_id)
    )
    conn.commit()
    conn.close()


def get_first_verify_answer(channel_id: int) -> str | None:
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute(
        "SELECT answer_text FROM first_verify_channels WHERE channel_id = ?",
        (channel_id,)
    )
    row = c.fetchone()
    conn.close()
    return row[0] if row else None


def get_open_first_verify_channels() -> list[tuple[int, int, int, str, str | None]]:
    """審査待ちの第一認証チャンネル一覧を取得する。"""
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute(
        """
        SELECT channel_id, guild_id, user_id, created_at, answer_text
        FROM first_verify_channels
        WHERE status = 'open'
        """
    )
    rows = c.fetchall()
    conn.close()
    return rows


def get_welcome_channel_id(guild_id: int) -> int | None:
    """ウェルカムメッセージ送信先のチャンネルIDを取得する。"""
    ensure_guild_row(guild_id)
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute("SELECT welcome_channel_id FROM guild_settings WHERE guild_id = ?", (guild_id,))
    row = c.fetchone()
    conn.close()
    return row[0] if row else None


def set_welcome_channel_id(guild_id: int, channel_id: int | None):
    """ウェルカムメッセージ送信先のチャンネルIDを保存する。"""
    ensure_guild_row(guild_id)
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute(
        "UPDATE guild_settings SET welcome_channel_id = ? WHERE guild_id = ?",
        (channel_id, guild_id)
    )
    conn.commit()
    conn.close()


def get_mod_log_channel_id(guild_id: int) -> int | None:
    """タイムアウト・キック・BANログの送信先チャンネルIDを取得する。"""
    ensure_guild_row(guild_id)
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute("SELECT mod_log_channel_id FROM guild_settings WHERE guild_id = ?", (guild_id,))
    row = c.fetchone()
    conn.close()
    return row[0] if row else None


def set_mod_log_channel_id(guild_id: int, channel_id: int | None):
    """タイムアウト・キック・BANログの送信先チャンネルIDを保存する。"""
    ensure_guild_row(guild_id)
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute(
        "UPDATE guild_settings SET mod_log_channel_id = ? WHERE guild_id = ?",
        (channel_id, guild_id)
    )
    conn.commit()
    conn.close()


def get_member_stats_channel_ids(guild_id: int) -> tuple[int | None, int | None, int | None]:
    """合計・運営・認証済み人数表示ボイスチャンネルのIDを取得する。"""
    ensure_guild_row(guild_id)
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute(
        """
        SELECT stats_total_channel_id, stats_staff_channel_id, stats_verify_channel_id
        FROM guild_settings WHERE guild_id = ?
        """,
        (guild_id,)
    )
    row = c.fetchone()
    conn.close()
    return tuple(row) if row else (None, None, None)


def set_member_stats_channel_ids(
    guild_id: int,
    total_channel_id: int | None,
    staff_channel_id: int | None,
    verify_channel_id: int | None
):
    """人数表示ボイスチャンネルのIDを保存する。"""
    ensure_guild_row(guild_id)
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute(
        """
        UPDATE guild_settings
        SET stats_total_channel_id = ?, stats_staff_channel_id = ?, stats_verify_channel_id = ?
        WHERE guild_id = ?
        """,
        (total_channel_id, staff_channel_id, verify_channel_id, guild_id)
    )
    conn.commit()
    conn.close()


def get_region_role_map(guild_id: int) -> dict[str, int]:
    """サーバーに保存されている地域名とロールIDの対応辞書を取得する。"""
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute("SELECT region_name, role_id FROM region_roles WHERE guild_id = ?", (guild_id,))
    rows = c.fetchall()
    conn.close()
    return {region: role_id for region, role_id in rows if role_id}


def set_region_role_id(guild_id: int, region_name: str, role_id: int | None):
    """指定地域のロールIDをDBに保存または削除する。"""
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    if role_id is None:
        c.execute(
            "DELETE FROM region_roles WHERE guild_id = ? AND region_name = ?",
            (guild_id, region_name)
        )
    else:
        c.execute(
            """
            INSERT OR REPLACE INTO region_roles (guild_id, region_name, role_id)
            VALUES (?, ?, ?)
            """,
            (guild_id, region_name, role_id)
        )
    conn.commit()
    conn.close()