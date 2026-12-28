"""Appearance preferences and dashboard view using real pilot data."""
from __future__ import annotations
from server.pilot_clock import pilot_now
import json
from urllib.parse import urlencode
from server import communication as com, castings, reviews, profiles, delivery, project_plan, availability, editorial
from server.common import Problem, esc, select, FORMATS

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
      "/settings": '<circle cx="12" cy="12" r="3.5"/><path d="M12 2v3m0 14v3M2 12h3m14 0h3M5 5l2 2m10 10 2 2M19 5l-2 2M7 17l-2 2"/><circle cx="12" cy="12" r="7"/>',
      "/login": '<path d="M10 4h10v16H10m-7-8h12m-5-5 5 5-5 5"/>',
    }
    return '<svg aria-hidden="true" focusable="false" width="21" height="21" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">'+paths[route]+'</svg>'

def role_links(user):
    city=user["city"].strip()
    catalog="/catalog?"+urlencode({"sort":"recommended",**({"city":city} if city else {})})
    casting="/castings?"+urlencode({"role":user["role"],**({"city":city} if city else {})})
    role=user["role"]
    if role=="Фотограф":
        return ("Собрать команду",catalog,"Создать кастинг","/castings/new","Найди специалистов, собери проект и согласуй детали съемки.")
    if role in ("Бренд","Агентство"):
        return ("Разместить кастинг","/castings/new","Подобрать специалистов",catalog,"Подбери команду под задачу, сравни отклики и организуй кампанию.")
    if role=="Модель":
        return ("Найти съемку",casting,"Мои отклики","/castings/applications","Найди подходящие съемки и проверь условия до согласия.")
    if role in ("Визажист","Стилист","Видеограф"):
        return ("Подходящие съемки",casting,"Мои услуги","/services","Подбери проекты, обозначь свои условия и спланируй занятость.")
    return ("Найти специалистов",catalog,"Мое портфолио","/portfolio","Найди коллег и покажи свое творчество.")

def landing_hero(authenticated,user=None):
    if authenticated and user:
        primary,destination,secondary,other,description=role_links(user)
        return f'<section class="pilot-hero pilot-home-hero"><div><span class="pilot-hero-kicker">ВКАДРЕ / {esc(user["role"].upper())}</span><h1>Твои люди.<br> Твои съемки.</h1><p>{esc(description)}</p><div class="pilot-hero-actions"><a class="pilot-hero-button" href="{esc(destination)}">{esc(primary)}</a></div></div></section>'
    else:
        actions='<a class="pilot-hero-button" href="#pilot-auth">Создать аккаунт</a>'
        description="Найди специалиста, собери команду и преврати идею в съемку."
        kicker="ВКАДРЕ / ТВОРЧЕСКОЕ СООБЩЕСТВО"
    return f'''<section class="pilot-hero"><div><span class="pilot-hero-kicker">{esc(kicker)}</span><h1>Твои люди.<br> Твои съемки.</h1><p>{esc(description)}</p><div class="pilot-hero-actions">{actions}</div></div><div class="pilot-hero-images" aria-hidden="true"><img src="/demo/assets/demo/team-1.jpg" alt="" width="240" height="300"><img src="/demo/assets/demo/team-2.jpg" alt="" width="240" height="300"><span>Демоиллюстрации для оформления</span></div></section>'''

