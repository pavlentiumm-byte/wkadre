"""Private Wkadre test pilot. Run from repository via python3 -m server.app."""
from __future__ import annotations

import hashlib
import hmac
import json
import mimetypes
import os
import re
import secrets
import sqlite3
import time
from http import cookies
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit, urlencode
from server import profiles, castings, communication as com, teams, design, accounts, availability, reviews, locations, inspiration
from server.accounts import AccountViews
from server.availability import AvailabilityViews
from server.reviews import ReviewViews
from server.locations import LocationViews
from server.inspiration import InspirationViews
from server import briefs, pwa_support, discovery_views, delivery, project_budget, project_plan, pricing
from server.project_budget import BudgetViews
from server.delivery import DeliveryViews
from server.discovery_views import DiscoveryViews
from server.common import normalize_terms, Problem, ROLES, FORMATS, STATES, FIELDS, LABELS, esc, field, select, validate_terms, require_user
from server.profile_views import ProfileViews
from server.casting_views import CastingViews
from server.communication_views import CommunicationViews
from server.team_views import TeamViews
from server.design import DesignViews

ROOT = Path(__file__).resolve().parents[1]
MAX_BODY = 80_000
SESSION_TTL = 7 * 86400
# Legacy demo only exposes resources named by its checked-in HTML and image assets in its demo directory.
STATIC = set(re.findall(r'(?:src|href)="([a-zA-Z0-9_.-]+\.(?:js|css))(?:\?[^"]*)?"',(ROOT/"index.html").read_text(encoding="utf-8"))) | {"index.html"}
DEMO_IMAGES = {"assets/demo/"+p.name for p in (ROOT/"assets/demo").iterdir()
               if p.is_file() and p.suffix.lower() in (".jpg",".jpeg",".png",".webp",".gif",".svg")}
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

def connect(path):
    db = sqlite3.connect(path, timeout=10)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys = ON")
    return db

def init_db(path):
    path.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    # Reserve new databases with private permissions before SQLite writes them.
    try:
        fd=os.open(path,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600)
    except FileExistsError:
        if not path.is_file():
            raise ValueError("Database path must be a regular file.")
    else:
        os.close(fd)
    path.chmod(0o600)
    with connect(path) as db:
        db.execute("PRAGMA journal_mode = WAL")
        db.executescript(SCHEMA)
        db.executescript(profiles.SCHEMA)
        db.executescript(castings.SCHEMA)
        castings.migrate(db)
        db.executescript(com.SCHEMA)
        db.executescript(teams.SCHEMA)
        project_plan.migrate(db)
        db.executescript(project_budget.SCHEMA)
        db.executescript(design.SCHEMA)
        db.executescript(accounts.SCHEMA)
        db.executescript(availability.SCHEMA)
        db.executescript(reviews.SCHEMA)
        db.executescript(locations.SCHEMA)
        db.executescript(inspiration.SCHEMA)
        db.executescript(discovery_views.SCHEMA)
        db.executescript(delivery.SCHEMA)
    path.chmod(0o600)

