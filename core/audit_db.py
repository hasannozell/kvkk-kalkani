"""Kurumsal Yetkilendirme (RBAC) ve Kalıcı SQLite Denetim İzi (Audit Trail) Veritabanı."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import sqlite3
from datetime import datetime
from typing import Any

DEFAULT_DB_PATH = "kvkk_audit.db"
PBKDF2_ITERS = 120_000

ROLE_LABELS = {
    "admin": "KVKK Yöneticisi (Tam Yetki)",
    "analyst": "Veri Analisti (Sadece Maskeleme)",
}


def _hash_password(password: str, salt: bytes | None = None) -> tuple[str, str]:
    raw_salt = salt if salt is not None else os.urandom(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), raw_salt, PBKDF2_ITERS)
    return base64.b64encode(dk).decode("ascii"), base64.b64encode(raw_salt).decode("ascii")


def _verify_password(password: str, stored_hash: str, stored_salt: str) -> bool:
    salt = base64.b64decode(stored_salt)
    calc_hash, _ = _hash_password(password, salt=salt)
    return hmac.compare_digest(calc_hash, stored_hash)


def _connect(db_path: str = DEFAULT_DB_PATH) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    return conn


def init_db(db_path: str = DEFAULT_DB_PATH) -> None:
    """SQLite kullanıcı ve denetim günlüğü tablolarını oluşturur; varsayılan hesapları tanımlar."""
    with _connect(db_path) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT UNIQUE NOT NULL,
                display_name TEXT NOT NULL,
                role TEXT NOT NULL CHECK(role IN ('admin', 'analyst')),
                password_hash TEXT NOT NULL,
                salt TEXT NOT NULL,
                active INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS audit_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp TEXT NOT NULL,
                username TEXT NOT NULL,
                role TEXT NOT NULL,
                action TEXT NOT NULL,
                resource_name TEXT NOT NULL,
                method TEXT NOT NULL,
                entity_count INTEGER NOT NULL DEFAULT 0,
                risk_before INTEGER NOT NULL DEFAULT 0,
                risk_after INTEGER NOT NULL DEFAULT 0,
                has_article6 INTEGER NOT NULL DEFAULT 0,
                status TEXT NOT NULL DEFAULT 'SUCCESS',
                details_json TEXT NOT NULL DEFAULT '{}'
            )
            """
        )

        # İlk kurulumda örnek kurumsal hesaplar (admin + analist)
        cur = conn.execute("SELECT COUNT(*) FROM users")
        if cur.fetchone()[0] == 0:
            now = datetime.now().isoformat(timespec="seconds")
            for uname, dname, role, pwd in [
                ("admin", "KVKK Yöneticisi", "admin", "Admin123!"),
                ("analist", "Veri Analisti", "analyst", "Analist123!"),
            ]:
                p_hash, p_salt = _hash_password(pwd)
                conn.execute(
                    "INSERT INTO users (username, display_name, role, password_hash, salt, active, created_at) "
                    "VALUES (?, ?, ?, ?, ?, 1, ?)",
                    (uname, dname, role, p_hash, p_salt, now),
                )
        conn.commit()


def authenticate_user(username: str, password: str, db_path: str = DEFAULT_DB_PATH) -> dict[str, Any] | None:
    """Kullanıcı adı ve parolayı PBKDF2-HMAC-SHA256 ile doğrular."""
    init_db(db_path)
    with _connect(db_path) as conn:
        row = conn.execute(
            "SELECT id, username, display_name, role, password_hash, salt, active "
            "FROM users WHERE username = ?",
            (username.strip().lower(),),
        ).fetchone()
    if row is None or not row["active"]:
        return None
    if not _verify_password(password, row["password_hash"], row["salt"]):
        return None
    return {
        "id": row["id"],
        "username": row["username"],
        "display_name": row["display_name"],
        "role": row["role"],
        "role_label": ROLE_LABELS.get(row["role"], row["role"]),
    }


def create_user(
    username: str,
    display_name: str,
    role: str,
    password: str,
    db_path: str = DEFAULT_DB_PATH,
) -> dict[str, Any]:
    """Yeni kurumsal kullanıcı oluşturur."""
    init_db(db_path)
    uname = username.strip().lower()
    if not uname or len(password) < 6:
        raise ValueError("Kullanıcı adı boş olamaz ve parola en az 6 karakter olmalıdır.")
    if role not in ("admin", "analyst"):
        raise ValueError("Rol 'admin' veya 'analyst' olmalıdır.")

    p_hash, p_salt = _hash_password(password)
    now = datetime.now().isoformat(timespec="seconds")
    try:
        with _connect(db_path) as conn:
            cur = conn.execute(
                "INSERT INTO users (username, display_name, role, password_hash, salt, active, created_at) "
                "VALUES (?, ?, ?, ?, ?, 1, ?)",
                (uname, display_name.strip() or uname, role, p_hash, p_salt, now),
            )
            conn.commit()
            uid = cur.lastrowid
    except sqlite3.IntegrityError as exc:
        raise ValueError(f"'{uname}' kullanıcı adı zaten mevcut.") from exc

    return {"id": uid, "username": uname, "display_name": display_name, "role": role}


