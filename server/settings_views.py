"""Account-scoped preferences and support export. Russian/English settings only."""
from __future__ import annotations

import ipaddress
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

from server import communication as com, design
from server.common import Problem, esc, field, require_user

SCHEMA = """
CREATE TABLE IF NOT EXISTS language_preferences (
 user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
 language TEXT NOT NULL CHECK(language IN ('ru','en'))
);
CREATE TABLE IF NOT EXISTS social_links (
 user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
 network TEXT NOT NULL CHECK(network IN ('vk','telegram','instagram','tiktok','max','wfolio','youtube')),
 url TEXT NOT NULL,
 PRIMARY KEY(user_id,network)
);
"""
NETWORKS = {
 "vk": ("ВКонтакте","https://vk.com/username",("vk.com","vk.ru")),
 "telegram": ("Telegram","https://t.me/username",("t.me",)),
 "instagram": ("Instagram","https://www.instagram.com/username",("instagram.com",)),
 "tiktok": ("TikTok","https://www.tiktok.com/@username",("tiktok.com","vm.tiktok.com","vt.tiktok.com")),
 "max": ("MAX","https://max.ru/u/username",("max.ru",)),
 "wfolio": ("Wfolio","https://username.wfolio.pro",()),
 "youtube": ("YouTube","https://www.youtube.com/@username",("youtube.com","youtu.be")),
}
LEGACY_NOTES = json.loads(Path(__file__).with_name("legacy_release_notes.json").read_text(encoding="utf-8"))
PILOT_NOTES = [
 ("Пилот: диалоги и мобильная верстка","Pilot: messaging and responsive layout",
  "Компактный список переписок, поиск, фильтр непрочитанных, отдельные экраны на телефоне, отметка прочтения на сервере, обновляемый счетчик сообщений, упрощенная главная и карточки выбора языка. Push-уведомления пока не подключены.",
  "Compact conversations, search, unread filter, separate phone views, server-confirmed read receipts, refreshed unread badge, simplified home and language cards. Push notifications are not yet connected."),
 ("Пилот: компактное меню и настройки","Pilot: focused navigation and settings",
  "Пять основных разделов, сворачиваемая боковая панель, меню аккаунта, соцсети, история версий и выгрузка обращения. Английский пока только для настроек и истории.",
  "Five primary routes, collapsible sidebar, account menu, social links, release history and support-request download. English is currently limited to settings and release history."),
 ("Пилот: организационные инструменты","Pilot: organisation tools",
  "Подборки, сохраненный поиск, оценки кандидатов, смета проекта, передача материалов, установка PWA и доступные настройки. Оплата не подключена.",
  "Collections, saved searches, candidate assessment, project budgets, material delivery, PWA installation and discoverable settings. Payments are not connected."),
 ("Пилот: рабочий цикл съемки","Pilot: shoot workflow",
  "Профили, кастинги, отклики, личные диалоги, согласование съемок, командные проекты, календарь и отзывы с проверкой завершения.",
  "Profiles, castings, applications, private messages, shoot agreements, team projects, calendars and completion-checked reviews."),
 ("Пилот: безопасность и данные","Pilot: security and data",
  "Серверные аккаунты, защита форм, блокировки, локальный код восстановления, экспорт собственных данных и резервные снимки базы. Только локальный тест с вымышленными данными.",
  "Server accounts, form protection, blocking, local recovery codes, personal data export and database snapshots. Local synthetic testing only."),
]

def language(db,uid):
    row=db.execute("SELECT language FROM language_preferences WHERE user_id=?",(uid,)).fetchone()
    return row[0] if row else "ru"

