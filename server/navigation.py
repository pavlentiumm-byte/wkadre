"""Small, accessible navigation for the working pilot."""
from server.common import esc
from server.design import nav_icon

PRIMARY=(("/catalog","Каталог"),("/dialogs","Сообщения"),("/shoots","Мои съемки"),("/castings","Кастинги"))
SECONDARY=(("/teams","Команды"),("/locations","Локации"),("/inspiration","Вдохновение"),("/favorites","Избранное"),("/collections","Подборки"),("/saved-searches","Сохраненные поиски"))

def active_section(path, query=""):
    if path=="/" and query: return "/catalog"
    for prefix,target in (("/people","/catalog"),("/collections","/collections"),("/saved-searches","/saved-searches"),("/settings","/settings"),("/blocks","/settings"),("/plans","/settings"),("/services","/profile"),("/portfolio","/profile"),("/availability","/shoots"),("/calendar","/shoots")):
        if path.startswith(prefix): return target
    return "/"+path.split("/")[1]

def icon(key):
    if key=="more":
        return '<svg aria-hidden="true" focusable="false" width="21" height="21" viewBox="0 0 24 24" fill="currentColor"><circle cx="5" cy="12" r="1.5"/><circle cx="12" cy="12" r="1.5"/><circle cx="19" cy="12" r="1.5"/></svg>'
    if key=="menu":
        return '<svg aria-hidden="true" focusable="false" width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"><path d="M4 6h16M4 12h16M4 18h16"/></svg>'
    if key=="notifications":
        return '<svg aria-hidden="true" focusable="false" width="21" height="21" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><path d="M18 8a6 6 0 0 0-12 0c0 6-2 7-2 9h16c0-2-2-3-2-9M10 21h4"/></svg>'
    if key=="collapse":
        return '<svg aria-hidden="true" focusable="false" width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><path d="M4 5h16v14H4zM10 5v14m6-10-3 3 3 3"/></svg>'
    if key in ("/collections","/saved-searches"):
        d={"/collections":'<path d="M3 7a2 2 0 0 1 2-2h5l2 2h7a2 2 0 0 1 2 2v10H3zM7 11h10M7 15h7"/>',
           "/saved-searches":'<path d="M6 3h12v17l-6-4-6 4zM9 8h6"/> <path d="M9 11h6"/>'}[key]
        return '<svg aria-hidden="true" focusable="false" width="21" height="21" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">'+d+'</svg>'
    return nav_icon(key)

def link(href,label,active,unread=0):
    selected=href==active
    aria=label+(f": {unread} непрочитанных" if unread else "")
    badge=f'<span class="pilot-unread-count" aria-hidden="true">{min(unread,99)}{"+" if unread>99 else ""}</span>' if unread else ""
    return f'<a href="{href}" title="{esc(aria)}" aria-label="{esc(aria)}" class="pilot-nav-link{" pilot-nav-active" if selected else ""}{" pilot-nav-unread" if unread else ""}"'+(' aria-current="page"' if selected else '')+f'>{icon(href)}<span class="pilot-nav-label">{esc(label)}</span>{badge}</a>'

def sidebar(user, active, unread=0):
    logo='<a class="logo pilot-brand" href="/" aria-label="ВКадре: главная"><span class="pilot-brand-mark" aria-hidden="true">◉</span><span class="pilot-brand-text">ВКадре</span></a>'
    if not user:
        return '<aside class="pilot-sidebar" aria-label="ВКадре">'+logo+'</aside>'
    primary="".join(link(href,label,active,unread if href=="/dialogs" else 0) for href,label in PRIMARY)
    secondary="".join(link(href,label,active) for href,label in SECONDARY)
    return '<aside class="pilot-sidebar" aria-label="Боковая панель"><div class="pilot-sidebar-top">'+logo+'<button type="button" class="pilot-sidebar-toggle" data-sidebar-toggle aria-label="Свернуть меню" aria-pressed="false" title="Свернуть меню" hidden>'+icon("collapse")+'</button></div><nav class="pilot-main-nav" aria-label="Главное меню">'+primary+'<details class="pilot-more'+(' pilot-more-active' if active in dict(SECONDARY) else '')+'"><summary aria-label="Еще" title="Еще">'+icon("more")+'<span class="pilot-nav-label">Еще</span></summary><div class="pilot-more-list">'+secondary+'</div></details></nav><p class="pilot-sidebar-note">Творческое сообщество · 18+</p></aside>'

def workspace_switch(path):
    options=(("/shoots","Съемки"),("/calendar","Календарь"))
    return '<nav class="pilot-workspace-switch" aria-label="Вид съемок">'+''.join(f'<a href="{href}"'+(' aria-current="page"' if path==href else '')+f'>{icon(href)}<span>{label}</span></a>' for href,label in options)+'</nav>'

def account(user, active, unread, logout):
    if not user:
        return '<a class="pilot-secondary" href="/login">Войти</a>'
    name=esc(user["name"])
    notifications=f'<details class="pilot-notification-menu"><summary class="pilot-notification-link" title="Уведомления" aria-label="Уведомления: {unread}">{icon("notifications")}'+(f'<span class="pilot-notification-count" aria-hidden="true">{min(unread,99)}{"+" if unread>99 else ""}</span>' if unread else '')+'</summary><div class="pilot-notification-popover" role="region" aria-label="Центр уведомлений" data-notification-panel><p class="pilot-notice-empty">Загрузка уведомлений…</p><a class="pilot-notice-all" href="/notifications">История уведомлений</a></div></details>'
    links=link("/profile","Профиль",active)+link("/settings","Настройки",active)
    mobile_more='<div class="pilot-account-more"><p>Еще</p>'+''.join(link(href,label,active) for href,label in SECONDARY)+'</div>'
    return notifications+'<details class="pilot-account-menu"><summary title="Меню аккаунта" aria-label="Меню аккаунта">'+icon("menu")+'</summary><div class="pilot-account-popover"><p class="pilot-account-name">'+name+'</p>'+links+mobile_more+'<div class="pilot-account-logout">'+logout+'</div></div></details>'