def list_users(db_path: str = DEFAULT_DB_PATH) -> list[dict[str, Any]]:
    init_db(db_path)
    with _connect(db_path) as conn:
        rows = conn.execute(
            "SELECT id, username, display_name, role, active, created_at FROM users ORDER BY id ASC"
        ).fetchall()
    return [
        {
            "ID": r["id"],
            "Kullanıcı Adı": r["username"],
            "Ad Soyad": r["display_name"],
            "Rol": ROLE_LABELS.get(r["role"], r["role"]),
            "role_key": r["role"],
            "Durum": "Aktif" if r["active"] else "Pasif",
            "Oluşturulma": r["created_at"],
        }
        for r in rows
    ]


def can_deanonymize(role: str) -> bool:
    """Yalnızca KVKK Yöneticisi (admin) geri çözüm anahtarını açabilir."""
    return role == "admin"


def can_manage_users(role: str) -> bool:
    """Yalnızca KVKK Yöneticisi (admin) kullanıcı ve tam denetim izini yönetebilir."""
    return role == "admin"


def log_audit_event(
    username: str,
    role: str,
    action: str,
    resource_name: str,
    method: str = "-",
    entity_count: int = 0,
    risk_before: int = 0,
    risk_after: int = 0,
    has_article6: bool = False,
    status: str = "SUCCESS",
    details: dict[str, Any] | None = None,
    db_path: str = DEFAULT_DB_PATH,
) -> int:
    """Her anonimleştirme, geri çözüm veya erişim reddi işlemini kalıcı SQLite günlüğüne kaydeder."""
    init_db(db_path)
    ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with _connect(db_path) as conn:
        cur = conn.execute(
            "INSERT INTO audit_logs "
            "(timestamp, username, role, action, resource_name, method, entity_count, "
            "risk_before, risk_after, has_article6, status, details_json) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                ts,
                username,
                role,
                action,
                resource_name,
                method,
                int(entity_count),
                int(risk_before),
                int(risk_after),
                1 if has_article6 else 0,
                status,
                json.dumps(details or {}, ensure_ascii=False),
            ),
        )
        conn.commit()
        return int(cur.lastrowid)


def query_audit_logs(
    limit: int = 200,
    username: str | None = None,
    action: str | None = None,
    db_path: str = DEFAULT_DB_PATH,
) -> list[dict[str, Any]]:
    """Denetim kayıtlarını filtrelenebilir şekilde en yeniden eskiye döndürür."""
    init_db(db_path)
    clauses = []
    params: list[Any] = []
    if username and username != "Tümü":
        clauses.append("username = ?")
        params.append(username)
    if action and action != "Tümü":
        clauses.append("action = ?")
        params.append(action)

    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    params.append(int(limit))
    with _connect(db_path) as conn:
        rows = conn.execute(
            f"SELECT * FROM audit_logs {where} ORDER BY id DESC LIMIT ?",
            params,
        ).fetchall()

    return [
        {
            "ID": r["id"],
            "Tarih": r["timestamp"],
            "Kullanıcı": r["username"],
            "Rol": r["role"],
            "İşlem": r["action"],
            "Kaynak / Belge": r["resource_name"],
            "Yöntem": r["method"],
            "Veri Adedi": r["entity_count"],
            "Önceki Risk": r["risk_before"],
            "Sonraki Risk": r["risk_after"],
            "KVKK Md.6": "Evet" if r["has_article6"] else "Hayır",
            "Durum": r["status"],
        }
        for r in rows
    ]


def get_audit_stats(db_path: str = DEFAULT_DB_PATH) -> dict[str, Any]:
    """Denetim veritabanı genel özet metriklerini hesaplar."""
    init_db(db_path)
    with _connect(db_path) as conn:
        row = conn.execute(
            """
            SELECT
                COUNT(*) AS total_events,
                COALESCE(SUM(entity_count), 0) AS total_entities,
                COALESCE(AVG(risk_before), 0) AS avg_risk_before,
                COALESCE(SUM(has_article6), 0) AS article6_events,
                SUM(CASE WHEN status = 'DENIED' THEN 1 ELSE 0 END) AS denied_events
            FROM audit_logs
            """
        ).fetchone()
    return {
        "total_events": int(row["total_events"] or 0),
        "total_entities": int(row["total_entities"] or 0),
        "avg_risk_before": round(float(row["avg_risk_before"] or 0.0), 1),
        "article6_events": int(row["article6_events"] or 0),
        "denied_events": int(row["denied_events"] or 0),
    }