def normalize_social(network,value):
    raw=value.strip()
    if not raw:
        return ""
    if network not in NETWORKS or len(raw)>1024 or any(c.isspace() or ord(c)<32 or ord(c)==127 for c in raw) or "\\" in raw:
        raise ValueError("Invalid URL")
    try:
        parts=urlsplit(raw)
        host=(parts.hostname or "").lower().removeprefix("www.")
        port=parts.port
    except ValueError:
        raise ValueError("Invalid URL") from None
    if parts.scheme!="https" or not host or parts.username is not None or parts.password is not None or port is not None or "@" in parts.netloc:
        raise ValueError("Invalid URL")
    hosts=NETWORKS[network][2]
    if hosts:
        if host not in hosts or parts.path in ("","/"):
            raise ValueError("Invalid URL")
    else:
        # Wfolio supports custom domains. Disallow private/local or ambiguous hosts.
        if not re.fullmatch(r"[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?",host) or "." not in host or ".." in host or host.endswith((".localhost",".local",".internal",".test",".invalid",".onion",".home")):
            raise ValueError("Invalid URL")
        try:
            ipaddress.ip_address(host)
        except ValueError:
            pass
        else:
            raise ValueError("Invalid URL")
        if not re.fullmatch(r"[a-z]{2,63}",host.rsplit(".",1)[-1]):
            raise ValueError("Invalid URL")
    return raw

def links(db,uid):
    return {row[0]:row[1] for row in db.execute("SELECT network,url FROM social_links WHERE user_id=?",(uid,))}

def public_links(db,viewer,owner):
    if viewer!=owner and com.blocked(db,viewer,owner):
        return ""
    values=links(db,owner)
    out=[]
    for network,(name,_,_) in NETWORKS.items():
        try:
            url=normalize_social(network,values.get(network,""))
        except ValueError:
            continue
        if url:
            out.append(f'<a class="pilot-secondary" href="{esc(url)}" target="_blank" rel="noopener noreferrer">{esc(name)} ↗</a>')
    return '<div class="pilot-panel"><h2>Соцсети</h2><div class="pilot-profile-actions">'+''.join(out)+'</div></div>' if out else ""