def profile_checklist(db,user):
    uid=user["id"]
    role=user["role"]
    details=profiles.get_details(db,uid,role)
    steps=[("Город и специализация",bool(user["city"].strip() and user["specialties"].strip()),"/profile#profile-basics","Укажи рабочий город и направления.")]
    if role in ("Бренд","Агентство"):
        steps.append(("Описание и направление",bool(user["bio"].strip() and details),"/profile#professional-details","Расскажи о типах проектов и сотрудничестве."))
        steps.append(("Первый кастинг",bool(db.execute("SELECT 1 FROM castings WHERE owner=? LIMIT 1",(uid,)).fetchone()),"/castings/new","Опиши задачу и необходимые роли."))
    else:
        image=bool(db.execute("SELECT 1 FROM portfolio_images i JOIN portfolio_projects p ON p.id=i.project_id WHERE p.user_id=? LIMIT 1",(uid,)).fetchone())
        steps.append(("Портфолио",image,"/portfolio","Добавь собственный условный пример работы."))
        terms=bool(user["tfp"] or user["rate"] is not None or db.execute("SELECT 1 FROM services WHERE user_id=? LIMIT 1",(uid,)).fetchone())
        steps.append(("Формат работы",terms,"/profile#profile-basics","Укажи готовность к TFP, ориентир цены или обсуди услуги."))
        free=bool(db.execute("SELECT 1 FROM availability_slots WHERE user_id=? AND kind='free' AND ends>? LIMIT 1",(uid,pilot_now().isoformat(timespec="minutes"))).fetchone())
        steps.append(("Доступность по желанию",free,"/calendar#availability","Укажи свободные часы, если хочешь появляться в поиске по дате."))
    completed=sum(bool(s[1]) for s in steps)
    items="".join(f'<li class="pilot-checklist-item"><span class="pilot-checklist-status" aria-label="{"Готово" if done else "Можно добавить"}">{"✓" if done else "○"}</span><div><a href="{href}">{esc(label)}</a><p>{esc(text)}</p></div><span class="tag">{"Готово" if done else "По желанию"}</span></li>' for label,done,href,text in steps)
    return f'<section class="pilot-panel pilot-checklist" aria-label="Подсказки по профилю"><div class="pilot-section-heading"><h2>Подготовь профиль</h2><span class="tag">{completed} из {len(steps)}</span></div><p>Это личные подсказки, не рейтинг. Они не влияют на видимость профиля.</p><ul>{items}</ul></section>'

def next_actions(db,user):
    uid=user["id"]
    blocked=com.excluded_people(db,uid)
    result=[]
    # Pending incoming invitations are already the caller's own agreement.
    for s in db.execute("SELECT id,terms FROM shoots WHERE recipient=? AND status='pending' ORDER BY updated_at DESC,id DESC LIMIT 10",(uid,)):
        result.append(("Входящее предложение",json.loads(s["terms"])["title"],"Посмотреть условия",f'/shoots/{s["id"]}'))
    for s in db.execute("SELECT * FROM shoots WHERE organizer=? AND status='confirmed' ORDER BY updated_at DESC,id DESC",(uid,)):
        if s["recipient"] not in blocked and reviews.ended(s):
            result.append(("Время съемки прошло",json.loads(s["terms"])["title"],"Проверить и завершить",f'/shoots/{s["id"]}'))
    result.extend(delivery.pending_actions(db,uid))
    result.extend(project_plan.dashboard_actions(db,uid))
    # Existing shared shoots: recipient confirms conclusion, then each participant can review.
    for s in db.execute("SELECT * FROM shoots WHERE (organizer=? OR recipient=?) AND status='completed' ORDER BY updated_at DESC,id DESC",(uid,uid)):
        peer=s["organizer"] if s["recipient"]==uid else s["recipient"]
        if peer in blocked or not reviews.ended(s):
            continue
        att=reviews.attest(db,s["id"])
        title=json.loads(s["terms"])["title"]
        if uid==s["recipient"] and (att is None or att[0]=="disputed"):
            result.append(("Подтверди завершение",title,"Открыть съемку",f'/shoots/{s["id"]}'))
        elif reviews.can_review(db,s) and not db.execute("SELECT 1 FROM shoot_reviews WHERE shoot_id=? AND author=?",(s["id"],uid)).fetchone():
            result.append(("Можно оставить отзыв",title,"Открыть съемку",f'/shoots/{s["id"]}'))
    # Owner sees only applicants for their own castings. Blocked applicants are not actionable.
    for c in db.execute("SELECT id,terms FROM castings WHERE owner=? ORDER BY updated_at DESC,id DESC",(uid,)):
        count=sum(1 for a in db.execute("SELECT applicant FROM casting_applications WHERE casting_id=? AND status='applied'",(c["id"],)) if a[0] not in blocked)
        if count:
            result.append((f"Отклики на рассмотрении: {count}",json.loads(c["terms"])["title"],"Посмотреть отклики",f'/castings/{c["id"]}'))
    for t in db.execute("""SELECT t.id,t.title FROM teams t JOIN team_members m ON m.team_id=t.id
        WHERE m.person=? AND m.status='pending' AND t.status='active' ORDER BY t.updated_at DESC,t.id DESC""",(uid,)):
        result.append(("Приглашение в команду",t["title"],"Открыть проект",f'/teams/{t["id"]}'))
    return result[:4]

