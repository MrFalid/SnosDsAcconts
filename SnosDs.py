#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
SnoserDs v1.2.0 - массовый репорт-бот для Discord
by MrFalid

Репозиторий: https://github.com/MrFalid/SnosDsAccounts

Установка:
    pip install aiohttp cryptography

Запуск:
    python SnosDs.py
"""

import asyncio
import base64
import json
import logging
import os
import random
import sqlite3
import sys
import traceback
import uuid
from datetime import datetime

try:
    import aiohttp
except ImportError:
    print("Нет aiohttp. Установите: pip install aiohttp")
    sys.exit(1)

try:
    from cryptography.fernet import Fernet, InvalidToken

    HAS_FERNET = True
except ImportError:
    HAS_FERNET = False

# ---------------------------------------------------------------- константы

VERSION = "1.2.0"
AUTHOR = "MrFalid"
REPO_URL = "https://github.com/MrFalid/SnosDsAccounts"
TAGLINE = "массовый репорт-бот для Discord"

DB_FILE = "snoser_ds.db"
KEY_FILE = "token_key.key"
CONFIG_FILE = "snoser_ds_config.json"
LOG_FILE = "snoser_ds.log"

API = "https://discord.com/api/v10"

DEFAULT_CONFIG = {
    "max_complaints_per_user": 5000,
    "complaints_per_batch": 20,
    "delay_between_batches": 3.0,
    "delay_between_complaints": 1.0,
    "randomize_delays": True,
    "aggression_level": "extreme",
    "use_v1_fallback": True,
    "captcha_api_key": "",
    "auto_clear": True,
}

BANNER = r"""
 ____                  ____
/ ___| _ __   ___  ___|  _ \ ___
\___ \| '_ \ / _ \/ __| | | / __|
 ___) | | | | (_) \__ \ |_| \__ \
