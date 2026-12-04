import json
import os
import time
import certifi
import mysql.connector
from mysql.connector import pooling
from dotenv import load_dotenv

load_dotenv()

_DB_POOL = None
_LAST_USED = 0.0
_IDLE_PING_SECONDS = 30.0


def _build_db_config():
    config = {
        "host": os.getenv("DB_HOST", "localhost"),
        "port": int(os.getenv("DB_PORT", "3306")),
        "user": os.getenv("DB_USER", "root"),
        "password": os.getenv("DB_PASSWORD", ""),
        "database": os.getenv("DB_NAME", "db_peminatan_skripsi"),
        "connection_timeout": 15,
        "autocommit": True,
    }

    use_ssl = os.getenv("DB_SSL", "false").strip().lower() in ("1", "true", "yes")
    if use_ssl:
        config["ssl_ca"] = os.getenv("DB_SSL_CA", certifi.where())
        config["ssl_verify_cert"] = True

    return config


def _get_pool():
    global _DB_POOL
    if _DB_POOL is None:
        _DB_POOL = pooling.MySQLConnectionPool(
            pool_name="sipeminatan_pool",
            pool_size=3,
            pool_reset_session=False,
            **_build_db_config(),
        )
    return _DB_POOL


def _pastikan_koneksi_hidup(conn):
    target = getattr(conn, "_cnx", conn)
    if hasattr(target, "ping"):
        target.ping(reconnect=True, attempts=2, delay=0)
    elif not conn.is_connected():
        target.reconnect(attempts=2, delay=0)


def get_db_connection():
    """Mengambil koneksi MySQL dari pool hangat agar tidak mengulang SSL handshake tiap klik."""
    global _DB_POOL, _LAST_USED
    now = time.monotonic()

    try:
        conn = _get_pool().get_connection()
        # Cek ulang koneksi hanya jika idle > 30 detik agar perpindahan halaman beruntun tetap instan
        if (now - _LAST_USED) > _IDLE_PING_SECONDS or not conn.is_connected():
            _pastikan_koneksi_hidup(conn)
        _LAST_USED = now
        return conn
    except Exception:
        # Reset pool jika koneksi cloud sempat terputus lalu buat koneksi baru yang aman
        _DB_POOL = None
        _LAST_USED = now
        return mysql.connector.connect(**_build_db_config())


def parse_json_field(value):
    if isinstance(value, (str, bytes, bytearray)):
        return json.loads(value)
    return value


def load_rules(conn, only_active=True):
    """Memuat header aturan beserta daftar kondisinya dari MySQL."""
    cursor = conn.cursor(dictionary=True)

    query_aturan = """
        SELECT a.kode_aturan, a.kode_pedoman, p.judul_singkat AS judul_pedoman,
               p.isi_pedoman, a.nama_aturan, a.tipe_aturan, a.operator_logika,
               a.hasil_keputusan, a.prioritas, a.is_active
        FROM aturan a
        LEFT JOIN pedoman p ON a.kode_pedoman = p.kode_pedoman
        WHERE a.deleted_at IS NULL
    """
    if only_active:
        query_aturan += " AND a.is_active = 1"
    query_aturan += " ORDER BY a.prioritas ASC, a.kode_aturan ASC"

    cursor.execute(query_aturan)
    rules = cursor.fetchall()

    cursor.execute("""
        SELECT id, kode_aturan, atribut, label_atribut, operator, nilai_ambang
        FROM kondisi_aturan
        ORDER BY id ASC
    """)
    all_conditions = cursor.fetchall()
    cursor.close()

    kondisi_map = {}
    for k in all_conditions:
        k["nilai_ambang"] = float(k["nilai_ambang"])
        kondisi_map.setdefault(k["kode_aturan"], []).append(k)

    for rule in rules:
        rule["is_active"] = bool(rule["is_active"])
        rule["kondisi"] = kondisi_map.get(rule["kode_aturan"], [])

    return rules