class Handler(BudgetViews, DeliveryViews, DiscoveryViews, InspirationViews, LocationViews, ReviewViews, AvailabilityViews, AccountViews, ProfileViews, CastingViews, CommunicationViews, TeamViews, DesignViews, BaseHTTPRequestHandler):
    server_version = "WKadrePilot"
    def log_message(self, fmt, *args):
        # Do not log account names, requests, or user content.
        pass

    def send_content(self, status, content, mime="text/html; charset=utf-8", headers=(), legacy_static=False):
        body = content.encode() if isinstance(content, str) else content
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "same-origin")
        self.send_header("X-Frame-Options", "DENY")
        if legacy_static:
            # The original prototype is a local, browser-only demo. It needs its JS
            # and local data/blob media, but does not need network API calls or forms.
            self.send_header("Content-Security-Policy", "default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; media-src 'self' data: blob:; font-src 'self' data:; connect-src 'none'; form-action 'none'; object-src 'none'; worker-src 'none'; frame-src 'none'; frame-ancestors 'none'; base-uri 'none'")
        else:
            self.send_header("Content-Security-Policy", f"default-src 'self'; style-src 'self'; img-src 'self'; script-src '{pwa_support.REGISTER_HASH}'; worker-src 'self'; manifest-src 'self'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'")
            self.send_header("Permissions-Policy","camera=(), microphone=(), geolocation=()")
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
        nav = [("/", "◉", "Главная"), ("/catalog", "⌕", "Каталог"), ("/castings", "✧", "Кастинги"), ("/shoots", "◇", "Мои съемки"), ("/calendar", "▦", "Календарь"), ("/dialogs", "✉︎", "Сообщения"), ("/teams", "♧", "Команды"), ("/locations", "◇", "Локации"), ("/inspiration", "✧", "Вдохновение"),
               ("/favorites", "♡", "Избранное"), ("/profile", "○", "Профиль"), ("/settings", "⚙", "Настройки")] if user else [("/", "◉", "Главная"), ("/login", "○", "Вход")]
        route=urlsplit(self.path).path
        if route=="/" and urlsplit(self.path).query and user:
            route="/catalog"
        active="/catalog" if route.startswith(("/people","/collections","/saved-searches")) else "/settings" if route.startswith(("/settings","/blocks","/plans")) else "/profile" if route.startswith(("/services","/portfolio")) else "/calendar" if route.startswith("/availability") else "/"+route.split("/")[1]
        mobile_primary=("/", "/catalog", "/castings", "/dialogs", "/profile", "/login")
        links = "".join(f'<a href="{href}" title="{esc(label)}" class="{"pilot-nav-active" if href==active else ""}{" pilot-nav-extra" if href not in mobile_primary else ""}"'+(' aria-current="page"' if href==active else '')+f'>{design.nav_icon(href)}{label}</a>' for href,icon,label in nav)
        quick='<nav class="pilot-mobile-shortcuts" aria-label="Рабочие разделы"><a href="/settings"' + (' aria-current="page"' if active=="/settings" else '') + '>Настройки</a><a href="/shoots">Съемки</a><a href="/calendar">Календарь</a><a href="/teams">Команды</a><a href="/favorites">Избранное</a><a href="/collections">Подборки</a><a href="/locations">Локации</a><a href="/inspiration">Вдохновение</a></nav>' if user else ""
        prefs=design.appearance(self.db,user)
        intro="" if title in ("Главная","Творчество начинается здесь") else f'<section class="intro"><span class="eyebrow">ВКАДРЕ / РАБОЧИЙ ПИЛОТ</span><h1>{esc(title)}</h1></section>'
        header = self.form("/logout", "", "Выйти") if user else '<a href="/login">Войти</a>'
        identity = f'<a class="pilot-account" href="/profile">{esc(user["name"])}</a>' if user else ""
        if user:
            unread=self.db.execute("SELECT COUNT(*) FROM notifications WHERE recipient=? AND read_at IS NULL",(user["id"],)).fetchone()[0]
            identity+=f'<a class="pilot-notification-link" href="/notifications" aria-label="Уведомления: {unread}">Уведомления ({unread})</a>' 
        self.send_content(status, f'''<!doctype html><html lang="ru" data-palette="{esc(prefs["palette"])}" data-theme="{esc(prefs["theme"])}"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
{pwa_support.head()}
<title>{esc(title)} - ВКадре</title><link rel="stylesheet" href="/styles.css"><link rel="stylesheet" href="/pilot.css"><link rel="stylesheet" href="/pilot-design.css"></head><body>
<a class="pilot-skip" href="#main-content">Перейти к содержанию</a><aside><a class="logo" href="/">◉ ВКадре</a><div class="city">Творческое сообщество · 18+</div><div class="nav-title">РАБОЧИЙ ПИЛОТ</div><nav aria-label="Главное меню">{links}</nav><div class="side-note">✧<br>Создавай вместе.<small><a href="/demo/">Открыть исходный локальный демо-сайт</a></small></div></aside>
<main id="main-content" tabindex="-1"><header><div class="pilot-breadcrumb"><a class="mobile-logo" href="/">ВКадре</a><span>Сообщество / {esc(title)}</span></div><div class="pilot-header">{identity}{header}</div></header>{quick}
<div class="pilot-warning">Закрытый тестовый режим. Все даты и часы: МСК (UTC+03). Используй вымышленные профили и условия, не вводи реальные персональные данные. <a href="/demo/">Демоверсия</a></div>
{intro}
{body}<footer><span>◉ Хорошие кадры начинаются с хороших знакомств.</span><a href="/app-install">Установить приложение</a></footer></main></body></html>''')

    def safe_static(self, path):
        if path in pwa_support.ASSETS:
            name,mime=pwa_support.ASSETS[path]
            self.send_content(200,(pwa_support.ROOT/name).read_bytes(),mime)
            return True
        if path in ("/styles.css", "/pilot.css","/pilot-design.css"):
            target = ROOT / (("server/"+path[1:]) if path != "/styles.css" else "styles.css")
        elif path == "/demo/":
            target = ROOT / "index.html"
        elif path.startswith("/demo/"):
            rel = path[len("/demo/"):]
            if rel in STATIC or rel in DEMO_IMAGES:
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
        self.send_content(200, target.read_bytes(), mime,legacy_static=path.startswith("/demo/"))
        return True

    def valid_host(self):
        # Prevent requests addressed to unrelated hosts (including DNS rebinding).
        port=self.server.server_port
        return self.headers.get("Host", "").lower() in (f"127.0.0.1:{port}",f"localhost:{port}") + (("127.0.0.1","localhost") if port==80 else ())

    def do_GET(self):
        self.new_cookie = None
        if not self.valid_host():
            self.send_content(403,"Неверный адрес локального пилота.","text/plain; charset=utf-8")
            return
        path = urlsplit(self.path).path
        if self.safe_static(path):
            return
        self.handle_request(False)

    def do_POST(self):
        self.new_cookie=None
        if not self.valid_host():
            self.send_content(403,"Неверный адрес локального пилота.","text/plain; charset=utf-8")
            return
        origin=self.headers.get("Origin")
        if (origin is not None and origin != "http://"+self.headers["Host"]) or self.headers.get("Sec-Fetch-Site")=="cross-site":
            self.send_content(403,"Запрос должен исходить из этого пилота.","text/plain; charset=utf-8")
            return
        if self.headers.get("Transfer-Encoding") or len(self.headers.get_all("Content-Length",[]))!=1:
            self.send_content(400,"Некорректный запрос.","text/plain; charset=utf-8")
            return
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
        if path=="/app-install":
            self.page("Установить ВКадре",pwa_support.install_page())
            return
        if self.account_get(path):
            return
        if path == "/login" or (path == "/" and self.user is None):
            if self.user:
                self.redirect("/")
                return
            registration = '<section class="pilot-panel"><h2>Новый тестовый аккаунт</h2><p>Логин латиницей, пароль от 10 символов. Настоящие данные не нужны.</p>'+self.form("/register",field("username","Логин",required=True,limit=32)+field("name","Псевдоним",required=True,limit=80)+select("role","Профессия",[(r,r) for r in ROLES])+field("password","Пароль",kind="password",required=True,limit=128),"Создать аккаунт")+'</section>' if self.server.registration_open else '<section class="pilot-panel"><h2>Регистрация закрыта</h2><p>Тестовый набор приостановлен. Уже созданные аккаунты могут войти.</p></section>'
            self.page("Творчество начинается здесь", design.landing_hero(False)+'<div class="pilot-auth" id="pilot-auth"><section class="pilot-panel"><h2>Вход</h2>'+self.form("/login",field("username","Логин",required=True,limit=32)+field("password","Пароль",kind="password",required=True,limit=128),"Войти")+'<a href="/recover">Забыл пароль?</a></section>'+registration+'</div>')
            return
        require_user(self.user)
        if path=="/settings":
            self.page("Настройки",
                '<section class="pilot-panel"><h2>Оформление</h2><p>Выбери цветовую палитру и светлую или темную тему. Настройки сохраняются только для твоего аккаунта.</p>'+self.form("/settings/appearance",design.appearance_fields(self.db,self.user),"Сохранить оформление")+'</section>'
                '<section class="pilot-panel"><h2>Аккаунт и конфиденциальность</h2><p>Пароль, активные сеансы, код восстановления и выгрузка данных.</p><div class="pilot-profile-actions"><a class="pilot-secondary" href="/settings/security">Безопасность аккаунта и данные</a><a class="pilot-secondary" href="/blocks">Заблокированные аккаунты</a></div></section>'
                '<section class="pilot-panel"><h2>Уведомления и подписка</h2><p>Просмотр уведомлений и идея будущих тарифов. Платежи пока не подключены.</p><div class="pilot-profile-actions"><a class="pilot-secondary" href="/notifications">Уведомления</a><a class="pilot-secondary" href="/plans">Идея будущей подписки</a></div></section>'
                '<section class="pilot-panel"><h2>Профиль и приложение</h2><div class="pilot-profile-actions"><a class="pilot-secondary" href="/profile">Редактировать профиль</a><a class="pilot-secondary" href="/calendar#availability">Моя доступность</a><a class="pilot-secondary" href="/app-install">Установить приложение</a></div></section>')
            return
        if path=="/plans":
            self.page("Идея будущей подписки",pricing.page())
            return
        if self.budget_get(path) or self.delivery_get(path) or self.discovery_get(path) or self.inspiration_get(path,query) or self.location_get(path,query) or self.review_get(path) or self.professional_get(path) or self.casting_get(path,query) or self.communication_get(path) or self.team_get(path):
            return
        if path=="/" and not query:
            self.dashboard()
            return
        if path in ("/", "/catalog", "/favorites"):
            q = query.get("q","")[:100].casefold()
            role, city, tfp = query.get("role",""), query.get("city","")[:100].casefold(), query.get("tfp","")
            rows = self.db.execute("SELECT id,username,name,role,city,specialties,bio,tfp,rate FROM users WHERE id != ? ORDER BY id DESC", (self.user["id"],)).fetchall()
            max_rate=profiles.optional_int(query.get("max_rate",""),"Цена",0,999999999)
            min_height=profiles.optional_int(query.get("min_height",""),"Рост",100,230) if role=="Модель" else None
            max_turnaround=profiles.optional_int(query.get("max_turnaround",""),"Срок обработки",1,180) if role in ("Фотограф","Видеограф") else None
            favorite_ids = {row[0] for row in self.db.execute("SELECT person FROM favorites WHERE owner=?", (self.user["id"],))}
            cards = []
            window=availability.search_window(query)
            recommended=query.get("sort","")=="recommended"
            excluded=com.excluded_people(self.db,self.user["id"])
            for p in rows:
                if p["id"] in excluded:
                    continue
                if path == "/favorites" and p["id"] not in favorite_ids:
                    continue
                if q and q not in " ".join(str(p[k] or "") for k in ("username","name","role","city","specialties","bio")).casefold():
                    continue
                if role and p["role"] != role or city and city not in p["city"].casefold() or tfp and not p["tfp"]:
                    continue
                if window and not availability.is_available(self.db,p["id"],window):
                    continue
                score,reasons=availability.recommend(self.user,p)
                if window:
                    reasons.append("Есть свободное время по запросу")
                match_reason=('<p class="pilot-match-reasons">'+esc(" · ".join(reasons))+'</p>') if reasons and (recommended or window) else ""
                details=profiles.get_details(self.db,p["id"],p["role"])
                if max_rate is not None and (p["rate"] is None or p["rate"]>max_rate):
                    continue
                if min_height is not None and (not details.get("height") or int(details["height"])<min_height):
                    continue
                if max_turnaround is not None and (not details.get("turnaround") or int(details["turnaround"])>max_turnaround):
                    continue
                cards.append((score,p["id"],p,details,match_reason))
            if recommended:
                cards.sort(key=lambda c:(-c[0],-c[1]))
            raw_page=query.get("page","1")
            if not re.fullmatch(r"[0-9]{1,6}",raw_page) or int(raw_page)<1:
                raise Problem(400,"Некорректная страница.")
            per_page=24
            total=len(cards)
            last=max(1,(total+per_page-1)//per_page)
            current=min(int(raw_page),last)
            shown=cards[(current-1)*per_page:current*per_page]
            rendered=[]
            for score,_pid,p,details,match_reason in shown:
                rate = f'от {p["rate"]} ₽/час' if p["rate"] is not None else "Цена обсуждается"
                cover=profiles.profile_cover(self.db,p["id"])
                portrait=f'<img class="pilot-cover" loading="lazy" src="/portfolio/images/{cover["id"]}" alt="Работа из портфолио">' if cover else f'<div class="pilot-avatar" aria-hidden="true"><span>{esc(p["name"][:1].upper())}</span><small>Без фото</small></div>'
                extra=f' · {esc(details["height"])} см' if details.get("height") else ''
                rating=reviews.summary(self.db,p["id"],self.user["id"])
                rendered.append(f'<article class="card pilot-person">{portrait}<div class="card-info"><a class="person-name" href="/people/{p["id"]}">{esc(p["name"])}</a><p class="location">{esc(p["role"])} · {esc(p["city"] or "Город не указан")}{extra}</p><p>{esc(p["specialties"] or "Специализация не указана")}</p><p>{esc(rate)}'+(' · TFP' if p["tfp"] else '')+f'</p><p class="pilot-review-summary">{esc(rating)}</p>{match_reason}<a class="primary" href="/people/{p["id"]}">Открыть профиль</a><div class="pilot-card-quick"><a class="pilot-secondary" href="/people/{p["id"]}/invite">Съемка</a><a class="pilot-secondary" href="/people/{p["id"]}/collection">В подборку</a></div></div></article>')

            page_params={k:query[k] for k in (*discovery_views.KEYS,"available_date","available_time","available_duration") if query.get(k)}
            base="/favorites" if path=="/favorites" else "/catalog"
            def page_url(n):
                return esc(base+"?"+urlencode(dict(page_params,page=n)))
            paging=""
            if last>1:
                paging='<nav class="pilot-pager" aria-label="Страницы каталога">'+(f'<a class="pilot-secondary" href="{page_url(current-1)}">Назад</a>' if current>1 else '')+f'<span>Страница {current} из {last}</span>'+(f'<a class="pilot-secondary" href="{page_url(current+1)}">Далее</a>' if current<last else '')+'</nav>'
            role_filter=field("min_height","Рост от, см",query.get("min_height",""),limit=3) if role=="Модель" else field("max_turnaround","Срок обработки до, дней",query.get("max_turnaround",""),limit=3) if role in ("Фотограф","Видеограф") else ""
            search = f'<form class="pilot-filters" action="{"/favorites" if path=="/favorites" else "/catalog"}" method="get">'+field("q","Поиск",query.get("q",""),limit=100)+select("role","Профессия",[("","Все")]+[(r,r) for r in ROLES],role)+field("city","Город",query.get("city",""),limit=100)+field("max_rate","Цена до, ₽/час",query.get("max_rate",""),limit=9)+role_filter+availability.search_fields(query)+select("sort","Порядок",[("","Новые профили"),("recommended","Рекомендации по профилю")],query.get("sort",""))+f'<label><input type="checkbox" name="tfp" value="1"{" checked" if tfp else ""}> TFP</label><button class="primary">Найти</button></form>'
            self.page("Избранное" if path=="/favorites" else "Найди свою команду", '<p><a class="pilot-secondary" href="/collections">Мои подборки</a> <a class="pilot-secondary" href="/saved-searches">Мои поиски</a></p>'+('<p><a class="pilot-secondary" href="/locations/favorites">Избранные локации</a></p>' if path=="/favorites" else '<p><a class="pilot-secondary" href="/locations">Студии и локации</a></p>')+ '<p class="pilot-catalog-intro">Реальные тестовые профили участников. Выбери профессию, город и условия. Поиск по дате показывает лишь явно предложенные часы; совпадение не является бронированием. Рекомендации основаны на городе, профессии, TFP и общих жанрах, а не популярности.</p>'+'<details class="pilot-search-controls" open><summary>Фильтры каталога</summary>'+search+'</details>'+(self.saved_search_panel(query) if path!="/favorites" else "")+f'<p class="results">Найдено: {total}</p><div class="grid">'+("".join(rendered) or '<p class="empty">Пока нет подходящих профилей.</p>')+'</div>'+paging)
            return
        if path == "/profile":
            u=self.user
            profile = field("name","Псевдоним",u["name"],required=True,limit=80)+select("role","Профессия",[(r,r) for r in ROLES],u["role"])+field("city","Город",u["city"],limit=100)+field("specialties","Жанры и специализация",u["specialties"],limit=200)+field("bio","О себе",u["bio"],"textarea",limit=2000)+field("rate","Стоимость в ₽/час",u["rate"] if u["rate"] is not None else "",limit=9)+f'<label><input type="checkbox" name="tfp" value="1"{" checked" if u["tfp"] else ""}> Готовность к TFP</label>'
            details=profiles.get_details(self.db,u["id"],u["role"])
            detail_form=''.join(field("detail_"+k,label,details.get(k,""),limit=limit) for k,(label,limit,bounds) in profiles.fields_for(u["role"]).items())
            self.page("Мой профиль",design.profile_checklist(self.db,u)+'<div class="pilot-panel" id="profile-basics">'+self.form("/profile",profile)+'</div><div class="pilot-panel" id="professional-details"><h2>Профессиональные параметры</h2><p>Поля зависят от профессии; если меняешь профессию, сначала сохрани основной профиль.</p>'+self.form("/profile/details",detail_form)+'</div><div class="pilot-panel"><a class="primary" href="/services">Услуги и цены</a> <a class="primary" href="/portfolio">Портфолио и снепы</a> <a class="pilot-secondary" href="/settings">Настройки</a> <a class="pilot-secondary" href="/calendar#availability">Моя доступность</a> <a class="pilot-secondary" href="/locations/mine">Мои локации</a></div>'+self.received_reviews(u["id"]))
            return
        if match := re.fullmatch(r"/people/([0-9]{1,18})", path):
            p = self.db.execute("SELECT id,username,name,role,city,specialties,bio,tfp,rate FROM users WHERE id=?", (int(match[1]),)).fetchone()
            if not p or com.blocked(self.db,self.user["id"],p["id"]):
                raise Problem(404, "Профиль не найден.")
            if p["id"] == self.user["id"]:
                self.redirect("/profile")
                return
            fav=self.db.execute("SELECT 1 FROM favorites WHERE owner=? AND person=?", (self.user["id"],p["id"])).fetchone()
            cover=profiles.profile_cover(self.db,p["id"])
            media=f'<figure class="pilot-profile-cover"><img loading="lazy" src="/portfolio/images/{cover["id"]}" alt="Работа из портфолио"><figcaption>Работа из портфолио</figcaption></figure>' if cover else f'<div class="pilot-profile-placeholder"><span>{esc(p["name"][:1].upper())}</span><small>Фото пока нет</small></div>'
            rate=f'от {p["rate"]} ₽/час' if p["rate"] is not None else "Цена обсуждается"
            meta=f'<p class="pilot-profile-role">{esc(p["role"])} · {esc(p["city"] or "Город не указан")}</p><div class="pilot-profile-tags"><span class="tag">{esc(rate)}</span>'+('<span class="tag">TFP</span>' if p["tfp"] else '')+'</div>'
            hero=f'<section class="pilot-panel pilot-profile-hero">{media}<div class="pilot-profile-copy">{meta}<h2>{esc(p["specialties"] or "Творческая работа")}</h2><p class="pilot-text">{esc(p["bio"] or "Пользователь пока не добавил описание.")}</p><div class="pilot-profile-actions"><a class="primary" href="/people/{p["id"]}/invite">Предложить съемку</a><a class="pilot-secondary" href="/people/{p["id"]}/dialog">Написать</a><a class="pilot-secondary" href="/people/{p["id"]}/collection">В подборку</a></div>'+self.form(f'/people/{p["id"]}/favorite',"","Убрать из избранного" if fav else "В избранное")+'</div></section>'
            safety=f'<section class="pilot-panel pilot-safety"><h2>Безопасность</h2><a class="pilot-secondary" href="/people/{p["id"]}/report">Пожаловаться</a>'+self.form(f'/people/{p["id"]}/block','<label><input type="checkbox" name="confirm" value="1" required> Заблокировать профиль</label>',"Заблокировать")+'</section>'
            self.page(p["name"],hero+self.professional_show(p)+self.received_reviews(p["id"])+safety)
            return
        if match := re.fullmatch(r"/people/([0-9]{1,18})/invite", path):
            p=self.db.execute("SELECT id,name,role,city FROM users WHERE id=? AND id!=?",(int(match[1]),self.user["id"])).fetchone()
            if not p or com.blocked(self.db,self.user["id"],p["id"]):
                raise Problem(404,"Профиль не найден.")
            path=f'/people/{p["id"]}/invite'
            key=query.get("template","")
            t={"role":p["role"],"city":p["city"],"duration":"60","currency":"RUB","format":"discuss"}
            t.update(briefs.template_values(key))
            previous=self.db.execute("SELECT id,terms FROM shoots WHERE organizer=? ORDER BY updated_at DESC,id DESC LIMIT 10",(self.user["id"],)).fetchall()
            copied=query.get("copy","")
            if copied:
                if key or not re.fullmatch(r"[0-9]{1,18}",copied):
                    raise Problem(400,"Выбери один способ подготовки брифа.")
                source=self.db.execute("SELECT terms FROM shoots WHERE organizer=? AND id=?",(self.user["id"],int(copied))).fetchone()
                if not source:
                    raise Problem(404,"Исходный бриф не найден.")
                t.update(briefs.safe_copy_values(json.loads(source["terms"])))
            copy_form=""
            if previous:
                options=[("","Выбрать")] + [(r["id"],"Бриф №"+str(r["id"])) for r in previous]
                copy_form=f'<form class="pilot-filters" action="{path}" method="get">'+select("copy","Настройки своего прошлого брифа",options,copied)+'<button class="pilot-secondary">Перенести настройки</button></form><p class="pilot-muted">Переносятся только формат, длительность, валюта и единица оплаты. Без старых участников, текста, места, суммы и дат.</p>'
            self.page("Предложить съемку",'<div class="pilot-panel"><p>Получатель: '+esc(p["name"])+'</p>'+briefs.template_picker(path,key)+copy_form+self.form(path,self.terms_form(t),"Отправить предложение")+'</div>')
            return
        if path in ("/shoots","/calendar"):
            rows=self.db.execute("SELECT s.*, a.name organizer_name, b.name recipient_name FROM shoots s JOIN users a ON a.id=s.organizer JOIN users b ON b.id=s.recipient WHERE organizer=? OR recipient=? ORDER BY updated_at DESC,id DESC",(self.user["id"],self.user["id"])).fetchall()
            if path=="/calendar":
                rows=sorted((r for r in rows if r["status"] in ("confirmed","completed")),key=lambda r:(json.loads(r["terms"])["date"],json.loads(r["terms"])["time"]))
            cards=[]
            for row in rows:
                t=json.loads(row["terms"])
                warning='<p class="pilot-conflict">Есть пересечение в твоем календаре</p>' if row["status"] in ("pending","confirmed") and availability.conflict(self.db,self.user["id"],t,row["id"]) else ""
                cards.append(f'<article class="pilot-panel"><span class="tag">{esc(reviews.completion_label(self.db,row))}</span><h2><a href="/shoots/{row["id"]}">{esc(t["title"])}</a></h2><p>{esc(t["date"])} · {esc(t["time"])} · {esc(t["city"])}</p><p>{esc(row["organizer_name"])} ↔ {esc(row["recipient_name"])}</p>{warning}<a class="pilot-secondary" href="/shoots/{row["id"]}">Открыть карточку</a></article>')
            availability_panel=(delivery.calendar_panel(self.db,self.user["id"])+project_plan.calendar_panel(self.db,self.user["id"])+self.availability_panel()) if path=="/calendar" else ""
            self.page("Календарь съемок" if path=="/calendar" else "Мои съемки",('<p><a class="primary" href="#availability">Указать свободные часы</a></p>' if path=="/calendar" else "")+'<p class="pilot-muted">Время съемок и дедлайнов: МСК (UTC+03). Ранее записанные часы не пересчитаны. Карточки хранятся на сервере. Обнови страницу, чтобы увидеть изменения другого участника.</p><div class="pilot-list">'+("".join(cards) or '<p class="empty">Пока нет съемок.</p>')+'</div>'+availability_panel)
            return
        if match:=re.fullmatch(r"/shoots/([0-9]{1,18})(/edit)?",path):
            s=self.shoot(int(match[1]))
            if match[2]:
                if s["organizer"] != self.user["id"] or s["status"] not in ("pending","confirmed") or com.blocked(self.db,s["organizer"],s["recipient"]):
                    raise Problem(403,"Нельзя изменять условия этой съемки.")
                self.page("Изменить условия",'<div class="pilot-panel">'+self.form(f'/shoots/{s["id"]}/edit',f'<input type="hidden" name="revision" value="{s["revision"]}">'+self.terms_form(self.proposed_location(s,query)),"Сохранить условия")+'</div>')
            else:
                self.shoot_page(s)
            return
        raise Problem(404,"Страница не найдена.")

    def terms_form(self,t):
        return briefs.brief_fields(t)

    def shoot(self,id):
        row=self.db.execute("SELECT s.*,a.name organizer_name,b.name recipient_name FROM shoots s JOIN users a ON a.id=s.organizer JOIN users b ON b.id=s.recipient WHERE s.id=? AND (organizer=? OR recipient=?)",(id,self.user["id"],self.user["id"])).fetchone()
        if not row:
            raise Problem(404,"Съемка не найдена.")
        return row

    def shoot_page(self,s):
        t=json.loads(s["terms"])
        desc=briefs.terms_description(t)
        actions=""
        organizer=s["organizer"]==self.user["id"]
        restricted=com.blocked(self.db,s["organizer"],s["recipient"])
        conflicted=s["status"] in ("pending","confirmed") and availability.conflict(self.db,self.user["id"],t,s["id"])
        if conflicted:
            actions+='<p class="pilot-conflict" role="status">В твоем календаре есть пересечение по времени. Это может быть общая съемка команды. Сверь расписание перед согласованием.</p>'
        opts=[]
        if s["status"]=="pending" and not organizer:
            opts=[("decline","Отклонить",True)] if restricted else [("accept","Принять",False),("decline","Отклонить",True)]
        if s["status"] in ("pending","confirmed") and organizer:
            opts.append(("cancel","Отменить",True))
            if not restricted:
                actions+=f'<a class="pilot-secondary" href="/shoots/{s["id"]}/edit">Изменить условия</a>'
        if s["status"]=="confirmed" and organizer and not restricted:
            opts.append(("complete","Завершить съемку",False))
        if s["status"]=="confirmed" and not organizer:
            opts.append(("withdraw","Отменить мое участие",False))
        for action,label,reason in opts:
            inner=f'<input type="hidden" name="revision" value="{s["revision"]}"><input type="hidden" name="action" value="{action}">'
            if action=="accept" and conflicted:
                inner+='<label><input type="checkbox" name="conflict_confirm" value="1" required> Я проверил пересечение и могу принять съемку</label>'
            if action=="withdraw":
                inner+='<p>Это отменит именно эту договоренность, освободит время и уведомит организатора. Личные подробности не нужны.</p>'+field("note","Комментарий (необязательно)",limit=1000)+'<label><input type="checkbox" name="confirm_withdraw" value="1" required> Подтверждаю отмену моего участия</label>'
            elif reason:
                inner+=field("note","Причина (можно нейтрально: не могу участвовать)",required=True,limit=1000)
            actions+=self.form(f'/shoots/{s["id"]}/transition',inner,label)
        history=self.db.execute("SELECT h.*,u.name FROM history h JOIN users u ON u.id=h.actor WHERE shoot_id=? ORDER BY h.id DESC",(s["id"],)).fetchall()
        names={"created":"Предложение отправлено","accept":"Принято","decline":"Отклонено","cancel":"Отменено","withdraw":"Участие отменено получателем","complete":"Завершено","edit":"Условия изменены","reapproval":"Нужно повторное согласование"}
        events=""
        for h in history:
            changes=json.loads(h["details"])
            diff="".join(f'<li>{esc(LABELS.get(k,k))}: {esc(briefs.display_value(k,v.get("from","")) or "Не указано")} → {esc(briefs.display_value(k,v.get("to","")) or "Не указано")}</li>' for k,v in changes.items() if isinstance(v,dict))
            events+=f'<li>{esc(names.get(h["action"],h["action"]))} · {esc(h["name"])} · версия {h["revision"]}'+(f'<p>{esc(h["note"])}</p>' if h["note"] else '')+('<details><summary>Что изменилось</summary><ul>'+diff+'</ul></details>' if diff else '')+'</li>'
        messages=self.db.execute("SELECT m.*,u.name FROM messages m JOIN users u ON u.id=m.sender WHERE shoot_id=? ORDER BY m.id DESC LIMIT 100",(s["id"],)).fetchall()
        bubbles=''.join(f'<div class="pilot-message"><strong>{esc(m["name"])}</strong><p>{esc(m["body"])}</p></div>' for m in reversed(messages))
        chat=self.form(f'/shoots/{s["id"]}/message',field("body","Сообщение",kind="textarea",required=True,limit=2000),"Отправить сообщение") if not restricted else "<p>Новые сообщения недоступны из-за блокировки. История сохранена.</p>"
        review_panel=self.delivery_summary(s)+self.shoot_reviews(s)+self.location_options(s)
        self.page(t["title"],f'<div class="pilot-panel"><span class="tag">{esc(reviews.completion_label(self.db,s))}</span><p>{esc(s["organizer_name"])} ↔ {esc(s["recipient_name"])}</p><dl class="pilot-terms">{desc}</dl><div class="pilot-actions">{actions}</div></div>{review_panel}<div class="pilot-panel"><h2>Обсуждение</h2>{bubbles or "<p>Сообщений пока нет.</p>"}{chat}</div><div class="pilot-panel"><h2>История согласования</h2><ol class="pilot-history">{events}</ol></div>')

    def post(self,path,f):
        if self.account_post(path,f):
            return
        if path=="/register" and not self.server.registration_open:
            raise Problem(403,"Регистрация закрыта.")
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
            accounts.rate_limit(self.db,key)
            # Keep credential validation and issuing the session atomic with password resets.
            self.db.execute("BEGIN IMMEDIATE")
            if path=="/register":
                name=f.get("name","").strip()
                role=f.get("role","")
                if not 10<=len(password)<=128 or not 1<=len(name)<=80 or role not in ROLES:
                    raise Problem(400,"Введите псевдоним, профессию и пароль от 10 символов.")
                try:
                    cursor=self.db.execute("INSERT INTO users(username,password,name,role,created_at) VALUES (?,?,?,?,?)",(username,password_hash(password),name,role,now))
                    user_id=cursor.lastrowid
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
        if self.budget_post(path,f) or self.delivery_post(path,f) or self.discovery_post(path,f) or self.inspiration_post(path,f) or self.location_post(path,f) or self.review_post(path,f) or self.availability_post(path,f) or self.professional_post(path,f) or self.casting_post(path,f) or self.communication_post(path,f) or self.team_post(path,f) or self.design_post(path,f):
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
            if com.blocked(self.db,uid,pid):
                raise Problem(404,"Профиль не найден.")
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
                com.notify(self.db,pid,uid,"shoot_invite","Новое предложение съемки",f"/shoots/{sid}",now)
                self.db.commit()
                self.redirect(f"/shoots/{sid}")
            return
        if match:=re.fullmatch(r"/shoots/([0-9]{1,18})/(edit|transition|message)",path):
            sid=int(match[1])
            self.db.execute("BEGIN IMMEDIATE")
            s=self.shoot(sid)
            now=int(time.time())
            peer=s["recipient"] if uid==s["organizer"] else s["organizer"]
            restricted=com.blocked(self.db,uid,peer)
            if match[2]=="message":
                if restricted:
                    raise Problem(403,"Новые сообщения недоступны.")
                body=f.get("body","").strip()
                if not 1<=len(body)<=2000:
                    raise Problem(400,"Сообщение должно содержать от 1 до 2000 символов.")
                self.db.execute("INSERT INTO messages(shoot_id,sender,body,at) VALUES (?,?,?,?)",(sid,uid,body,now))
                com.notify(self.db,peer,uid,"shoot_message","Новое обсуждение съемки",f"/shoots/{sid}",now)
                self.db.commit()
                self.redirect(f"/shoots/{sid}")
                return
            if f.get("revision")!=str(s["revision"]):
                raise Problem(409,"Условия изменились. Обнови карточку и проверь актуальную версию.")
            is_organizer=uid==s["organizer"]
            rev=s["revision"]+1
            old_terms=normalize_terms(json.loads(s["terms"]))
            if match[2]=="edit":
                if not is_organizer or restricted or s["status"] not in ("pending","confirmed"):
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
                com.notify(self.db,peer,uid,"shoot_changed","Нужно повторное согласование" if reapproval else "Условия съемки изменены",f"/shoots/{sid}",now)
            else:
                action=f.get("action","")
                allowed={"accept":(False,("pending",),"confirmed"),"decline":(False,("pending",),"cancelled"),"withdraw":(False,("confirmed",),"cancelled"),"cancel":(True,("pending","confirmed"),"cancelled"),"complete":(True,("confirmed",),"completed")}
                rule=allowed.get(action)
                if not rule or rule[0]!=is_organizer or s["status"] not in rule[1] or (restricted and action not in ("decline","cancel","withdraw")):
                    raise Problem(403,"Это действие недоступно для твоей роли или текущего статуса.")
                if action=="accept" and availability.conflict(self.db,uid,old_terms,sid) and f.get("conflict_confirm")!="1":
                    raise Problem(409,"В твоем календаре есть пересечение. Открой карточку, проверь расписание и подтверди решение.")
                if action=="withdraw" and f.get("confirm_withdraw")!="1":
                    raise Problem(400,"Подтверди отмену своего участия.")
                note=f.get("note","").strip()
                if action=="withdraw" and not note:
                    note="Не могу участвовать."
                if len(note)>1000 or (action in ("decline","cancel") and not note):
                    raise Problem(400,"Укажи причину до 1000 символов.")
                self.db.execute("UPDATE shoots SET status=?,revision=?,updated_at=? WHERE id=?",(rule[2],rev,now,sid))
                self.add_history(sid,action,rev,note,{},now)
                com.notify(self.db,peer,uid,"shoot_closed" if action in ("decline","cancel","withdraw") else "shoot_status",{"accept":"Съемка подтверждена","decline":"Предложение отклонено","cancel":"Съемка отменена","withdraw":"Участник отменил участие","complete":"Съемка завершена"}[action],f"/shoots/{sid}",now)
            self.db.commit()
            self.redirect(f"/shoots/{sid}")
            return
        raise Problem(404,"Страница не найдена.")

    def add_history(self,sid,action,rev,note,details,now):
        self.db.execute("INSERT INTO history(shoot_id,actor,action,revision,note,details,at) VALUES (?,?,?,?,?,?,?)",(sid,self.user["id"],action,rev,note,json.dumps(details,ensure_ascii=False),now))

def make_server(bind="127.0.0.1", port=8080, db_path=None, secure_cookie=False, closed_registration=False):
    if bind not in ("127.0.0.1", "localhost"):
        raise ValueError("Пилот разрешено запускать только на loopback (127.0.0.1).")
    default_db=ROOT / ".pilot-data" / "wkadre.sqlite3"
    path=Path(db_path or os.environ.get("WKADRE_DB",default_db)).resolve()
    init_db(path)
    server=ThreadingHTTPServer((bind,port),Handler)
    server.db_path=path
    server.secure_cookie=secure_cookie
    server.registration_open=not closed_registration
    return server

if __name__=="__main__":
    import argparse
    parser=argparse.ArgumentParser(description="Wkadre private test pilot")
    parser.add_argument("--bind",default="127.0.0.1")
    parser.add_argument("--port",default=8080,type=int)
    parser.add_argument("--closed-registration",action="store_true",help="Disable new pilot accounts")
    server=make_server(**vars(parser.parse_args()))
    print(f"Pilot: http://{server.server_address[0]}:{server.server_address[1]}/ (synthetic data only)",flush=True)
    server.serve_forever()
