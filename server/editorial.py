"""Small curated editorial feed; only human-verified source links, no external requests."""
from server.common import esc
from server.pilot_clock import pilot_today
from datetime import date

# The dates and source pages were checked on 2026-12-28. No sponsorship or affiliate links.
ITEMS=(
    ("Выставки","РОСФОТО · до 07.02.2027","В поисках утраченной красоты",
     "Русская и зарубежная художественная фотография 1890–1930-х годов в Петербурге.",
     "https://rosphoto.org/events/v-poiskah-utrachennoj-krasoty/","2027-02-07"),
    ("Конкурсы","World Photography Organisation · до 05.01.2027","Sony World Photography Awards",
     "Прием одиночных снимков 2026 года. Проверь правила и условия участия у организатора.",
     "https://www.worldphoto.org/sony-world-photography-awards/single-image","2027-01-05"),
    ("Техника","Nikon · 03.12.2026","Представлена Nikon Z70",
     "Новая APS-C камера с 41 Мп; производитель опубликовал характеристики.",
     "https://www.nikon.com/company/news/2026/1203_01/","2027-02-03"),
)
PUBLIC_LINKS=frozenset(item[4] for item in ITEMS)

def section():
    cards=[]
    today=pilot_today()
    for kind,source,title,body,url,end in ITEMS:
        if today>date.fromisoformat(end):
            continue
        cards.append(f'<a href="{esc(url)}" target="_blank" rel="noopener noreferrer" class="pilot-editorial-row" data-editorial-until="{esc(end)}"><span class="pilot-editorial-kind">{esc(kind)}</span><div><span class="pilot-home-meta">{esc(source)}</span><h3>{esc(title)}</h3><p>{esc(body)}</p></div><span class="pilot-home-arrow" aria-hidden="true">→</span></a>')
    content="".join(cards) or '<p class="pilot-home-empty">Новых проверенных материалов пока нет.</p>'
    return '<section class="pilot-dashboard-section pilot-home-section pilot-home-editorial"><div class="pilot-section-heading"><h2>Мир фотографии</h2><a href="/inspiration">Вдохновение</a></div><div class="pilot-editorial-list">'+content+'</div><p class="pilot-editorial-note">Подборка редакции · проверено 28.12.2026 · не реклама</p><div class="pilot-home-ad-placeholder"><span>РЕКЛАМНОЕ МЕСТО</span><small>Пока без рекламы</small></div></section>'