class SettingsViews:
    def settings_get(self,path):
        if path not in ("/settings","/settings/history"):
            return False
        require_user(self.user)
        uid=self.user["id"]
        en=language(self.db,uid)=="en"
        t=lambda ru,eng: eng if en else ru
        def panel(title,body):
            return '<section class="pilot-panel polish-setting-card"><h2>'+esc(title)+'</h2>'+body+'</section>'
        def anchor(url,caption):
            return f'<a class="pilot-secondary" href="{esc(url)}">{esc(caption)}</a>'
        def actions(*items):
            return '<div class="pilot-profile-actions">'+''.join(items)+'</div>'
        if path=="/settings/history":
            body=panel(t("Этапы серверного пилота","Server pilot milestones"),"".join(
                f'<article class="pilot-service"><h3>{esc(t(ru,eng))}</h3><p>{esc(t(rt,et))}</p></article>' for ru,eng,rt,et in PILOT_NOTES))
            old=[]
            n=1 if en else 0
            for release in LEGACY_NOTES:
                changes="".join(f'<li><strong>{esc(c["title"][n])}</strong><p>{esc(c["text"][n])}</p></li>' for c in release["changes"])
                note=f'<p>{esc(release["note"][n])}</p>' if release.get("note") else ""
                old.append(f'<article class="pilot-service"><time datetime="{esc(release["date"])}">{esc(release["date"])}</time><h3>{esc(release["title"][n])}</h3><ul>{changes}</ul>{note}</article>')
            body+=panel(t("Архив исходного браузерного прототипа","Original browser prototype archive"),'<p>'+esc(t("Это исторические заметки, а не утверждение, что все функции перенесены в серверный пилот.","These are historical notes, not a claim that every feature has been ported to the server pilot."))+'</p>'+''.join(old))
            self.page(t("История обновлений","Update history"),'<div lang="'+("en" if en else "ru")+'">'+anchor("/settings",t("Назад к настройкам","Back to settings"))+body+'</div>')
            return True
        prefs=design.appearance(self.db,self.user)
        def radio_group(name,title,choices,current,style="segment"):
            options=[]
            for value,label,visual,lang in choices:
                checked=' checked' if value==current else ''
                langattr=f' lang="{esc(lang)}"' if lang else ''
                options.append(f'<label class="polish-choice"><input type="radio" name="{name}" value="{esc(value)}"{checked} required>'
                               f'<span class="polish-choice-face">{visual}<span{langattr}>{esc(label)}</span>'
                               '<span class="polish-choice-mark" aria-hidden="true"></span></span></label>')
            return f'<fieldset class="polish-choice-field"><legend>{esc(title)}</legend><div class="polish-choices polish-{style}">'+''.join(options)+'</div></fieldset>'
        colors=[("sage",t("Шалфей","Sage")),("sand",t("Песок","Sand")),("slate",t("Сланец","Slate"))]
        palette_choices=[(value,label,f'<span class="polish-swatches polish-swatches-{value}" aria-hidden="true"><i></i><i></i><i></i></span>',None) for value,label in colors]
        theme_choices=[("light",t("Светлая","Light"),'<span class="polish-theme-icon polish-sun" aria-hidden="true"></span>',None),
                       ("dark",t("Темная","Dark"),'<span class="polish-theme-icon polish-moon" aria-hidden="true"></span>',None)]
        appearance=radio_group("palette",t("Палитра","Palette"),palette_choices,prefs["palette"],"palette")+radio_group("theme",t("Тема","Theme"),theme_choices,prefs["theme"])
        langform=radio_group("language",t("Язык настроек","Settings language"),[("ru","Русский","","ru"),("en","English","","en")],"en" if en else "ru")
        appearance_body='<p class="polish-hint">'+esc(t("Выбери цвет и тему, затем сохрани изменения.","Choose a palette and theme, then save your changes."))+'</p>'+self.form("/settings/appearance",appearance,t("Сохранить оформление","Save appearance"))
        language_body=self.form("/settings/language",langform+'<p class="polish-hint">'+esc(t("English: настройки, история и поддержка. Остальной интерфейс пока на русском. Данные не переводятся.","English: settings, history and support. Other screens remain in Russian for now; user data is not translated."))+'</p>',t("Сохранить язык","Save language"))
        body=panel(t("Персонализация","Personalization"),'<div class="polish-preference-grid"><div><h3>'+esc(t("Оформление","Appearance"))+'</h3>'+appearance_body+'</div><div><h3>'+esc(t("Язык","Language"))+'</h3>'+language_body+'</div></div>')
        values=links(self.db,uid)
        social_fields="".join(field(k,(("VK" if k=="vk" else name) if en else name)+" ("+example+")",values.get(k,""),kind="url",limit=1024) for k,(name,example,_) in NETWORKS.items())
        social_fields+='<label><input type="checkbox" name="confirm" value="1" required> '+esc(t("Понимаю: заполненные ссылки увидят другие авторизованные тестовые участники. Использую только вымышленные данные.","I understand: other signed-in pilot participants can see submitted links. I use synthetic data only."))+'</label>'
        def disclosure(title,description,content):
            return '<details class="pilot-panel polish-setting-card polish-disclosure"><summary><span><strong>'+esc(title)+'</strong><small>'+esc(description)+'</small></span><span class="polish-chevron" aria-hidden="true">⌄</span></summary><div class="polish-disclosure-body">'+content+'</div></details>'
        def row(url,title,description):
            return f'<a class="polish-settings-row" href="{esc(url)}"><span><strong>{esc(title)}</strong><small>{esc(description)}</small></span><span aria-hidden="true">→</span></a>'
        body+=disclosure(t("Соцсети","Social media"),t(f"Добавлено ссылок: {len(values)}",f"Links added: {len(values)}"),'<p class="polish-hint">'+esc(t("Очисти поле и сохрани, чтобы убрать ссылку.","Clear a field and save to remove the link."))+'</p>'+self.form("/settings/socials",social_fields,t("Сохранить соцсети","Save social links")))
        body+=disclosure(t("Аккаунт и конфиденциальность","Account and privacy"),t("Безопасность, профиль, доступность","Security, profile and availability"),row("/settings/security",t("Безопасность аккаунта и данные","Account security and data"),t("Пароль, сеансы, код восстановления и экспорт","Password, sessions, recovery code and export"))+row("/blocks",t("Заблокированные аккаунты","Blocked accounts"),t("Управляй списком блокировок","Manage blocked accounts"))+row("/profile/edit",t("Редактировать профиль","Edit profile"),t("Имя, жанры и портфолио","Name, genres and portfolio"))+row("/calendar#availability",t("Моя доступность","My availability"),t("Рабочие даты и часы","Working dates and hours")))
        body+=disclosure(t("Уведомления и подписка","Notifications and subscription"),t("Уведомления и возможности","Notifications and features"),row("/notifications",t("Уведомления","Notifications"),t("Приглашения, отклики и изменения","Invitations, applications and updates"))+row("/plans",t("Идея будущей подписки","Future subscription concept"),t("Платежи пока не подключены.","Payments are not connected.")))
        support_body='<p class="polish-hint">'+esc(t("Контакты поддержки пока не опубликованы. Скачай обращение и передай его команде самостоятельно. Не указывай пароли, коды восстановления и личные данные.","Support contacts have not been published. Download the request and share it with the team yourself. Do not include passwords, recovery codes or personal information."))+'</p>'+self.form("/settings/support",field("message",t("Описание проблемы","Issue description"),kind="textarea",required=True,limit=4000),t("Скачать обращение","Download support request"))+'<p class="polish-hint">'+esc(t("Файл не отправляется автоматически.","The file is not sent automatically."))+'</p>'
        body+=disclosure(t("Техническая поддержка","Technical support"),t("Скачать описание проблемы","Download an issue description"),support_body)
        body+=disclosure(t("О приложении","About the app"),t("История обновлений и установка","Release history and installation"),'<p class="polish-hint">'+esc(t("ВКадре · Творческое сообщество · 18+. Рабочий локальный серверный пилот с отдельными тестовыми аккаунтами. Данные хранятся в локальной базе. Это не публичный сервис.","ВКадре · Creative community · 18+. A local server pilot with separate test accounts. Data is stored in a local database. This is not a public service."))+'</p>'+row("/settings/history",t("История обновлений","Update history"),t("Серверный пилот и архив исходной версии","Server pilot and original version archive"))+row("/app-install",t("Установить приложение","Install app"),t("Веб-приложение на устройстве","Web app on your device")))
        self.page(t("Настройки","Settings"),'<div class="polish-settings" lang="'+("en" if en else "ru")+'">'+body+'</div>')
        return True

    def settings_post(self,path,f):
        if path not in ("/settings/language","/settings/socials","/settings/support"):
            return False
        require_user(self.user)
        uid=self.user["id"]
        en=language(self.db,uid)=="en"
        if path=="/settings/language":
            lang=f.get("language","")
            if lang not in ("ru","en"):
                raise Problem(400,"Недопустимый язык.")
            self.db.execute("INSERT INTO language_preferences VALUES (?,?) ON CONFLICT(user_id) DO UPDATE SET language=excluded.language",(uid,lang))
        elif path=="/settings/socials":
            if f.get("confirm")!="1":
                raise Problem(400,"Confirm visibility of social links." if en else "Подтверди видимость соцсетей.")
            cleaned={}
            for network in NETWORKS:
                if network not in f:
                    raise Problem(400,"Incomplete form." if en else "Неполная форма.")
                try:
                    cleaned[network]=normalize_social(network,f[network])
                except ValueError:
                    raise Problem(400,("Invalid link: " if en else "Проверь ссылку: ")+NETWORKS[network][0]) from None
            self.db.execute("DELETE FROM social_links WHERE user_id=?",(uid,))
            self.db.executemany("INSERT INTO social_links VALUES (?,?,?)",[(uid,k,v) for k,v in cleaned.items() if v])
        else:
            message=f.get("message","").strip()
            if not 1<=len(message)<=4000:
                raise Problem(400,"Enter an issue description." if en else "Опиши проблему (до 4000 символов).")
            stamp=datetime.now(timezone.utc).isoformat(timespec="seconds")
            title="VKadre - support request" if en else "ВКадре - обращение в поддержку"
            self.send_content(200,title+"\n"+stamp+"\n\n"+message+"\n",mime="text/plain; charset=utf-8",headers=(("Content-Disposition",'attachment; filename="vkadre-support.txt"'),))
            return True
        self.db.commit()
        self.redirect("/settings")
        return True
