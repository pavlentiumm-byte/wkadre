"""Private, dependency-free Wkadre pilot. Run from repository via python3 -m server.app."""
from __future__ import annotations

import hashlib
import hmac
import html
import json
import mimetypes
import os
import re
import secrets
import sqlite3
import time
from datetime import date
from http import cookies
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from server import profiles

ROOT = Path(__file__).resolve().parents[1]
ROLES = ("Модель", "Фотограф", "Визажист", "Стилист", "Видеограф", "Агентство", "Бренд", "Другое")
FORMATS = {"tfp": "TFP", "paid": "Оплата", "discuss": "Обсуждается"}
STATES = {"pending": "На согласовании", "confirmed": "Подтверждена", "cancelled": "Отменена", "completed": "Завершена"}
FIELDS = {"title": 100, "concept": 2000, "date": 10, "time": 5, "city": 100, "location": 250,
          "role": 100, "amount": 20, "currency": 3, "format": 12, "duration": 4,
          "requirements": 2000, "comment": 2000}
LABELS = {"title": "Название", "concept": "Идея", "date": "Дата", "time": "Время", "city": "Город",
          "location": "Место", "role": "Роль участника", "format": "Формат", "amount": "Бюджет",
          "currency": "Валюта", "duration": "Длительность, мин.", "requirements": "Требования",
          "comment": "Комментарий"}
