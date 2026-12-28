"""Read-only Moscow month calendar for participant shoots."""
import calendar
import json
import re
from collections import defaultdict
from datetime import date
from server.common import esc
from server.pilot_clock import pilot_today
_MONTHS=("январь","февраль","март","апрель","май","июнь","июль","август","сентябрь","октябрь","ноябрь","декабрь")
_GENITIVE=("января","февраля","марта","апреля","мая","июня","июля","августа","сентября","октября","ноября","декабря")
_WEEKDAYS=(("Пн","Понедельник"),("Вт","Вторник"),("Ср","Среда"),("Чт","Четверг"),("Пт","Пятница"),("Сб","Суббота"),("Вс","Воскресенье"))
_STATES={"confirmed":"Подтверждена","completed":"Завершена"}

def _month(query,today):
    raw=query.get("month","")
    if isinstance(raw,str) and re.fullmatch(r"[0-9]{4}-(0[1-9]|1[0-2])",raw):
        year,month=map(int,raw.split("-"))
        if 1900<=year<=2100:return date(year,month,1)
    return today.replace(day=1)

def _shift(first,offset):
    year,month0=divmod(first.year*12+first.month-1+offset,12)
    return date(year,month0+1,1) if 1900<=year<=2100 else None

def _month_text(first):return f"{_MONTHS[first.month-1].capitalize()} {first.year}"

def _date_text(day):return f"{day.day} {_GENITIVE[day.month-1]}, {_WEEKDAYS[day.weekday()][1].lower()}"

def _month_url(first):return "/calendar?month="+first.isoformat()[:7]

def _events(rows,uid,first):
    events=defaultdict(list)
    for row in rows:
        try:
            if uid not in (row["organizer"],row["recipient"]) or row["status"] not in _STATES:continue
            terms=json.loads(row["terms"]);day=date.fromisoformat(terms["date"]);clock=terms["time"];sid=int(row["id"])
            if sid<1 or day.replace(day=1)!=first:continue
            if not isinstance(clock,str) or not re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]",clock):continue
            title=str(terms["title"]);city=str(terms.get("city") or "")
            peer=row["recipient_name"] if row["organizer"]==uid else row["organizer_name"]
            events[day].append((clock,sid,title,city,peer,_STATES[row["status"]]))
        except (KeyError,IndexError,TypeError,ValueError,AttributeError):continue
    for items in events.values():items.sort(key=lambda event:(event[0],event[1]))
    return events

def _number(day,count,today):
    current=' aria-current="date"' if day==today else ""
    label=esc(f"{_date_text(day)}. Съемок: {count}")
    content=f'<span class="pilot-cal-day-number">{day.day}</span>'
    if count:
        content+=f'<span class="pilot-cal-count" aria-hidden="true">{count}</span>'
        return f'<a class="pilot-cal-day-jump" href="#cal-{day.isoformat()}" aria-label="{label}"{current}>{content}</a>'
    return f'<span class="pilot-cal-day-jump" aria-label="{label}"{current}>{content}</span>'

def _cell(day,items,today):
    classes="pilot-cal-cell"+(" pilot-cal-today" if today==day else "")
    links=[]
    for clock,sid,title,_city,_peer,state in items[:2]:
        links.append(f'<a class="pilot-cal-event" href="/shoots/{sid}" aria-label="{esc(clock+" "+title+", "+state)}"><time datetime="{day.isoformat()}T{clock}:00+03:00">{clock}</time><span>{esc(title)}</span></a>')
    if len(items)>2:links.append(f'<a class="pilot-cal-overflow" href="#cal-{day.isoformat()}">Еще {len(items)-2}</a>')
    return f'<td class="{classes}">{_number(day,len(items),today)}<div class="pilot-cal-cell-events">{"".join(links)}</div></td>'

def _agenda(first,events):
    out=[]
    for day,items in sorted(events.items()):
        entries=[]
        for clock,sid,title,city,peer,state in items:
            meta=" · ".join(str(value) for value in (peer,city,state) if value)
            entries.append(f'<li><a class="pilot-cal-agenda-event" href="/shoots/{sid}"><time datetime="{day.isoformat()}T{clock}:00+03:00">{clock}</time><span><strong>{esc(title)}</strong><small>{esc(meta)}</small></span><span class="pilot-cal-arrow" aria-hidden="true">→</span></a></li>')
        out.append(f'<section class="pilot-cal-agenda-day" id="cal-{day.isoformat()}" tabindex="-1"><h3>{esc(_date_text(day).capitalize())}</h3><ul>{"".join(entries)}</ul></section>')
    if not out:out.append('<p class="pilot-muted pilot-cal-empty">На этот месяц пока нет согласованных или завершенных съемок.</p><a class="pilot-secondary" href="/shoots">Посмотреть мои съемки</a>')
    return f'<section class="pilot-cal-agenda" aria-label="Список съемок"><h2>Съемки за месяц</h2>{"".join(out)}</section>'

def render(db,uid,rows,query):
    """Render a month without DB access or writes; rows must belong to this participant."""
    today=pilot_today();first=_month(query,today);events=_events(rows,uid,first);nav=[]
    for offset,label,glyph in ((-1,"Предыдущий месяц","‹"),(1,"Следующий месяц","›")):
        target=_shift(first,offset)
        nav.append(f'<a class="pilot-cal-nav-button" href="{_month_url(target)}" aria-label="{label}">{glyph}</a>' if target else f'<span class="pilot-cal-nav-button" aria-disabled="true" aria-label="{label}">{glyph}</span>')
    headers="".join(f'<th scope="col"><abbr title="{full}">{short}</abbr></th>' for short,full in _WEEKDAYS)
    weeks=[]
    for week in calendar.Calendar(firstweekday=calendar.MONDAY).monthdayscalendar(first.year,first.month):
        cells=[]
        for number in week:
            if not number:cells.append('<td class="pilot-cal-cell pilot-cal-outside"><span aria-hidden="true"></span></td>');continue
            day=first.replace(day=number);cells.append(_cell(day,events.get(day,()),today))
        weeks.append("<tr>"+"".join(cells)+"</tr>")
    return (f'<section class="pilot-month-calendar pilot-panel" aria-label="Календарь съемок за месяц"><div class="pilot-cal-heading"><div><h2>{esc(_month_text(first))}</h2><p class="pilot-muted">Только согласованные и завершенные съемки · МСК</p></div><div class="pilot-cal-nav">{nav[0]}<a class="pilot-cal-today-button pilot-secondary" href="{_month_url(today.replace(day=1))}">Сегодня</a>{nav[1]}</div></div><table class="pilot-cal-table" aria-label="{esc(_month_text(first))}"><thead><tr>{headers}</tr></thead><tbody>{"".join(weeks)}</tbody></table>{_agenda(first,events)}</section>')
