"""Appearance preferences and dashboard view using real pilot data."""
from __future__ import annotations
from datetime import date
import json
from server import communication as com, castings
from server.common import Problem, esc, select

SCHEMA = """
CREATE TABLE IF NOT EXISTS appearance (
 user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
 palette TEXT NOT NULL CHECK(palette IN ('sage','sand','slate')),
 theme TEXT NOT NULL CHECK(theme IN ('light','dark'))
);
"""
PALETTES={"sage":"Шалфей","sand":"Песок","slate":"Сланец"}
THEMES={"light":"Светлая","dark":"Темная"}

def appearance(db,user):
    if user:
        row=db.execute("SELECT palette,theme FROM appearance WHERE user_id=?",(user["id"],)).fetchone()
        if row:
            return dict(row)
    return {"palette":"sage","theme":"light"}

def appearance_fields(db,user):
    p=appearance(db,user)
    return select("palette","Палитра",list(PALETTES.items()),p["palette"])+select("theme","Оформление",list(THEMES.items()),p["theme"])

def nav_icon(route):
    paths={
      "/": '<path d="M3 11 12 3l9 8v9h-6v-6H9v6H3z"/>',
      "/catalog": '<circle cx="10.5" cy="10.5" r="6.5"/><path d="m16 16 5 5"/>',
      "/castings": '<path d="M12 2c1 5 3 7 8 8-5 1-7 3-8 8-1-5-3-7-8-8 5-1 7-3 8-8zM19 15v6m-3-3h6"/>',
      "/shoots": '<rect x="3" y="6" width="18" height="14" rx="3"/><circle cx="12" cy="13" r="4"/><path d="m8 6 1-3h6l1 3"/>',
      "/calendar": '<rect x="3" y="5" width="18" height="16" rx="2"/><path d="M3 10h18M8 3v4m8-4v4M7 14h2m4 0h2m4 0h1M7 18h2m4 0h2"/>',
      "/dialogs": '<path d="M21 11a9 9 0 0 1-9 9 10 10 0 0 1-4-1l-5 2 1-5a9 9 0 1 1 17-5z"/><path d="M8 11h8"/>',
      "/teams": '<circle cx="9" cy="8" r="3"/><circle cx="17" cy="9" r="2.5"/><path d="M2 21v-2a7 7 0 0 1 14 0v2m1-7a5 5 0 0 1 5 5v2"/>',
      "/favorites": '<path d="M12 20 4.5 12.5a5 5 0 0 1 7.5-6 5 5 0 0 1 7.5 6z"/>',
      "/inspiration": '<path d="M4 5h16v14H4zM4 15l4-4 4 4 3-3 5 5"/><circle cx="15" cy="8" r="1"/>',
      "/locations": '<path d="M20 10c0 6-8 12-8 12S4 16 4 10a8 8 0 1 1 16 0z"/><circle cx="12" cy="10" r="2.5"/>',
      "/profile": '<circle cx="12" cy="8" r="4"/><path d="M4 21v-2a8 8 0 0 1 16 0v2"/>',
      "/login": '<path d="M10 4h10v16H10m-7-8h12m-5-5 5 5-5 5"/>',
    }
    return '<svg aria-hidden="true" focusable="false" width="21" height="21" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">'+paths[route]+'</svg>'

def landing_hero(authenticated):
    actions='<a class="pilot-hero-button" href="/catalog">Найти специалиста</a><a class="pilot-hero-secondary" href="/teams/new">Создать проект</a>' if authenticated else '<a class="pilot-hero-button" href="#pilot-auth">Создать аккаунт</a><a class="pilot-hero-secondary" href="/demo/">Посмотреть демоверсию</a>'
    return f'''<section class="pilot-hero"><div><span class="pilot-hero-kicker">ВКАДРЕ / ТВОРЧЕСКОЕ СООБЩЕСТВО</span><h1>Твои люди.<br>Твои съемки.</h1><p>Найди специалиста, собери команду и преврати идею в съемку.</p><div class="pilot-hero-actions">{actions}</div></div><div class="pilot-hero-images" aria-hidden="true"><img src="/demo/assets/demo/team-1.jpg" alt="" width="240" height="300"><img src="/demo/assets/demo/team-2.jpg" alt="" width="240" height="300"><span>Демоиллюстрации для оформления</span></div></section>'''