MAX_BODY = 24_000
SESSION_TTL = 7 * 86400
STATIC = {p.name for p in ROOT.iterdir() if p.is_file() and p.suffix in (".js", ".css")} | {"index.html"}
SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
 id INTEGER PRIMARY KEY, username TEXT UNIQUE NOT NULL, password TEXT NOT NULL, name TEXT NOT NULL,
 role TEXT NOT NULL, city TEXT NOT NULL DEFAULT '', specialties TEXT NOT NULL DEFAULT '',
 bio TEXT NOT NULL DEFAULT '', tfp INTEGER NOT NULL DEFAULT 0, rate INTEGER,
 created_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS sessions (
 token_hash TEXT PRIMARY KEY, user_id INTEGER REFERENCES users(id) ON DELETE CASCADE,
 csrf TEXT NOT NULL, expires INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS login_attempts (
 key TEXT PRIMARY KEY, count INTEGER NOT NULL, until INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS shoots (
 id INTEGER PRIMARY KEY, organizer INTEGER NOT NULL REFERENCES users(id),
 recipient INTEGER NOT NULL REFERENCES users(id), terms TEXT NOT NULL, status TEXT NOT NULL,
 revision INTEGER NOT NULL DEFAULT 1, updated_at INTEGER NOT NULL, CHECK(organizer != recipient)
);
CREATE INDEX IF NOT EXISTS shoots_recipient ON shoots(recipient);
CREATE INDEX IF NOT EXISTS shoots_organizer ON shoots(organizer);
CREATE TABLE IF NOT EXISTS history (
 id INTEGER PRIMARY KEY, shoot_id INTEGER NOT NULL REFERENCES shoots(id), actor INTEGER NOT NULL REFERENCES users(id),
 action TEXT NOT NULL, revision INTEGER NOT NULL, note TEXT NOT NULL DEFAULT '', details TEXT NOT NULL DEFAULT '{}', at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS messages (
 id INTEGER PRIMARY KEY, shoot_id INTEGER NOT NULL REFERENCES shoots(id), sender INTEGER NOT NULL REFERENCES users(id),
 body TEXT NOT NULL, at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS favorites (
 owner INTEGER NOT NULL REFERENCES users(id), person INTEGER NOT NULL REFERENCES users(id),
 PRIMARY KEY(owner, person)
);
"""

def esc(value):
    return html.escape(str(value if value is not None else ""), quote=True)

def password_hash(password):
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1)
    return salt.hex() + ":" + digest.hex()

def password_verify(password, stored):
    salt, digest = stored.split(":", 1)
    actual = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=2**14, r=8, p=1)
    return hmac.compare_digest(actual.hex(), digest)

def token_hash(token):
    return hashlib.sha256(token.encode()).hexdigest()

def validate_terms(form):
    terms = {}
    for field, limit in FIELDS.items():
        value = form.get(field, "").strip()
        if len(value) > limit:
            raise ValueError(f"{LABELS[field]}: слишком длинное значение.")
        terms[field] = value
    for field in ("title", "concept", "date", "time", "city", "location", "role"):
        if not terms[field]:
            raise ValueError(f"Заполни поле «{LABELS[field]}».")
    try:
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", terms["date"]) or not 1900 <= date.fromisoformat(terms["date"]).year <= 2100:
            raise ValueError()
    except ValueError:
        raise ValueError("Укажи корректную дату.") from None
    if not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", terms["time"]):
        raise ValueError("Укажи корректное время.")
    if not terms["duration"].isdigit() or not 15 <= int(terms["duration"]) <= 1440:
        raise ValueError("Длительность должна быть от 15 до 1440 минут.")
    if terms["format"] not in FORMATS or terms["currency"] not in ("RUB", "USD", "EUR"):
        raise ValueError("Укажи формат сотрудничества и валюту.")
    if terms["format"] == "paid":
        if not re.fullmatch(r"\d{1,9}(\.\d{1,2})?", terms["amount"]) or float(terms["amount"]) <= 0:
            raise ValueError("Введи положительную сумму.")
    else:
        terms["amount"] = ""
    return terms


def connect(path):
    db = sqlite3.connect(path, timeout=10)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys = ON")
    return db

def init_db(path):
    path.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    with connect(path) as db:
        db.execute("PRAGMA journal_mode = WAL")
        db.executescript(SCHEMA)
        db.executescript(profiles.SCHEMA)
    path.chmod(0o600)

class Problem(Exception):
    def __init__(self, status, message):
        self.status, self.message = status, message

def require_user(user):
    if user is None:
        raise Problem(401, "Сначала войди в аккаунт.")

def field(name, label, value="", kind="text", required=False, limit=None):
    req = " required" if required else ""
    maximum = f' maxlength="{limit}"' if limit else ""
    if kind == "textarea":
        control = f'<textarea name="{esc(name)}"{req}{maximum}>{esc(value)}</textarea>'
    else:
        control = f'<input name="{esc(name)}" type="{esc(kind)}" value="{esc(value)}"{req}{maximum}>'
    return f'<label class="form-label">{esc(label)}{control}</label>'

def select(name, label, options, value=""):
    return '<label class="form-label">'+esc(label)+f'<select name="{esc(name)}">'+"".join(
        f'<option value="{esc(k)}"'+(" selected" if str(k)==str(value) else "")+f'>{esc(v)}</option>' for k,v in options
    )+'</select></label>'

class Handler(BaseHTTPRequestHandler):
    server_version = "WKadrePilot"
    def log_message(self, fmt, *args):
        # Do not log account names, requests, or user content.
        pass

    def send_content(self, status, content, mime="text/html; charset=utf-8", headers=()):
        body = content.encode() if isinstance(content, str) else content
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "same-origin")
        if not self.path.startswith("/demo/"):
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Content-Security-Policy", "default-src 'self'; style-src 'self'; img-src 'self'; script-src 'none'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'")
        self.send_header("Cache-Control", "no-store")
        for key, value in headers:
            self.send_header(key, value)
        if getattr(self, "new_cookie", None):
            self.send_header("Set-Cookie", self.new_cookie)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def redirect(self, path):
        self.send_content(303, "", headers=[("Location", path)])

    def init_request(self):
        self.new_cookie = None
        self.user = None
        self.csrf = ""
        self.session = None
        raw = cookies.SimpleCookie()
        try:
            raw.load(self.headers.get("Cookie", ""))
        except cookies.CookieError:
            pass
        morsel = raw.get("wk_session")
        now = int(time.time())
        if morsel and re.fullmatch(r"[a-zA-Z0-9_-]{43}", morsel.value):
            digest = token_hash(morsel.value)
            self.session = self.db.execute("SELECT * FROM sessions WHERE token_hash = ? AND expires > ?", (digest, now)).fetchone()
        if self.session is None:
            self.rotate_session(None)
        else:
            self.csrf = self.session["csrf"]
            if self.session["user_id"] is not None:
                self.user = self.db.execute("SELECT id,username,name,role,city,specialties,bio,tfp,rate FROM users WHERE id=?", (self.session["user_id"],)).fetchone()

    def rotate_session(self, user_id):
        if self.session is not None:
            self.db.execute("DELETE FROM sessions WHERE token_hash=?", (self.session["token_hash"],))
        self.db.execute("DELETE FROM sessions WHERE expires <= ?", (int(time.time()),))
        token, csrf = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
        self.db.execute("INSERT INTO sessions VALUES (?,?,?,?)", (token_hash(token), user_id, csrf, int(time.time()) + SESSION_TTL))
        self.db.commit()
        self.csrf = csrf
        self.new_cookie = f"wk_session={token}; Path=/; HttpOnly; SameSite=Strict; Max-Age={SESSION_TTL}" + ("; Secure" if self.server.secure_cookie else "")

    def form(self, action, content, button="Сохранить"):
        return f'<form class="pilot-form" action="{esc(action)}" method="post"><input type="hidden" name="csrf" value="{esc(self.csrf)}">{content}<button class="primary" type="submit">{esc(button)}</button></form>'

    def page(self, title, body, status=200):
        user = self.user
        nav = [("/", "◉", "Каталог"), ("/shoots", "◇", "Мои съемки"), ("/calendar", "▦", "Календарь"),
               ("/favorites", "♡", "Избранное"), ("/profile", "○", "Профиль")] if user else [("/", "◉", "Главная"), ("/login", "○", "Вход")]
        links = "".join(f'<a href="{href}"><span aria-hidden="true">{icon}</span>{label}</a>' for href,icon,label in nav)
        header = self.form("/logout", "", "Выйти") if user else '<a href="/login">Войти</a>'
        identity = f'<span>{esc(user["name"])}</span>' if user else ""
        self.send_content(status, f'''<!doctype html><html lang="ru"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{esc(title)} - ВКадре</title><link rel="stylesheet" href="/styles.css"><link rel="stylesheet" href="/pilot.css"></head><body>
<aside><a class="logo" href="/">◉ ВКадре</a><div class="city">Творческое сообщество · 18+</div><div class="nav-title">РАБОЧИЙ ПИЛОТ</div><nav aria-label="Главное меню">{links}</nav><div class="side-note">✧<br>Создавай вместе.<small><a href="/demo/">Открыть исходный локальный демо-сайт</a></small></div></aside>
<main><header><div><a class="mobile-logo" href="/">ВКадре</a><span> / {esc(title)}</span></div><div class="pilot-header">{identity}{header}</div></header>
<div class="pilot-warning">Закрытый тестовый режим. Используй вымышленные профили и условия, не вводи реальные персональные данные. <a href="/demo/">Демоверсия</a></div>
<section class="intro"><span class="eyebrow">ВКАДРЕ / РАБОЧИЙ ПИЛОТ</span><h1>{esc(title)}</h1></section>
{body}<footer><span>◉ Хорошие кадры начинаются с хороших знакомств.</span><span>Создавай вместе ↗</span></footer></main></body></html>''')

    def safe_static(self, path):
        if path in ("/styles.css", "/pilot.css"):
            target = ROOT / ("server/pilot.css" if path == "/pilot.css" else "styles.css")
        elif path == "/demo/":
            target = ROOT / "index.html"
        elif path.startswith("/demo/"):
            rel = path[len("/demo/"):]
            if rel in STATIC or (rel.startswith("assets/") and re.fullmatch(r"assets/[a-zA-Z0-9_.\-/]+", rel)):
                target = (ROOT / rel).resolve()
                if not target.is_relative_to(ROOT) or (rel.startswith("assets/") and not target.is_relative_to(ROOT / "assets")):
                    return False
            else:
                return False
        else:
            return False
        if not target.is_file():
            return False
        mime = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
        self.send_content(200, target.read_bytes(), mime)
        return True

    def do_GET(self):
        self.new_cookie = None
        path = urlsplit(self.path).path
        if self.safe_static(path):
            return
        self.handle_request(False)

    def do_POST(self):
        self.handle_request(True)

    def handle_request(self, post):
        path = urlsplit(self.path).path
        self.new_cookie = None
        self.db = connect(self.server.db_path)
        try:
            self.init_request()
            if post:
                content_type=self.headers.get("Content-Type", "")
                multipart=content_type.split(";")[0]=="multipart/form-data" and bool(re.fullmatch(r"/portfolio/[0-9]{1,18}/upload",path))
                if not multipart and content_type.split(";")[0] != "application/x-www-form-urlencoded":
                    raise Problem(415, "Неподдерживаемый тип данных.")
                try:
                    size = int(self.headers.get("Content-Length", "0"))
                except ValueError:
                    raise Problem(400, "Некорректный запрос.") from None
                if not 0 < size <= (profiles.MAX_UPLOAD + 16_384 if multipart else MAX_BODY):
                    raise Problem(413, "Слишком большой запрос.")
                try:
                    if multipart:
                        data, upload = profiles.parse_upload(content_type,self.rfile.read(size))
                        data["photo"]=upload
                    else:
                        data = {k:v[-1] for k,v in parse_qs(self.rfile.read(size).decode("utf-8"), keep_blank_values=True, max_num_fields=40).items()}
                except (ValueError, UnicodeError):
                    raise Problem(400, "Некорректная форма.") from None
                if not hmac.compare_digest(data.pop("csrf", "").encode(), self.csrf.encode()):
                    raise Problem(403, "Форма устарела. Обнови страницу.")
                self.post(path, data)
            else:
                self.get(path, {k:v[-1] for k,v in parse_qs(urlsplit(self.path).query, max_num_fields=20).items()})
        except (Problem, ValueError) as err:
            self.db.rollback()
            self.page("Не удалось выполнить действие", f'<div class="pilot-panel"><p role="alert">{esc(err.message if isinstance(err, Problem) else str(err))}</p><a class="pilot-secondary" href="/">В каталог</a> <a class="pilot-secondary" href="/shoots">Мои съемки</a></div>', err.status if isinstance(err, Problem) else 400)
        except (sqlite3.Error, OSError):
            self.db.rollback()
            self.page("Временная ошибка", '<p role="alert">Попробуй еще раз. Изменения не сохранены.</p>', 503)
        finally:
            self.db.close()

    def get(self, path, query):
        if path == "/login" or (path == "/" and self.user is None):
            if self.user:
                self.redirect("/")
                return
            self.page("Творчество начинается здесь", '<div class="pilot-auth"><section class="pilot-panel"><h2>Вход</h2>'+self.form("/login",field("username","Логин",required=True,limit=32)+field("password","Пароль",kind="password",required=True,limit=128),"Войти")+'</section><section class="pilot-panel"><h2>Новый тестовый аккаунт</h2><p>Логин латиницей, пароль от 10 символов. Настоящие данные не нужны.</p>'+self.form("/register",field("username","Логин",required=True,limit=32)+field("name","Псевдоним",required=True,limit=80)+select("role","Профессия",[(r,r) for r in ROLES])+field("password","Пароль",kind="password",required=True,limit=128),"Создать аккаунт")+'</section></div>')
            return
        require_user(self.user)
        if self.professional_get(path):
            return
        if path in ("/", "/favorites"):
            q = query.get("q","")[:100].casefold()
            role, city, tfp = query.get("role",""), query.get("city","")[:100].casefold(), query.get("tfp","")
            rows = self.db.execute("SELECT id,username,name,role,city,specialties,bio,tfp,rate FROM users WHERE id != ? ORDER BY id DESC LIMIT 500", (self.user["id"],)).fetchall()
            max_rate=profiles.optional_int(query.get("max_rate",""),"Цена",0,999999999)
            min_height=profiles.optional_int(query.get("min_height",""),"Рост",100,230) if role=="Модель" else None
            max_turnaround=profiles.optional_int(query.get("max_turnaround",""),"Срок обработки",1,180) if role in ("Фотограф","Видеограф") else None
            favorite_ids = {row[0] for row in self.db.execute("SELECT person FROM favorites WHERE owner=?", (self.user["id"],))}
            cards = []
            for p in rows:
                if path == "/favorites" and p["id"] not in favorite_ids:
                    continue
                if q and q not in " ".join(str(p[k] or "") for k in ("username","name","role","city","specialties","bio")).casefold():
                    continue
                if role and p["role"] != role or city and city not in p["city"].casefold() or tfp and not p["tfp"]:
                    continue
                details=profiles.get_details(self.db,p["id"],p["role"])
                if max_rate is not None and (p["rate"] is None or p["rate"]>max_rate):
                    continue
                if min_height is not None and (not details.get("height") or int(details["height"])<min_height):
                    continue
                if max_turnaround is not None and (not details.get("turnaround") or int(details["turnaround"])>max_turnaround):
                    continue
                rate = f'от {p["rate"]} ₽/час' if p["rate"] is not None else "Цена обсуждается"
                cover=self.db.execute("SELECT i.id FROM portfolio_images i JOIN portfolio_projects p ON p.id=i.project_id WHERE p.user_id=? ORDER BY i.id LIMIT 1",(p["id"],)).fetchone()
                portrait=f'<img class="pilot-cover" src="/portfolio/images/{cover["id"]}" alt="Работа из портфолио">' if cover else f'<div class="pilot-avatar" aria-hidden="true">{esc(p["name"][:1].upper())}</div>'
                extra=f' · {esc(details["height"])} см' if details.get("height") else ''
                cards.append(f'<article class="card pilot-person">{portrait}<div class="card-info"><a class="person-name" href="/people/{p["id"]}">{esc(p["name"])}</a><p class="location">{esc(p["role"])} · {esc(p["city"] or "Город не указан")}{extra}</p><p>{esc(p["specialties"] or "Специализация не указана")}</p><p>{esc(rate)}'+(' · TFP' if p["tfp"] else '')+f'</p><a class="primary" href="/people/{p["id"]}">Открыть профиль</a></div></article>')
            role_filter=field("min_height","Рост от, см",query.get("min_height",""),limit=3) if role=="Модель" else field("max_turnaround","Срок обработки до, дней",query.get("max_turnaround",""),limit=3) if role in ("Фотограф","Видеограф") else ""
            search = '<form class="pilot-filters" method="get">'+field("q","Поиск",query.get("q",""),limit=100)+select("role","Профессия",[("","Все")]+[(r,r) for r in ROLES],role)+field("city","Город",query.get("city",""),limit=100)+field("max_rate","Цена до, ₽/час",query.get("max_rate",""),limit=9)+role_filter+f'<label><input type="checkbox" name="tfp" value="1"{" checked" if tfp else ""}> TFP</label><button class="primary">Найти</button></form>'
            self.page("Избранное" if path=="/favorites" else "Найди свою команду", search+f'<p class="results">Найдено: {len(cards)}</p><div class="grid">'+("".join(cards) or '<p class="empty">Пока нет подходящих профилей.</p>')+'</div>')
            return
        if path == "/profile":
            u=self.user
            profile = field("name","Псевдоним",u["name"],required=True,limit=80)+select("role","Профессия",[(r,r) for r in ROLES],u["role"])+field("city","Город",u["city"],limit=100)+field("specialties","Жанры и специализация",u["specialties"],limit=200)+field("bio","О себе",u["bio"],"textarea",limit=2000)+field("rate","Стоимость в ₽/час",u["rate"] if u["rate"] is not None else "",limit=9)+f'<label><input type="checkbox" name="tfp" value="1"{" checked" if u["tfp"] else ""}> Готовность к TFP</label>'
            details=profiles.get_details(self.db,u["id"],u["role"])
            detail_form=''.join(field("detail_"+k,label,details.get(k,""),limit=limit) for k,(label,limit,bounds) in profiles.fields_for(u["role"]).items())
            self.page("Мой профиль",'<div class="pilot-panel">'+self.form("/profile",profile)+'</div><div class="pilot-panel"><h2>Профессиональные параметры</h2><p>Поля зависят от профессии; если меняешь профессию, сначала сохрани основной профиль.</p>'+self.form("/profile/details",detail_form)+'</div><div class="pilot-panel"><a class="primary" href="/services">Услуги и цены</a> <a class="primary" href="/portfolio">Портфолио и снепы</a></div>')
            return
        if match := re.fullmatch(r"/people/([0-9]{1,18})", path):
            p = self.db.execute("SELECT id,username,name,role,city,specialties,bio,tfp,rate FROM users WHERE id=?", (int(match[1]),)).fetchone()
            if not p:
                raise Problem(404, "Профиль не найден.")
            if p["id"] == self.user["id"]:
                self.redirect("/profile")
                return
            fav=self.db.execute("SELECT 1 FROM favorites WHERE owner=? AND person=?", (self.user["id"],p["id"])).fetchone()
            self.page(p["name"],f'<div class="pilot-panel"><p>{esc(p["role"])} · {esc(p["city"])}</p><p>{esc(p["specialties"])}</p><p class="pilot-text">{esc(p["bio"])}</p><p>Стоимость: {esc(p["rate"] if p["rate"] is not None else "обсуждается")}{" ₽/час" if p["rate"] is not None else ""}{" · TFP" if p["tfp"] else ""}</p><a class="primary" href="/people/{p["id"]}/invite">Предложить съемку</a>'+self.form(f'/people/{p["id"]}/favorite',"","Убрать из избранного" if fav else "В избранное")+'</div>'+self.professional_show(p))
            return
        if match := re.fullmatch(r"/people/([0-9]{1,18})/invite", path):
            p=self.db.execute("SELECT id,name,role,city FROM users WHERE id=? AND id!=?",(int(match[1]),self.user["id"])).fetchone()
            if not p:
                raise Problem(404,"Профиль не найден.")
            self.page("Предложить съемку",'<div class="pilot-panel"><p>Получатель: '+esc(p["name"])+'</p>'+self.form(f'/people/{p["id"]}/invite',self.terms_form({"role":p["role"],"city":p["city"],"duration":"60","currency":"RUB","format":"discuss"}),"Отправить предложение")+'</div>')
            return
        if path in ("/shoots","/calendar"):
            rows=self.db.execute("SELECT s.*, a.name organizer_name, b.name recipient_name FROM shoots s JOIN users a ON a.id=s.organizer JOIN users b ON b.id=s.recipient WHERE organizer=? OR recipient=? ORDER BY updated_at DESC,id DESC",(self.user["id"],self.user["id"])).fetchall()
            if path=="/calendar":
                rows=sorted((r for r in rows if r["status"] in ("confirmed","completed")),key=lambda r:(json.loads(r["terms"])["date"],json.loads(r["terms"])["time"]))
            cards=[]
            for row in rows:
                t=json.loads(row["terms"])
                cards.append(f'<article class="pilot-panel"><span class="tag">{esc(STATES[row["status"]])}</span><h2><a href="/shoots/{row["id"]}">{esc(t["title"])}</a></h2><p>{esc(t["date"])} · {esc(t["time"])} · {esc(t["city"])}</p><p>{esc(row["organizer_name"])} ↔ {esc(row["recipient_name"])}</p><a class="pilot-secondary" href="/shoots/{row["id"]}">Открыть карточку</a></article>')
            self.page("Календарь съемок" if path=="/calendar" else "Мои съемки",'<p class="pilot-muted">Карточки хранятся на сервере. Обнови страницу, чтобы увидеть изменения другого участника.</p><div class="pilot-list">'+("".join(cards) or '<p class="empty">Пока нет съемок.</p>')+'</div>')
            return
        if match:=re.fullmatch(r"/shoots/([0-9]{1,18})(/edit)?",path):
            s=self.shoot(int(match[1]))
            if match[2]:
                if s["organizer"] != self.user["id"] or s["status"] not in ("pending","confirmed"):
                    raise Problem(403,"Нельзя изменять условия этой съемки.")
                self.page("Изменить условия",'<div class="pilot-panel">'+self.form(f'/shoots/{s["id"]}/edit',f'<input type="hidden" name="revision" value="{s["revision"]}">'+self.terms_form(json.loads(s["terms"])),"Сохранить условия")+'</div>')
            else:
                self.shoot_page(s)
            return
        raise Problem(404,"Страница не найдена.")

    def professional_show(self,p):
        details=profiles.get_details(self.db,p["id"],p["role"])
        detail_rows=''.join(f'<dt>{esc(profiles.fields_for(p["role"])[k][0])}</dt><dd>{esc(v)}</dd>' for k,v in details.items())
        data=f'<div class="pilot-panel"><h2>Профессиональные параметры</h2><dl class="pilot-terms">{detail_rows}</dl></div>' if detail_rows else ""
        services=self.db.execute("SELECT id,title,description,price,duration FROM services WHERE user_id=? ORDER BY id DESC",(p["id"],)).fetchall()
        service_html=''.join(self.service_card(s) for s in services)
        if service_html:
            data+='<div class="pilot-panel"><h2>Услуги и цены</h2>'+service_html+'</div>'
        projects=self.db.execute("SELECT id,title,description,credits,project_kind FROM portfolio_projects WHERE user_id=? ORDER BY id DESC",(p["id"],)).fetchall()
        if projects:
            data+='<div class="pilot-panel"><h2>Портфолио</h2>'+"".join(self.project_card(row) for row in projects)+'</div>'
        return data

    def service_card(self,s,owner=False):
        price=f'{s["price"]} ₽' if s["price"] is not None else "Цена обсуждается"
        duration=f' · {s["duration"]} мин.' if s["duration"] is not None else ""
        actions=self.form(f'/services/{s["id"]}/delete','<label><input type="checkbox" name="confirm" value="1" required> Удалить услугу</label>',"Удалить") if owner else ""
        edit=f'<a class="pilot-secondary" href="/services/{s["id"]}/edit">Изменить</a>' if owner else ""
        return f'<article class="pilot-service"><h3>{esc(s["title"])}</h3><p>{esc(price+duration)}</p><p class="pilot-text">{esc(s["description"])}</p>{edit}{actions}</article>'

    def project_card(self,row,owner=False):
        images=self.db.execute("SELECT id,caption,width,height FROM portfolio_images WHERE project_id=? ORDER BY id",(row["id"],)).fetchall()
        gallery=''.join(f'<figure><img loading="lazy" src="/portfolio/images/{im["id"]}" alt="{esc(im["caption"] or row["title"])}"><figcaption>{esc(im["caption"])}</figcaption></figure>' for im in images[:3])
        actions=f'<a class="pilot-secondary" href="/portfolio/{row["id"]}">Открыть серию ({len(images)})</a>'
        return f'<article class="pilot-service"><span class="tag">{esc(profiles.PROJECT_KINDS[row["project_kind"]])}</span><h3>{esc(row["title"])}</h3><p class="pilot-text">{esc(row["description"])}</p><p>{esc(row["credits"])}</p><div class="pilot-gallery">{gallery}</div>{actions}</article>'

    def get_project(self,pid):
        row=self.db.execute("SELECT id,user_id,title,description,credits,project_kind FROM portfolio_projects WHERE id=?",(pid,)).fetchone()
        if not row:
            raise Problem(404,"Серия не найдена.")
        return row

    def service_form(self,row=None):
        d=dict(row) if row else {}
        return (field("title","Название услуги",d.get("title",""),required=True,limit=100)
                +field("description","Описание и условия",d.get("description",""),kind="textarea",limit=1000)
                +field("price","Цена, ₽ (или оставить пустой)",d.get("price") if d.get("price") is not None else "",limit=9)
                +field("duration","Длительность, мин.",d.get("duration") if d.get("duration") is not None else "",limit=4))

    def project_form(self, row=None):
        d=dict(row) if row else {}
        return (field("title","Название серии",d.get("title",""),required=True,limit=100)
                +select("kind","Раздел",list(profiles.PROJECT_KINDS.items()),d.get("project_kind","portfolio"))
                +field("description","Описание",d.get("description",""),kind="textarea",limit=1000)
                +field("credits","Команда и авторство",d.get("credits",""),limit=400))

    def professional_get(self,path):
        uid=self.user["id"]
        if path=="/services":
            rows=self.db.execute("SELECT * FROM services WHERE user_id=? ORDER BY id DESC",(uid,)).fetchall()
            self.page("Услуги и цены",'<div class="pilot-panel"><h2>Добавить услугу</h2>'+self.form("/services",self.service_form(),"Добавить")+'</div><div class="pilot-panel"><h2>Мои услуги</h2>'+("".join(self.service_card(s,True) for s in rows) or '<p>Пока нет услуг.</p>')+'</div>')
            return True
        if match:=re.fullmatch(r"/services/([0-9]{1,18})/edit",path):
            row=self.db.execute("SELECT * FROM services WHERE id=? AND user_id=?",(int(match[1]),uid)).fetchone()
            if not row:
                raise Problem(404,"Услуга не найдена.")
            self.page("Редактировать услугу",'<div class="pilot-panel">'+self.form(path,self.service_form(row))+'</div>')
            return True
        if path=="/portfolio":
            rows=self.db.execute("SELECT * FROM portfolio_projects WHERE user_id=? ORDER BY id DESC",(uid,)).fetchall()
            self.page("Мое портфолио",'<div class="pilot-panel"><h2>Новая серия</h2><p>До 10 серий, по 8 фотографий в каждой. Используй только вымышленные тестовые фото и собственные изображения.</p>'+self.form("/portfolio",self.project_form(),"Создать серию")+'</div><div class="pilot-panel"><h2>Мои серии</h2>'+("".join(self.project_card(r,True) for r in rows) or '<p>Пока нет серий.</p>')+'</div>')
            return True
        if match:=re.fullmatch(r"/portfolio/images/([0-9]{1,18})",path):
            row=self.db.execute("SELECT image FROM portfolio_images WHERE id=?",(int(match[1]),)).fetchone()
            if not row:
                raise Problem(404,"Фото не найдено.")
            self.send_content(200,row["image"],"image/jpeg")
            return True
        if match:=re.fullmatch(r"/portfolio/([0-9]{1,18})",path):
            row=self.get_project(int(match[1]))
            owner=row["user_id"]==uid
            images=self.db.execute("SELECT id,caption,width,height FROM portfolio_images WHERE project_id=? ORDER BY id",(row["id"],)).fetchall()
            gallery=""
            for im in images:
                controls=self.form(f'/portfolio/images/{im["id"]}/delete','<label><input type="checkbox" name="confirm" required value="1"> Удалить фото</label>',"Удалить") if owner else ""
                gallery+=f'<figure><img loading="lazy" src="/portfolio/images/{im["id"]}" alt="{esc(im["caption"] or row["title"])}"><figcaption>{esc(im["caption"])}</figcaption>{controls}</figure>'
            actions=""
            if owner:
                actions='<div class="pilot-panel"><h2>Редактировать серию</h2>'+self.form(f'/portfolio/{row["id"]}/edit',self.project_form(row))+'</div>'
                actions+=f'<div class="pilot-panel"><h2>Добавить фото</h2><p>JPEG, PNG, WebP до 8 МБ и 20 Мп. Фото автоматически уменьшается и очищается от метаданных.</p><form class="pilot-form" action="/portfolio/{row["id"]}/upload" method="post" enctype="multipart/form-data"><input type="hidden" name="csrf" value="{esc(self.csrf)}"><label class="form-label">Фото<input type="file" name="photo" accept="image/jpeg,image/png,image/webp" required></label>{field("caption","Подпись",limit=200)}<button class="primary">Загрузить</button></form></div>'
                actions+='<div class="pilot-panel">'+self.form(f'/portfolio/{row["id"]}/delete','<label><input type="checkbox" name="confirm" required value="1"> Удалить серию со всеми фото</label>',"Удалить серию")+'</div>'
            self.page(row["title"],f'<div class="pilot-panel"><span class="tag">{esc(profiles.PROJECT_KINDS[row["project_kind"]])}</span><p class="pilot-text">{esc(row["description"])}</p><p>{esc(row["credits"])}</p><div class="pilot-gallery">{gallery}</div></div>{actions}')
            return True
        return False

    def professional_post(self,path,f):
        uid=self.user["id"]
        if path=="/profile/details":
            d=profiles.validate_details(self.user["role"],f)
            self.db.execute("INSERT INTO professional_details VALUES (?,?,?) ON CONFLICT(user_id) DO UPDATE SET role=excluded.role,fields=excluded.fields",(uid,self.user["role"],json.dumps(d,ensure_ascii=False)))
            self.db.commit()
            self.redirect("/profile")
            return True
        if path=="/services" or re.fullmatch(r"/services/([0-9]{1,18})/(edit|delete)",path):
            match=re.fullmatch(r"/services/([0-9]{1,18})/(edit|delete)",path)
            self.db.execute("BEGIN IMMEDIATE")
            if match:
                sid=int(match[1])
                row=self.db.execute("SELECT * FROM services WHERE id=? AND user_id=?",(sid,uid)).fetchone()
                if not row:
                    raise Problem(404,"Услуга не найдена.")
                if match[2]=="delete":
                    if f.get("confirm")!="1":
                        raise Problem(400,"Подтверди удаление.")
                    self.db.execute("DELETE FROM services WHERE id=? AND user_id=?",(sid,uid))
                    self.db.commit()
                    self.redirect("/services")
                    return True
            elif self.db.execute("SELECT count(*) FROM services WHERE user_id=?",(uid,)).fetchone()[0]>=10:
                raise Problem(400,"Максимум 10 услуг.")
            title=profiles.valid_text(f.get("title",""),"Название",100,True)
            description=profiles.valid_text(f.get("description",""),"Описание",1000)
            price=profiles.optional_int(f.get("price","").strip(),"Цена",0,999999999)
            duration=profiles.optional_int(f.get("duration","").strip(),"Длительность",15,1440)
            if match:
                self.db.execute("UPDATE services SET title=?,description=?,price=?,duration=? WHERE id=? AND user_id=?",(title,description,price,duration,sid,uid))
            else:
                self.db.execute("INSERT INTO services(user_id,title,description,price,duration,created_at) VALUES (?,?,?,?,?,?)",(uid,title,description,price,duration,int(time.time())))
            self.db.commit()
            self.redirect("/services")
            return True
        if path=="/portfolio" or re.fullmatch(r"/portfolio/([0-9]{1,18})/(edit|delete|upload)",path):
            match=re.fullmatch(r"/portfolio/([0-9]{1,18})/(edit|delete|upload)",path)
            self.db.execute("BEGIN IMMEDIATE")
            if match:
                pid=int(match[1])
                row=self.get_project(pid)
                if row["user_id"]!=uid:
                    raise Problem(404,"Серия не найдена.")
                if match[2]=="delete":
                    if f.get("confirm")!="1":
                        raise Problem(400,"Подтверди удаление серии.")
                    self.db.execute("DELETE FROM portfolio_projects WHERE id=? AND user_id=?",(pid,uid))
                    self.db.commit()
                    self.redirect("/portfolio")
                    return True
                if match[2]=="upload":
                    if not isinstance(f.get("photo"),bytes):
                        raise Problem(400,"Выбери фото.")
                    if self.db.execute("SELECT count(*) FROM portfolio_images WHERE project_id=?",(pid,)).fetchone()[0]>=8:
                        raise Problem(400,"Максимум 8 фотографий в серии.")
                    caption=profiles.valid_text(f.get("caption",""),"Подпись",200)
                    encoded,width,height=profiles.normalize_image(f["photo"])
                    current=self.db.execute("SELECT COALESCE(SUM(length(i.image)),0) FROM portfolio_images i JOIN portfolio_projects p ON p.id=i.project_id WHERE p.user_id=?",(uid,)).fetchone()[0]
                    if current+len(encoded)>profiles.MAX_USER_BYTES:
                        raise Problem(400,"Достигнут лимит хранения 15 МБ.")
                    self.db.execute("INSERT INTO portfolio_images(project_id,image,width,height,caption,created_at) VALUES (?,?,?,?,?,?)",(pid,encoded,width,height,caption,int(time.time())))
                    self.db.commit()
                    self.redirect(f"/portfolio/{pid}")
                    return True
            elif self.db.execute("SELECT count(*) FROM portfolio_projects WHERE user_id=?",(uid,)).fetchone()[0]>=10:
                raise Problem(400,"Максимум 10 серий.")
            title=profiles.valid_text(f.get("title",""),"Название",100,True)
            description=profiles.valid_text(f.get("description",""),"Описание",1000)
            credits=profiles.valid_text(f.get("credits",""),"Команда",400)
            kind=f.get("kind","")
            if kind not in profiles.PROJECT_KINDS:
                raise Problem(400,"Укажи раздел портфолио.")
            if match:
                self.db.execute("UPDATE portfolio_projects SET title=?,description=?,credits=?,project_kind=? WHERE id=? AND user_id=?",(title,description,credits,kind,pid,uid))
            else:
                cursor=self.db.execute("INSERT INTO portfolio_projects(user_id,title,description,credits,project_kind,created_at) VALUES (?,?,?,?,?,?)",(uid,title,description,credits,kind,int(time.time())))
                pid=cursor.lastrowid
            self.db.commit()
            self.redirect(f"/portfolio/{pid}")
            return True
        if match:=re.fullmatch(r"/portfolio/images/([0-9]{1,18})/delete",path):
            iid=int(match[1])
            self.db.execute("BEGIN IMMEDIATE")
            row=self.db.execute("SELECT i.project_id FROM portfolio_images i JOIN portfolio_projects p ON p.id=i.project_id WHERE i.id=? AND p.user_id=?",(iid,uid)).fetchone()
            if not row:
                raise Problem(404,"Фото не найдено.")
            if f.get("confirm")!="1":
                raise Problem(400,"Подтверди удаление.")
            self.db.execute("DELETE FROM portfolio_images WHERE id=?",(iid,))
            self.db.commit()
            self.redirect(f'/portfolio/{row["project_id"]}')
            return True
        return False

    def terms_form(self,t):
        out=""
        for k in ("title","concept","date","time","city","location","role","duration"):
            out+=field(k,LABELS[k],t.get(k,""),"textarea" if k=="concept" else k if k in ("date","time") else "text",True,FIELDS[k])
        out+=select("format","Формат",list(FORMATS.items()),t.get("format","discuss"))
        out+=field("amount","Бюджет (для оплаты)",t.get("amount",""),limit=20)+select("currency","Валюта",[(c,c) for c in ("RUB","USD","EUR")],t.get("currency","RUB"))
        for k in ("requirements","comment"):
            out+=field(k,LABELS[k],t.get(k,""),"textarea",limit=FIELDS[k])
        return out

    def shoot(self,id):
        row=self.db.execute("SELECT s.*,a.name organizer_name,b.name recipient_name FROM shoots s JOIN users a ON a.id=s.organizer JOIN users b ON b.id=s.recipient WHERE s.id=? AND (organizer=? OR recipient=?)",(id,self.user["id"],self.user["id"])).fetchone()
        if not row:
            raise Problem(404,"Съемка не найдена.")
        return row

    def shoot_page(self,s):
        t=json.loads(s["terms"])
        desc=''.join(f'<dt>{esc(LABELS[k])}</dt><dd>{esc(FORMATS.get(v,v) if k=="format" else v)}</dd>' for k,v in t.items() if k!="title" and v)
        actions=""
        organizer=s["organizer"]==self.user["id"]
        opts=[]
        if s["status"]=="pending" and not organizer:
            opts=[("accept","Принять",False),("decline","Отклонить",True)]
        if s["status"] in ("pending","confirmed") and organizer:
            opts.append(("cancel","Отменить",True))
            actions+=f'<a class="pilot-secondary" href="/shoots/{s["id"]}/edit">Изменить условия</a>'
        if s["status"]=="confirmed" and organizer:
            opts.append(("complete","Завершить съемку",False))
        for action,label,reason in opts:
            inner=f'<input type="hidden" name="revision" value="{s["revision"]}"><input type="hidden" name="action" value="{action}">'
            if reason:
                inner+=field("note","Причина",required=True,limit=1000)
            actions+=self.form(f'/shoots/{s["id"]}/transition',inner,label)
        history=self.db.execute("SELECT h.*,u.name FROM history h JOIN users u ON u.id=h.actor WHERE shoot_id=? ORDER BY h.id DESC",(s["id"],)).fetchall()
        names={"created":"Предложение отправлено","accept":"Принято","decline":"Отклонено","cancel":"Отменено","complete":"Завершено","edit":"Условия изменены","reapproval":"Нужно повторное согласование"}
        events=''.join(f'<li>{esc(names.get(h["action"],h["action"]))} · {esc(h["name"])} · версия {h["revision"]}'+(f'<p>{esc(h["note"])}</p>' if h["note"] else '')+'</li>' for h in history)
        messages=self.db.execute("SELECT m.*,u.name FROM messages m JOIN users u ON u.id=m.sender WHERE shoot_id=? ORDER BY m.id DESC LIMIT 100",(s["id"],)).fetchall()
        bubbles=''.join(f'<div class="pilot-message"><strong>{esc(m["name"])}</strong><p>{esc(m["body"])}</p></div>' for m in reversed(messages))
        chat=self.form(f'/shoots/{s["id"]}/message',field("body","Сообщение",kind="textarea",required=True,limit=2000),"Отправить сообщение")
        self.page(t["title"],f'<div class="pilot-panel"><span class="tag">{esc(STATES[s["status"]])}</span><p>{esc(s["organizer_name"])} ↔ {esc(s["recipient_name"])}</p><dl class="pilot-terms">{desc}</dl><div class="pilot-actions">{actions}</div></div><div class="pilot-panel"><h2>Обсуждение</h2>{bubbles or "<p>Сообщений пока нет.</p>"}{chat}</div><div class="pilot-panel"><h2>История согласования</h2><ol class="pilot-history">{events}</ol></div>')

    def post(self,path,f):
        if path in ("/register","/login"):
            if self.user:
                self.redirect("/")
                return
            username=f.get("username","").lower().strip()
            password=f.get("password","")
            if not re.fullmatch(r"[a-z0-9_]{3,32}",username) or not 1<=len(password)<=128:
                raise Problem(400,"Проверь логин и пароль.")
            key=token_hash(self.client_address[0]+":"+username)
            now=int(time.time())
            self.db.execute("BEGIN IMMEDIATE")
            self.db.execute("DELETE FROM login_attempts WHERE until <= ?",(now,))
            row=self.db.execute("SELECT count FROM login_attempts WHERE key=?",(key,)).fetchone()
            if row and row[0]>=8:
                raise Problem(429,"Слишком много попыток. Попробуй через 15 минут.")
            self.db.execute("INSERT INTO login_attempts VALUES (?,1,?) ON CONFLICT(key) DO UPDATE SET count=count+1",(key,now+900))
            self.db.commit()
            if path=="/register":
                name=f.get("name","").strip()
                role=f.get("role","")
                if not 10<=len(password)<=128 or not 1<=len(name)<=80 or role not in ROLES:
                    raise Problem(400,"Введите псевдоним, профессию и пароль от 10 символов.")
                try:
                    cursor=self.db.execute("INSERT INTO users(username,password,name,role,created_at) VALUES (?,?,?,?,?)",(username,password_hash(password),name,role,now))
                    user_id=cursor.lastrowid
                    self.db.commit()
                except sqlite3.IntegrityError:
                    raise Problem(409,"Этот логин уже используется.") from None
            else:
                user=self.db.execute("SELECT id,password FROM users WHERE username=?",(username,)).fetchone()
                # Derive a hash even for an unknown account to reduce timing leakage.
                valid=password_verify(password,user["password"] if user else "00"*16+":"+"00"*64)
                if user is None or not valid:
                    raise Problem(401,"Неверный логин или пароль.")
                user_id=user["id"]
            self.db.execute("DELETE FROM login_attempts WHERE key=?",(key,))
            self.rotate_session(user_id)
            self.redirect("/profile" if path=="/register" else "/")
            return
        require_user(self.user)
        uid=self.user["id"]
        if self.professional_post(path,f):
            return
        if path=="/logout":
            self.rotate_session(None)
            self.redirect("/login")
            return
        if path=="/profile":
            values=[f.get(k,"").strip() for k in ("name","role","city","specialties","bio","rate")]
            name,role,city,specialties,bio,rate=values
            if not 1<=len(name)<=80 or role not in ROLES or len(city)>100 or len(specialties)>200 or len(bio)>2000 or (rate and not re.fullmatch(r"\d{1,9}",rate)):
                raise Problem(400,"Проверь поля профиля.")
            self.db.execute("UPDATE users SET name=?,role=?,city=?,specialties=?,bio=?,rate=?,tfp=? WHERE id=?",(name,role,city,specialties,bio,int(rate) if rate else None,int(f.get("tfp")=="1"),uid))
            self.db.execute("DELETE FROM professional_details WHERE user_id=? AND role!=?",(uid,role))
            self.db.commit()
            self.redirect("/profile")
            return
        if match:=re.fullmatch(r"/people/([0-9]{1,18})/(invite|favorite)",path):
            pid=int(match[1])
            if pid==uid or not self.db.execute("SELECT 1 FROM users WHERE id=?",(pid,)).fetchone():
                raise Problem(404,"Профиль не найден.")
            self.db.execute("BEGIN IMMEDIATE")
            if match[2]=="favorite":
                old=self.db.execute("DELETE FROM favorites WHERE owner=? AND person=?",(uid,pid))
                if not old.rowcount:
                    self.db.execute("INSERT INTO favorites VALUES (?,?)",(uid,pid))
                self.db.commit()
                self.redirect(f"/people/{pid}")
            else:
                terms=validate_terms(f)
                now=int(time.time())
                cursor=self.db.execute("INSERT INTO shoots(organizer,recipient,terms,status,updated_at) VALUES (?,?,?,'pending',?)",(uid,pid,json.dumps(terms,ensure_ascii=False),now))
                sid=cursor.lastrowid
                self.add_history(sid,"created",1,"",{},now)
                self.db.commit()
                self.redirect(f"/shoots/{sid}")
            return
        if match:=re.fullmatch(r"/shoots/([0-9]{1,18})/(edit|transition|message)",path):
            sid=int(match[1])
            self.db.execute("BEGIN IMMEDIATE")
            s=self.shoot(sid)
            now=int(time.time())
            if match[2]=="message":
                body=f.get("body","").strip()
                if not 1<=len(body)<=2000:
                    raise Problem(400,"Сообщение должно содержать от 1 до 2000 символов.")
                self.db.execute("INSERT INTO messages(shoot_id,sender,body,at) VALUES (?,?,?,?)",(sid,uid,body,now))
                self.db.commit()
                self.redirect(f"/shoots/{sid}")
                return
            if f.get("revision")!=str(s["revision"]):
                raise Problem(409,"Условия изменились. Обнови карточку и проверь актуальную версию.")
            is_organizer=uid==s["organizer"]
            rev=s["revision"]+1
            old_terms=json.loads(s["terms"])
            if match[2]=="edit":
                if not is_organizer or s["status"] not in ("pending","confirmed"):
                    raise Problem(403,"Изменять условия может только организатор.")
                terms=validate_terms(f)
                changes={k:{"from":old_terms[k],"to":v} for k,v in terms.items() if old_terms[k]!=v}
                if not changes:
                    self.db.rollback()
                    self.redirect(f"/shoots/{sid}")
                    return
                reapproval=s["status"]=="confirmed" and any(k!="comment" for k in changes)
                state="pending" if reapproval else s["status"]
                self.db.execute("UPDATE shoots SET terms=?,status=?,revision=?,updated_at=? WHERE id=?",(json.dumps(terms,ensure_ascii=False),state,rev,now,sid))
                self.add_history(sid,"reapproval" if reapproval else "edit",rev,"",changes,now)
            else:
                action=f.get("action","")
                allowed={"accept":(False,("pending",),"confirmed"),"decline":(False,("pending",),"cancelled"),"cancel":(True,("pending","confirmed"),"cancelled"),"complete":(True,("confirmed",),"completed")}
                rule=allowed.get(action)
                if not rule or rule[0]!=is_organizer or s["status"] not in rule[1]:
                    raise Problem(403,"Это действие недоступно для твоей роли или текущего статуса.")
                note=f.get("note","").strip()
                if len(note)>1000 or (action in ("decline","cancel") and not note):
                    raise Problem(400,"Укажи причину до 1000 символов.")
                self.db.execute("UPDATE shoots SET status=?,revision=?,updated_at=? WHERE id=?",(rule[2],rev,now,sid))
                self.add_history(sid,action,rev,note,{},now)
            self.db.commit()
            self.redirect(f"/shoots/{sid}")
            return
        raise Problem(404,"Страница не найдена.")

    def add_history(self,sid,action,rev,note,details,now):
        self.db.execute("INSERT INTO history(shoot_id,actor,action,revision,note,details,at) VALUES (?,?,?,?,?,?,?)",(sid,self.user["id"],action,rev,note,json.dumps(details,ensure_ascii=False),now))

def make_server(bind="127.0.0.1", port=8080, db_path=None, secure_cookie=False):
    default_db=ROOT / ".pilot-data" / "wkadre.sqlite3"
    path=Path(db_path or os.environ.get("WKADRE_DB",default_db)).resolve()
    init_db(path)
    server=ThreadingHTTPServer((bind,port),Handler)
    server.db_path=path
    server.secure_cookie=secure_cookie
    return server

if __name__=="__main__":
    import argparse
    parser=argparse.ArgumentParser(description="Wkadre private test pilot")
    parser.add_argument("--bind",default="127.0.0.1")
    parser.add_argument("--port",default=8080,type=int)
    server=make_server(**vars(parser.parse_args()))
    print(f"Pilot: http://{server.server_address[0]}:{server.server_address[1]}/ (synthetic data only)",flush=True)
    server.serve_forever()