def relevant_castings(db,user):
    uid=user["id"]; role=user["role"]
    city=user["city"].strip().casefold()
    blocked=com.excluded_people(db,uid)
    items=[]
    for c in db.execute("SELECT c.* FROM castings c WHERE c.status='open' AND c.owner!=? ORDER BY c.updated_at DESC,c.id DESC",(uid,)):
        if c["owner"] in blocked or not castings.open_for_applications(c) or castings.open_slots(db,c["id"]).get(role,0)<=0:
            continue
        t=json.loads(c["terms"])
        if city and city not in t["city"].casefold():
            continue
        a=db.execute("SELECT status FROM casting_applications WHERE casting_id=? AND applicant=?",(c["id"],uid)).fetchone()
        if a and a[0]!="withdrawn":
            continue
        items.append((c,t))
        if len(items)==3:
            break
    return items

class DesignViews:
    def dashboard(self):
        uid=self.user["id"]
        role=self.user["role"]
        pending=next_actions(self.db,self.user)
        action_rows=[f'<a class="pilot-home-row" href="{esc(path)}"><div><span class="pilot-home-meta">{esc(kind)}</span><strong>{esc(title)}</strong></div><span class="pilot-home-arrow" aria-label="{esc(cta)}">→</span></a>' for kind,title,cta,path in pending]
        actions="".join(action_rows[:2])
        if len(action_rows)>2:actions+='<details class="pilot-home-extra"><summary>Еще задачи: '+str(len(action_rows)-2)+'</summary>'+"".join(action_rows[2:])+"</details>"
        unread=self.db.execute("SELECT COUNT(*) FROM notifications WHERE recipient=? AND read_at IS NULL",(uid,)).fetchone()[0]
        badge=f' · {unread}' if unread else ""
        attention='<section class="pilot-dashboard-section pilot-home-section"><div class="pilot-section-heading"><h2>Требует внимания</h2><a href="/notifications">Уведомления'+badge+'</a></div><div class="pilot-home-list">'+(actions or '<p class="pilot-home-empty"><span aria-hidden="true">✓</span> Нет задач, требующих ответа.</p>')+'</div></section>'
        active_cards=[]
        if role in ("Бренд","Агентство"):
            title="Мои кастинги"
            cast_href="/castings/mine"
            for c in self.db.execute("SELECT * FROM castings WHERE owner=? ORDER BY updated_at DESC,id DESC LIMIT 3",(uid,)):
                t=json.loads(c["terms"])
                status="Набор открыт" if castings.open_for_applications(c) else "Набор закрыт"
                active_cards.append(f'<article class="pilot-summary-card"><span class="tag">{status}</span><h3>{esc(t["title"])}</h3><p>{esc(t["date"])} · {esc(t["city"])}</p><a class="pilot-secondary" href="/castings/{c["id"]}">Управлять кастингом</a></article>')
            empty='<article class="pilot-summary-card"><h3>Первый кастинг</h3><p>Опиши задачу, сроки и нужные профессии.</p><a class="pilot-secondary" href="/castings/new">Разместить кастинг</a></article>'
        else:
            title="Подходящие кастинги"
            cast_href="/castings?"+urlencode({"role":role,**({"city":self.user["city"]} if self.user["city"].strip() else {})})
            for c,t in relevant_castings(self.db,self.user)[:2]:
                active_cards.append(f'<article class="pilot-summary-card"><span class="tag">{esc(role)} · {esc(FORMATS[t["format"]])}</span><h3>{esc(t["title"])}</h3><p>{esc(t["city"])} · {esc(t["date"])} · до {esc(c["deadline"])}</p><a class="pilot-secondary" href="/castings/{c["id"]}">Подробнее</a></article>')
            empty='<article class="pilot-summary-card"><h3>Пока нет подходящих кастингов</h3><p>По твоей профессии и городу либо с уже поданным откликом. Можно просмотреть остальные объявления.</p><a class="pilot-secondary" href="/castings">Все кастинги</a></article>'
        upcoming=[]
        for row in self.db.execute("SELECT * FROM shoots WHERE (organizer=? OR recipient=?) AND status='confirmed'",(uid,uid)):
            t=json.loads(row["terms"])
            if availability.interval(t["date"],t["time"],t["duration"])[1]>pilot_now():
                upcoming.append((t["date"],t["time"],row["id"],t))
        upcoming.sort(key=lambda i:(i[0],i[1],i[2]))
        shoots=''.join(f'<article class="pilot-summary-card"><span class="tag">Подтверждена</span><h3>{esc(t["title"])}</h3><p>{esc(d)} · {esc(tm)} · {esc(t["city"])}</p><a class="pilot-secondary" href="/shoots/{sid}">Открыть съемку</a></article>' for d,tm,sid,t in upcoming[:2])
        cast_content="".join(active_cards) or empty
        shoot_content=shoots or '<p class="pilot-home-empty">Ближайших съемок пока нет.</p>'
        _,_,secondary,other,_=role_links(self.user)
        destinations=[("/shoots","Мои съемки"),("/teams","Команды"),("/favorites","Избранное"),("/locations","Студии и локации"),("/inspiration","Вдохновение"),("/catalog?sort=recommended","Подобрать команду"),(other,secondary)]
        seen=set(); quick=[]
        for path,label in destinations:
            if path in seen: continue
            seen.add(path);quick.append(f'<a href="{esc(path)}">{esc(label)}</a>')
        planning='<div class="pilot-home-planning"><div class="pilot-home-subhead"><h3>Мой рабочий день</h3><a href="/calendar">Календарь</a></div><div class="pilot-summary-grid pilot-home-upcoming">'+shoot_content+'</div><a class="pilot-home-row pilot-home-check" href="/profile"><div><strong>Подготовь профиль</strong><span class="pilot-home-meta">Портфолио, доступность и условия работы</span></div><span class="pilot-home-arrow" aria-hidden="true">→</span></a><details class="pilot-home-more"><summary>Другие разделы</summary><div>'+''.join(quick)+'</div></details></div>'
        attention=attention.removesuffix("</section>")+planning+"</section>"
        self.page("Главная",'<div class="pilot-home">'+landing_hero(True,self.user)+'<div class="pilot-home-overview">'+attention+editorial.section()+'</div><section class="pilot-dashboard-section pilot-home-section"><div class="pilot-section-heading"><h2>'+esc(title)+'</h2><a href="'+esc(cast_href)+'">Смотреть все</a></div><div class="pilot-summary-grid">'+cast_content+'</div></section></div>')

    def design_post(self,path,f):
        if path!="/settings/appearance":
            return False
        palette,theme=f.get("palette",""),f.get("theme","")
        if palette not in PALETTES or theme not in THEMES:
            raise Problem(400,"Выбери доступную палитру и тему.")
        self.db.execute("INSERT INTO appearance VALUES (?,?,?) ON CONFLICT(user_id) DO UPDATE SET palette=excluded.palette,theme=excluded.theme",(self.user["id"],palette,theme))
        self.db.commit()
        self.redirect("/settings")
        return True