class DesignViews:
    def dashboard(self):
        uid=self.user["id"]
        blocked=com.excluded_people(self.db,uid)
        links='<div class="pilot-shortcuts"><a href="/shoots">◇ Мои съемки</a><a href="/calendar">▦ Календарь</a><a href="/teams">♧ Команды</a><a href="/favorites">♡ Избранное</a><a href="/catalog?sort=recommended">Подобрать команду</a><a href="/locations">Студии и локации</a><a href="/inspiration">Вдохновение</a></div>'
        active_cards=[]
        for c in self.db.execute("SELECT c.*,u.name owner_name FROM castings c JOIN users u ON u.id=c.owner WHERE c.status='open' ORDER BY c.updated_at DESC,c.id DESC LIMIT 100"):
            if c["owner"] in blocked or not castings.open_for_applications(c) or not any(n>0 for n in castings.open_slots(self.db,c["id"]).values()):
                continue
            t=json.loads(c["terms"])
            active_cards.append(f'<article class="pilot-summary-card"><span class="tag">{esc(t["city"])}</span><h3>{esc(t["title"])}</h3><p>{esc(t["date"])} · Отклики до {esc(c["deadline"])}</p><a class="pilot-secondary" href="/castings/{c["id"]}">Подробнее</a></article>')
            if len(active_cards)==3:
                break
        upcoming=[]
        for row in self.db.execute("SELECT * FROM shoots WHERE (organizer=? OR recipient=?) AND status='confirmed'",(uid,uid)):
            t=json.loads(row["terms"])
            if t["date"]>=date.today().isoformat():
                upcoming.append((t["date"],t["time"],row["id"],t))
        upcoming.sort(key=lambda i:(i[0],i[1],i[2]))
        shoots=''.join(f'<article class="pilot-summary-card"><span class="tag">Подтверждена</span><h3>{esc(t["title"])}</h3><p>{esc(d)} · {esc(tm)} · {esc(t["city"])}</p><a class="pilot-secondary" href="/shoots/{sid}">Открыть съемку</a></article>' for d,tm,sid,t in upcoming[:2])
        notifications=self.db.execute("SELECT label,path FROM notifications WHERE recipient=? AND read_at IS NULL ORDER BY id DESC LIMIT 2",(uid,)).fetchall()
        activity='<section class="pilot-dashboard-section"><div class="pilot-section-heading"><h2>Новое для тебя</h2><a href="/notifications">Все уведомления</a></div><div class="pilot-summary-grid">'+''.join(f'<article class="pilot-summary-card"><p>{esc(n["label"])}</p><a class="pilot-secondary" href="{esc(n["path"])}">Открыть</a></article>' for n in notifications)+'</div></section>' if notifications else ""
        cast_content="".join(active_cards) or '<article class="pilot-summary-card"><h3>Пока нет открытых кастингов</h3><p>Начни свой проект и пригласи специалистов.</p><a class="pilot-secondary" href="/castings/new">Создать кастинг</a></article>'
        shoot_content=shoots or '<article class="pilot-summary-card"><h3>Нет предстоящих съемок</h3><p>Предложение можно отправить прямо из профиля другого специалиста.</p><a class="pilot-secondary" href="/catalog">Открыть каталог</a></article>'
        self.page("Главная",landing_hero(True)+links+activity+'<section class="pilot-dashboard-section"><div class="pilot-section-heading"><h2>Ближайшие съемки</h2><a href="/calendar">Календарь</a></div><div class="pilot-summary-grid">'+shoot_content+'</div></section><section class="pilot-dashboard-section"><div class="pilot-section-heading"><h2>Актуальные кастинги</h2><a href="/castings">Все кастинги</a></div><div class="pilot-summary-grid">'+cast_content+'</div></section>')

    def design_post(self,path,f):
        if path!="/settings/appearance":
            return False
        palette,theme=f.get("palette",""),f.get("theme","")
        if palette not in PALETTES or theme not in THEMES:
            raise Problem(400,"Выбери доступную палитру и тему.")
        self.db.execute("INSERT INTO appearance VALUES (?,?,?) ON CONFLICT(user_id) DO UPDATE SET palette=excluded.palette,theme=excluded.theme",(self.user["id"],palette,theme))
        self.db.commit()
        self.redirect("/profile")
        return True