|____/|_| |_|\___/|___/____/|___/
"""

SUPER_PROPERTIES = base64.b64encode(
    json.dumps(
        {
            "os": "Windows",
            "browser": "Chrome",
            "device": "",
            "system_locale": "en-US",
            "browser_user_agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
            ),
            "browser_version": "131.0.0.0",
            "os_version": "10",
            "release_channel": "stable",
            "client_build_number": 350000,
        },
        separators=(",", ":"),
    ).encode()
).decode()

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

SCHEMA = {
    "accounts": {
        "user_id": "TEXT",
        "username": "TEXT",
        "token": "TEXT",
        "email": "TEXT",
        "password": "TEXT",
        "verified": "BOOLEAN DEFAULT 0",
        "created_at": "TIMESTAMP",
        "last_used": "TIMESTAMP",
        "status": "TEXT DEFAULT 'active'",
        "complaints_count": "INTEGER DEFAULT 0",
        "banned": "BOOLEAN DEFAULT 0",
    },
    "targets": {
        "user_id": "TEXT",
        "username": "TEXT",
        "global_name": "TEXT",
        "channel_id": "TEXT",
        "guild_id": "TEXT",
        "message_id": "TEXT",
        "mode": "TEXT DEFAULT 'user'",
        "added_at": "TIMESTAMP",
        "complaints_sent": "INTEGER DEFAULT 0",
        "status": "TEXT DEFAULT 'active'",
        "last_attack": "TIMESTAMP",
    },
    "attack_logs": {
        "target_id": "INTEGER",
        "account_id": "INTEGER",
        "reason": "TEXT",
        "message": "TEXT",
        "timestamp": "TIMESTAMP",
        "success": "BOOLEAN DEFAULT 1",
    },
}

TEXTS = [
    "Нарушение правил Discord и Community Guidelines",
    "Систематический спам и навязчивые сообщения",
    "Мошенничество, обман пользователей",
    "Массовая рассылка рекламы в личные сообщения",
    "Фейковый аккаунт, выдача себя за другого",
    "Публикация личных данных без согласия",
    "Распространение вредоносных ссылок",
    "Оскорбления и токсичное поведение",
    "Публичные призывы к насилию",
    "Реклама наркошопов и сторонних сервисов",
]

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s",
    handlers=[
        logging.FileHandler(LOG_FILE, encoding="utf-8"),
        logging.StreamHandler(),
    ],
)
logger = logging.getLogger("snoserds")


class ReportFailed(Exception):
    def __init__(self, status: int, text: str):
        super().__init__(f"HTTP {status}")
        self.status = status
        self.text = text


# ---------------------------------------------------------------- утилиты

def ask(prompt: str, default: str = "") -> str:
    try:
        return input(prompt).strip()
    except (EOFError, KeyboardInterrupt):
        print()
        return default


def ask_int(prompt: str, default: int = 0) -> int:
    try:
        return int(ask(prompt))
    except (TypeError, ValueError):
        return default


def ask_yes(prompt: str) -> bool:
    return ask(prompt).lower() in ("y", "yes", "д", "да")


def parse_login_input(raw: str) -> tuple:
    raw = raw.strip()
    if raw.count(":") >= 2:
        parts = raw.split(":")
        return parts[0].strip(), parts[1].strip(), parts[-1].strip()
    if raw.count(":") == 1:
        email, password = raw.split(":", 1)
        return email.strip(), password.strip(), None
    return raw, "", None


class SnoserDsBot:
    def __init__(self):
        self.active_accounts = []
        self.is_running = False
        self.encryption_key = None
        self.config = dict(DEFAULT_CONFIG)
        self.db_conn = None
        self.session = None

        self.init_database()
        self.init_encryption()
        self.load_config()

    # ------------------------------------------------------------ экран

    def clear(self):
        if not self.config.get("auto_clear", True):
            return
        os.system("cls" if os.name == "nt" else "clear")

    def header(self, title: str = ""):
        self.clear()
        self.db_cursor.execute("SELECT COUNT(*) AS c FROM targets WHERE status = 'destroyed'")
        destroyed = self.db_cursor.fetchone()["c"]
        self.db_cursor.execute("SELECT COALESCE(SUM(complaints_sent), 0) AS c FROM targets")
        total = self.db_cursor.fetchone()["c"]

        print(BANNER)
        print(f"          SnoserDs v{VERSION}  by {AUTHOR}")
        print(
            f" аккаунтов: {len(self.active_accounts)} | целей снесено: {destroyed} | "
            f"жалоб: {total}"
        )
        print("-" * 46)
        if title:
            print(f" {title}\n")

    # ------------------------------------------------------------ база

    def init_database(self):
        self.db_conn = sqlite3.connect(DB_FILE, check_same_thread=False)
        self.db_conn.row_factory = sqlite3.Row
        self.db_cursor = self.db_conn.cursor()

        for table, columns in SCHEMA.items():
            cols_sql = ", ".join(f"{n} {t}" for n, t in columns.items())
            self.db_cursor.execute(
                f"CREATE TABLE IF NOT EXISTS {table} "
                f"(id INTEGER PRIMARY KEY AUTOINCREMENT, {cols_sql})"
            )

        for table in ("accounts", "targets"):
            try:
                self.db_cursor.execute(
                    f"CREATE UNIQUE INDEX IF NOT EXISTS idx_{table}_uid "
                    f"ON {table}(user_id)"
                )
            except sqlite3.OperationalError as e:
                logger.warning(f"Индекс {table}: {e}")

        self.migrate_database()
        self.db_conn.commit()

    def migrate_database(self):
        for table, columns in SCHEMA.items():
            self.db_cursor.execute(f"PRAGMA table_info({table})")
            existing = {row["name"] for row in self.db_cursor.fetchall()}
            for name, ctype in columns.items():
                if name in existing:
                    continue
                try:
                    self.db_cursor.execute(f"ALTER TABLE {table} ADD COLUMN {name} {ctype}")
                except sqlite3.OperationalError as e:
                    logger.warning(f"Миграция {table}.{name}: {e}")
        self.db_conn.commit()

    # ------------------------------------------------------------ шифрование

    def init_encryption(self):
        if not HAS_FERNET:
            return
        if os.path.exists(KEY_FILE):
            with open(KEY_FILE, "rb") as f:
                self.encryption_key = f.read()
        else:
            self.encryption_key = Fernet.generate_key()
            with open(KEY_FILE, "wb") as f:
                f.write(self.encryption_key)

    def encrypt_data(self, data: str) -> str:
        if not data:
            return ""
        if not HAS_FERNET:
            return "b:" + base64.urlsafe_b64encode(data.encode()).decode()
        return "f:" + Fernet(self.encryption_key).encrypt(data.encode()).decode()

    def decrypt_data(self, token: str) -> str:
        if not token:
            return ""
        if token.startswith("b:"):
            return base64.urlsafe_b64decode(token[2:]).decode()
        if token.startswith("f:"):
            token = token[2:]
        fernet = Fernet(self.encryption_key)
        try:
            return fernet.decrypt(token.encode()).decode()
        except (InvalidToken, ValueError):
            return fernet.decrypt(base64.urlsafe_b64decode(token)).decode()

    # ------------------------------------------------------------ конфиг

    def save_config(self):
        try:
            with open(CONFIG_FILE, "w", encoding="utf-8") as f:
                json.dump(self.config, f, ensure_ascii=False, indent=2)
        except OSError as e:
            logger.error(f"Конфиг не сохранён: {e}")

    def load_config(self):
        if not os.path.exists(CONFIG_FILE):
            return
        try:
            with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                loaded = json.load(f)
            for key in DEFAULT_CONFIG:
                if key in loaded and type(loaded[key]) is type(DEFAULT_CONFIG[key]):
                    self.config[key] = loaded[key]
        except (OSError, ValueError) as e:
            logger.warning(f"Конфиг не загружен: {e}")

    # ------------------------------------------------------------ http

    async def ensure_session(self):
        if self.session is None or self.session.closed:
            self.session = aiohttp.ClientSession(
                timeout=aiohttp.ClientTimeout(total=30),
                connector=aiohttp.TCPConnector(limit=32),
            )

    def headers(self, token=None, fingerprint=None) -> dict:
        h = {
            "User-Agent": USER_AGENT,
            "X-Super-Properties": SUPER_PROPERTIES,
            "X-Discord-Locale": "en-US",
            "Origin": "https://discord.com",
            "Referer": "https://discord.com/login",
            "Content-Type": "application/json",
        }
        if token:
            h["Authorization"] = token
        if fingerprint:
            h["X-Fingerprint"] = fingerprint
        return h

    async def api(self, token, method: str, path: str, payload=None, fingerprint=None):
        await self.ensure_session()
        url = path if path.startswith("http") else API + path
        kw = {"headers": self.headers(token, fingerprint)}
        if payload is not None:
            kw["data"] = json.dumps(payload)

        async with self.session.request(method, url, **kw) as r:
            text = await r.text()
            data = None
            if text:
                try:
                    data = json.loads(text)
                except ValueError:
                    data = None
            return r.status, data, text

    # ------------------------------------------------------------ капча

    async def solve_captcha(self, sitekey: str, rqdata: str) -> str:
        key = self.config.get("captcha_api_key", "").strip()
        if not key:
            print("\n[!] Discord требует капчу, а ключа солвера нет.")
            print("    Открой https://discord.com/login в браузере, войди,")
            print("    DevTools -> Application -> Local Storage -> token,")
            print("    и вставь токен через пункт «Вставить токен».")
            return ask("Или вставь решённый hCaptcha-токен (Enter — пропустить): ")

        print("\n[~] Решаю hCaptcha через 2captcha...")
        body = {
            "key": key,
            "method": "hcaptcha",
            "sitekey": sitekey,
            "pageurl": "https://discord.com/login",
            "json": 1,
        }
        if rqdata:
            body["data"] = rqdata

        try:
            status, data, _ = await self.api(None, "POST", "https://2captcha.com/in.php", body)
            if not data or data.get("status") != 1:
                print(f"[!] Солвер: {data}")
                return ""
            task_id = data["request"]

            for _ in range(40):
                await asyncio.sleep(5)
                st, d, _ = await self.api(
                    None, "GET",
                    f"https://2captcha.com/res.php?key={key}&action=get&id={task_id}&json=1",
                )
                if d and d.get("status") == 1:
                    return d["request"]
            print("[!] Солвер не ответил вовремя")
            return ""
        except Exception as e:
            print(f"[!] Солвер упал: {type(e).__name__}")
            return ""

    # ------------------------------------------------------------ вход

    async def login_account(self, email: str, password: str) -> str:
        """Возвращает токен или '' ."""
        fingerprint = str(uuid.uuid4())

        payload = {
            "login": email,
            "password": password,
            "undelete": False,
            "captcha_key": None,
            "login_source": None,
            "gift_code_sku_id": None,
        }

        status, data, text = await self.api(
            None, "POST", "/auth/login", payload, fingerprint
        )
        data = data or {}

        # --- капча ---
        if status == 400 and data.get("captcha_key"):
            sitekey = data.get("captcha_sitekey", "")
            rqdata = data.get("captcha_rqdata")
            rqtoken = data.get("captcha_rqtoken")

            solved = await self.solve_captcha(sitekey, rqdata)
            if not solved:
                return ""

            payload.update(
                {
                    "captcha_key": [solved],
                    "captcha_rqdata": rqdata,
                    "captcha_rqtoken": rqtoken,
                }
            )
            status, data, text = await self.api(
                None, "POST", "/auth/login", payload, fingerprint
            )
            data = data or {}

        if status != 200:
            print(f"[!] Логин отклонён: HTTP {status}")
            print(f"    {text[:200]}")
            return ""

        if data.get("token"):
            return data["token"]

        ticket = data.get("ticket")
        liid = data.get("login_instance_id")

        # --- TOTP 2FA ---
        if data.get("mfa") and data.get("totp"):
            code = ask("Код 2FA (TOTP): ")
            if not code:
                return ""
            status, d, text = await self.api(
                None, "POST", "/auth/mfa/totp",
                {
                    "code": code,
                    "ticket": ticket,
                    "login_instance_id": liid,
                    "gift_code_sku_id": None,
                    "login_source": None,
                },
                fingerprint,
            )
            if status == 200 and d and d.get("token"):
                return d["token"]
            print(f"[!] TOTP не принят: {text[:160]}")
            return ""

        # --- код на почту ---
        if liid and (data.get("mfa") or data.get("login_instance_id")):
            print("[~] Discord требует подтверждение по почте, отправляю код...")
            status, d, text = await self.api(
                None, "POST", "/auth/mfa/email",
                {"ticket": ticket, "login_instance_id": liid},
                fingerprint,
            )
            d = d or {}

            if d.get("token"):
                return d["token"]

            email_token = d.get("email_token")
            if status not in (200, 204):
                print(f"[!] Код не отправлен: HTTP {status} {text[:120]}")
                return ""

            shown = d.get("email")
            if shown:
                print(f"    Код ушёл на {shown}")

            code = ask("Код из письма: ")
            if not code:
                return ""

            status, d, text = await self.api(
                None, "POST", "/auth/mfa/email/verify",
                {
                    "code": code,
                    "ticket": ticket,
                    "email_token": email_token,
                    "login_instance_id": liid,
                },
                fingerprint,
            )
            d = d or {}
            if status == 200 and d.get("token"):
                return d["token"]

            # старый вариант эндпоинта
            status, d, text = await self.api(
                None, "POST", "/auth/verify",
                {"login_instance_id": liid, "code": code},
                fingerprint,
            )
            if status == 200 and d and d.get("token"):
                return d["token"]

            print(f"[!] Код не принят: {text[:160]}")
            return ""

        print(f"[!] Неизвестный ответ логина: {text[:200]}")
        return ""

    async def save_account(self, token: str, email: str = "", password: str = "") -> bool:
        try:
            status, me, _ = await self.api(token, "GET", "/users/@me")
            if status != 200 or not me or "id" not in me:
                print(f"[!] Токен не принят (HTTP {status})")
                return False

            self.db_cursor.execute(
                """
                INSERT INTO accounts (user_id, username, token, email, password,
                                      verified, created_at, last_used, banned)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0)
                ON CONFLICT(user_id) DO UPDATE SET
                    username = excluded.username,
                    token = excluded.token,
                    email = excluded.email,
                    password = excluded.password,
                    verified = excluded.verified,
                    last_used = excluded.last_used,
                    banned = 0
                """,
                (
                    me["id"],
                    me.get("username"),
                    self.encrypt_data(token),
                    email,
                    self.encrypt_data(password),
                    1 if me.get("verified") else 0,
                    datetime.now(),
                    datetime.now(),
                ),
            )
            self.db_conn.commit()

            print(f"[+] Вошёл: {me.get('username')} ({me['id']})")
            if not me.get("verified"):
                print("[!] Почта не подтверждена — жалобы могут не приниматься")
            return True
        except Exception as e:
            print(f"[!] Ошибка сохранения: {type(e).__name__}: {e}")
            return False

    async def add_by_credentials(self) -> bool:
        print("Формат: email:password\n")
        raw = ask("Email:пароль: ")
        if not raw:
            return False

        email, password, token = parse_login_input(raw)
        if token:
            return await self.save_account(token, email, password)

        if not email or not password:
            print("[!] Нужно email:пароль")
            return False

        print()
        token = await self.login_account(email, password)
        if not token:
            return False
        return await self.save_account(token, email, password)

    # ------------------------------------------------------------ аккаунты

    async def load_accounts(self):
        await self.close_clients()

        self.db_cursor.execute(
            "SELECT id, user_id, username, token FROM accounts "
            "WHERE COALESCE(banned, 0) = 0 AND token IS NOT NULL AND token != ''"
        )

        dead = 0
        for row in self.db_cursor.fetchall():
            try:
                token = self.decrypt_data(row["token"])
                status, me, _ = await self.api(token, "GET", "/users/@me")
                if status != 200 or not me:
                    raise RuntimeError(f"HTTP {status}")

                self.active_accounts.append(
                    {
                        "id": row["id"],
                        "user_id": row["user_id"],
                        "username": row["username"],
                        "token": token,
                        "complaints_count": 0,
                        "menus": {},
                    }
                )
            except Exception:
                dead += 1
                self.db_cursor.execute(
                    "UPDATE accounts SET banned = 1 WHERE id = ?", (row["id"],)
                )
        self.db_conn.commit()

        if dead:
            print(f"[!] Сгорело токенов: {dead}")

    async def delete_account(self, acc_id: int):
        self.db_cursor.execute("DELETE FROM accounts WHERE id = ?", (acc_id,))
        self.db_conn.commit()
        for acc in list(self.active_accounts):
            if acc["id"] == acc_id:
                self.active_accounts.remove(acc)

    async def close_clients(self):
        self.active_accounts = []
        if self.session and not self.session.closed:
            await self.session.close()

    def ban_account(self, account):
        self.db_cursor.execute("UPDATE accounts SET banned = 1 WHERE id = ?", (account["id"],))
        self.db_conn.commit()
        if account in self.active_accounts:
            self.active_accounts.remove(account)

    # ------------------------------------------------------------ цель

    async def resolve_target(self, target_input: str):
        if not self.active_accounts:
            return None

        ref = target_input.strip()
        acc = self.active_accounts[0]

        if "/channels/" in ref:
            parts = ref.split("/channels/")[-1].strip("/").split("/")
            if len(parts) < 3:
                print("[!] Ссылка на сообщение неполная")
                return None
            guild_id, channel_id, message_id = parts[0], parts[1], parts[2]

            try:
                status, msg, _ = await self.api(
                    acc["token"], "GET", f"/channels/{channel_id}/messages/{message_id}"
                )
                if status != 200 or not msg:
                    raise RuntimeError(f"HTTP {status}")
                author = msg.get("author") or {}
                return {
                    "mode": "message",
                    "user_id": author.get("id") or f"msg:{message_id}",
                    "username": author.get("username"),
                    "global_name": author.get("global_name"),
                    "channel_id": channel_id,
                    "guild_id": guild_id,
                    "message_id": message_id,
                }
            except Exception:
                print("[~] Сообщение не прочитано, репорт пойдёт по message_id")
                return {
                    "mode": "message",
                    "user_id": f"msg:{message_id}",
                    "username": None,
                    "global_name": None,
                    "channel_id": channel_id,
                    "guild_id": guild_id,
                    "message_id": message_id,
                }

        user_id = ref.split("/")[-1].strip().lstrip("@")
        if not user_id.isdigit():
            print("[!] Нужен числовой ID или ссылка на сообщение")
            return None

        try:
            status, user, _ = await self.api(acc["token"], "GET", f"/users/{user_id}")
            if status != 200 or not user:
                raise RuntimeError(f"HTTP {status}")
            return {
                "mode": "user",
                "user_id": user["id"],
                "username": user.get("username"),
                "global_name": user.get("global_name"),
                "channel_id": None,
                "guild_id": None,
                "message_id": None,
            }
        except Exception:
            return {
                "mode": "user",
                "user_id": user_id,
                "username": None,
                "global_name": None,
                "channel_id": None,
                "guild_id": None,
                "message_id": None,
            }

    # ------------------------------------------------------------ меню отчётов

    async def get_menu(self, account, menu_type: str):
        if menu_type in account["menus"]:
            return account["menus"][menu_type]

        status, menu, _ = await self.api(
            account["token"], "GET", f"/reporting/menu/{menu_type}"
        )
        if status != 200 or not menu or "nodes" not in menu:
            raise RuntimeError(f"меню {menu_type}: HTTP {status}")

        account["menus"][menu_type] = menu
        return menu

    @staticmethod
    def menu_paths(menu) -> list:
        nodes = menu.get("nodes") or {}
        results = []
        seen = set()

        def walk(node_id, path, depth):
            node = nodes.get(str(node_id))
            if not node or depth > 12:
                return
            path = path + [int(node_id)]
            key = tuple(path)
            if key in seen:
                return
            seen.add(key)

            if node.get("report_type"):
                results.append((path, node))

            for child in node.get("children") or []:
                walk(child.get("target_node_id"), path, depth + 1)

            button = node.get("button") or {}
            if button.get("type") == "next" and button.get("target"):
                walk(button["target"], path, depth + 1)

        walk(menu.get("root_node_id"), [], 0)
        return results

    @staticmethod
    def build_elements(nodes) -> dict:
        out = {}
        for node in nodes:
            for el in node.get("elements") or []:
                if not el.get("should_submit_data"):
                    continue
                etype = el.get("type")
                name = el.get("name")
                if not name:
                    continue

                if etype == "checkbox":
                    options = el.get("data") or []
                    if isinstance(options, list) and options:
                        out[name] = random.sample(
                            options, random.randint(1, min(2, len(options)))
                        )
                elif etype == "dropdown":
                    options = (el.get("data") or {}).get("options") or []
                    if options:
                        out[name] = random.choice(options).get("value")
                elif etype == "free_text":
                    out[name] = random.choice(TEXTS)
        return out

    async def report_v3(self, account, target) -> bool:
        menu_type = target["mode"]
        menu = await self.get_menu(account, menu_type)

        paths = self.menu_paths(menu)
        if not paths:
            raise RuntimeError("в меню нет узлов с report_type")

        breadcrumbs, _ = random.choice(paths)
        node_map = {int(k): v for k, v in (menu.get("nodes") or {}).items()}
        path_nodes = [node_map[i] for i in breadcrumbs if i in node_map]

        payload = {
            "version": menu.get("version", "1.0"),
            "variant": menu.get("variant", "1"),
            "name": menu_type,
            "language": menu.get("language") or "en-US",
            "breadcrumbs": breadcrumbs,
            "elements": self.build_elements(path_nodes),
        }

        if menu_type == "user":
            payload["reported_user_id"] = target["user_id"]
        else:
            payload["channel_id"] = target["channel_id"]
            payload["message_id"] = target["message_id"]

        status, data, text = await self.api(
            account["token"], "POST", f"/reporting/{menu_type}", payload
        )
        if status in (200, 201, 204):
            return True

        raise ReportFailed(status, text)

    async def report_v1(self, account, target) -> bool:
        if not self.config["use_v1_fallback"]:
            return False

        if target["mode"] == "message":
            payload = {
                "channel_id": target["channel_id"],
                "message_id": target["message_id"],
                "reason": random.randint(1, 8),
            }
        else:
            payload = {"user_id": target["user_id"], "reason": random.randint(1, 8)}

        status, _, _ = await self.api(account["token"], "POST", "/report", payload)
        return status in (200, 201)

    # ------------------------------------------------------------ атака

    async def destroy_target(self, target_input: str, num_complaints: int) -> bool:
        if not self.active_accounts:
            print("[!] Нет активных аккаунтов")
            return False

        target = await self.resolve_target(target_input)
        if not target:
            return False

        self.db_cursor.execute(
            """
            INSERT INTO targets (user_id, username, global_name, channel_id, guild_id,
                                 message_id, mode, last_attack)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(user_id) DO UPDATE SET
                username = excluded.username,
                global_name = excluded.global_name,
                channel_id = excluded.channel_id,
                guild_id = excluded.guild_id,
                message_id = excluded.message_id,
                mode = excluded.mode,
                last_attack = excluded.last_attack
            """,
            (
                target["user_id"], target["username"], target["global_name"],
                target["channel_id"], target["guild_id"], target["message_id"],
                target["mode"], datetime.now(),
            ),
        )
        self.db_conn.commit()

        self.db_cursor.execute(
            "SELECT id FROM targets WHERE user_id = ?", (target["user_id"],)
        )
        target_db_id = self.db_cursor.fetchone()["id"]

        print(
            f"\nЦель: {target['global_name'] or target['username'] or '-'} "
            f"({target['user_id']}) | режим: {target['mode']} | план: {num_complaints}\n"
        )

        self.is_running = True
        started = datetime.now()
        total_sent = 0

        try:
            while total_sent < num_complaints and self.is_running:
                batch = min(self.config["complaints_per_batch"], num_complaints - total_sent)
                sent = await self.send_batch(target, batch, target_db_id)
                total_sent += sent

                elapsed = (datetime.now() - started).total_seconds()
                speed = total_sent / elapsed if elapsed > 0 else 0
                print(
                    f"\r {total_sent}/{num_complaints} "
                    f"({total_sent / num_complaints * 100:.0f}%) | {speed:.2f}/с",
                    end="",
                    flush=True,
                )

                if sent == 0:
                    print("\n[!] Пачка не прошла, пауза 10 сек")
                    await asyncio.sleep(10)

                if total_sent < num_complaints:
                    delay = self.config["delay_between_batches"]
                    if self.config["randomize_delays"]:
                        delay = random.uniform(delay * 0.5, delay * 1.5)
                    await asyncio.sleep(delay)
        except KeyboardInterrupt:
            print("\n[!] Прервано")
        finally:
            self.is_running = False

        self.db_cursor.execute(
            """
            UPDATE targets SET complaints_sent = COALESCE(complaints_sent, 0) + ?,
                               status = 'destroyed', last_attack = ?
            WHERE id = ?
            """,
            (total_sent, datetime.now(), target_db_id),
        )
        self.db_conn.commit()

        print(f"\n[+] Отправлено: {total_sent}")
        return total_sent > 0

    async def send_batch(self, target, batch_size: int, target_db_id: int) -> int:
        sent = 0

        for _ in range(batch_size):
            if not self.is_running or not self.active_accounts:
                break

            account = random.choice(self.active_accounts)
            ok = await self.report_once(account, target, target_db_id)

            if not ok and len(self.active_accounts) > 1:
                others = [a for a in self.active_accounts if a is not account]
                ok = await self.report_once(random.choice(others), target, target_db_id)

            if ok:
                sent += 1

            delay = self.config["delay_between_complaints"]
            if self.config["randomize_delays"]:
                delay = random.uniform(delay * 0.5, delay * 1.5)
            await asyncio.sleep(delay)

        return sent

    async def report_once(self, account, target, target_db_id: int) -> bool:
        for attempt in (1, 2):
            try:
                ok = await self.report_v3(account, target)
            except ReportFailed as e:
                if e.status == 429:
                    wait = 5
                    try:
                        wait = int(float(json.loads(e.text).get("retry_after", 5)))
                    except Exception:
                        pass
                    await asyncio.sleep(min(wait, 300))
                    continue
                if e.status == 401:
                    self.ban_account(account)
                    return False
                if e.status in (400, 403):
                    account["menus"].clear()
                    return await self.report_v1(account, target)
                return False
            except Exception:
                account["menus"].clear()
                if attempt == 2:
                    return await self.report_v1(account, target)
                continue

            if ok:
                account["complaints_count"] += 1
                self.db_cursor.execute(
                    "UPDATE accounts SET complaints_count = COALESCE(complaints_count, 0) + 1, "
                    "last_used = ? WHERE id = ?",
                    (datetime.now(), account["id"]),
                )
                self.db_cursor.execute(
                    "INSERT INTO attack_logs (target_id, account_id, reason, message) "
                    "VALUES (?, ?, ?, ?)",
                    (target_db_id, account["id"], target["mode"], random.choice(TEXTS)),
                )
                self.db_conn.commit()
                return True

        return False

    # ------------------------------------------------------------ меню

    async def interactive_menu(self):
        await self.load_accounts()

        while True:
            self.header()
            print(" [1] Снести цель   [2] Аккаунты   [3] Цели")
            print(" [4] Настройки     [5] Статистика [6] Авторы  [0] Выход")

            choice = ask("\n > ")

            if choice == "1":
                await self.destroy_target_menu()
            elif choice == "2":
                await self.account_menu()
            elif choice == "3":
                self.show_targets()
            elif choice == "4":
                await self.settings_menu()
            elif choice == "5":
                self.show_statistics()
            elif choice == "6":
                self.show_authors()
            elif choice == "0":
                break

        await self.close_clients()
        if self.db_conn:
            self.db_conn.close()

    def show_authors(self):
        self.header("АВТОРЫ")
        print(f" Автор:  by {AUTHOR}")
        print(f" GitHub: {REPO_URL}")
        print(f" Версия: {VERSION}")
        print(f"\n Вся благодарность — {AUTHOR}.")
        ask("\n Enter — назад ")

    async def destroy_target_menu(self):
        self.header("СНОС ЦЕЛИ")

        if not self.active_accounts:
            print("[!] Сначала добавь аккаунты (пункт 2)")
            ask("\n Enter — назад ")
            return

        target = ask(" ID пользователя или ссылка на сообщение: ")
        if not target:
            return

        print("\n 1) 100-500   2) 500-2000   3) 2000-5000   4) своё")
        power = ask(" Мощность: ")

        if power == "1":
            n = random.randint(100, 500)
        elif power == "2":
            n = random.randint(500, 2000)
        elif power == "3":
            n = random.randint(2000, 5000)
        elif power == "4":
            n = max(1, min(ask_int(" Количество: ", 100), 50000))
        else:
            return

        if not ask_yes(f"\n Отправить {n} жалоб? (y/n): "):
            return

        await self.destroy_target(target, n)
        ask("\n Enter — в меню ")

    async def account_menu(self):
        while True:
            self.header("АККАУНТЫ")

            self.db_cursor.execute(
                "SELECT id, username, user_id, complaints_count, banned "
                "FROM accounts ORDER BY last_used DESC"
            )
            rows = self.db_cursor.fetchall()

            if not rows:
                print(" пусто")
            for row in rows:
                state = "BAN" if row["banned"] else "ok"
                print(
                    f" {row['id']}. {row['username']} ({row['user_id']}) "
                    f"[{state}] {row['complaints_count'] or 0} жалоб"
                )

            print("\n [1] Войти по почте  [2] Вставить токен")
            print(" [3] Перезагрузить    [4] Удалить        [0] Назад")

            choice = ask("\n > ")

            if choice == "1":
                self.header("ВХОД В АККАУНТ")
                await self.add_by_credentials()
                await self.load_accounts()
                ask("\n Enter — назад ")
            elif choice == "2":
                self.header("ДОБАВЛЕНИЕ ПО ТОКЕНУ")
                raw = ask(" Токен (или email:pass:token): ")
                if raw:
                    email, password, token = parse_login_input(raw)
                    if token:
                        await self.save_account(token, email, password)
                    else:
                        print("[!] Токен не распознан")
                    await self.load_accounts()
                ask("\n Enter — назад ")
            elif choice == "3":
                await self.load_accounts()
            elif choice == "4":
                acc_id = ask_int(" ID аккаунта: ", 0)
                if acc_id and ask_yes(" Удалить? (y/n): "):
                    await self.delete_account(acc_id)
            elif choice == "0":
                break

    def show_targets(self):
        self.header("ЦЕЛИ")
        self.db_cursor.execute(
            "SELECT username, user_id, mode, complaints_sent, last_attack "
            "FROM targets ORDER BY last_attack DESC LIMIT 25"
        )
        rows = self.db_cursor.fetchall()

        if not rows:
            print(" пусто")
        for row in rows:
            print(
                f" @{row['username'] or '-'} | {row['user_id']} | {row['mode']} | "
                f"{row['complaints_sent'] or 0} | {row['last_attack'] or '-'}"
            )
        ask("\n Enter — назад ")

    def show_statistics(self):
        self.header("СТАТИСТИКА")

        self.db_cursor.execute(
            "SELECT reason, COUNT(*) AS c FROM attack_logs GROUP BY reason ORDER BY c DESC"
        )
        rows = self.db_cursor.fetchall()

        if not rows:
            print(" жалоб не было")
        for row in rows:
            print(f" {row['reason']}: {row['c']}")

        self.db_cursor.execute(
            "SELECT username, complaints_count FROM accounts "
            "ORDER BY complaints_count DESC LIMIT 10"
        )
        print("\n топ аккаунтов:")
        for row in self.db_cursor.fetchall():
            print(f" {row['username']}: {row['complaints_count'] or 0}")
        ask("\n Enter — назад ")

    async def settings_menu(self):
        keys = [
            ("max_complaints_per_user", "Макс жалоб на цель"),
            ("complaints_per_batch", "Жалоб в пачке"),
            ("delay_between_batches", "Пауза между пачками"),
            ("delay_between_complaints", "Пауза между жалобами"),
            ("randomize_delays", "Случайные задержки"),
            ("use_v1_fallback", "Фолбэк на V1 /report"),
            ("auto_clear", "Чистить экран"),
            ("captcha_api_key", "Ключ 2captcha"),
        ]

        while True:
            self.header("НАСТРОЙКИ")
            for i, (key, title) in enumerate(keys, 1):
                value = self.config[key]
                if isinstance(value, bool):
                    value = "вкл" if value else "выкл"
                elif key == "captcha_api_key" and value:
                    value = value[:6] + "..." + value[-4:]
                elif value == "":
                    value = "—"
                print(f" {i}. {title}: {value}")

            print("\n [1] Изменить  [2] Сохранить  [0] Назад")
            choice = ask("\n > ")

            if choice == "1":
                num = ask_int(" Номер: ", 0)
                if not 1 <= num <= len(keys):
                    continue
                key = keys[num - 1][0]
                if isinstance(self.config[key], bool):
                    self.config[key] = not self.config[key]
                elif isinstance(self.config[key], float):
                    try:
                        self.config[key] = float(ask(" Значение: "))
                    except ValueError:
                        pass
                elif isinstance(self.config[key], int):
                    try:
                        self.config[key] = int(ask(" Значение: "))
                    except ValueError:
                        pass
                else:
                    self.config[key] = ask(" Значение: ")
            elif choice == "2":
                self.save_config()
            elif choice == "0":
                break


async def main():
    print(BANNER)
    print(f"          SnoserDs v{VERSION}  by {AUTHOR}")
    print(f"          {TAGLINE}")
    print(f"          {REPO_URL}")
    print("=" * 58)

    bot = SnoserDsBot()
    await bot.interactive_menu()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\nВыход")
