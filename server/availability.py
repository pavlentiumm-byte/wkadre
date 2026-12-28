"""Opt-in availability search and private calendar conflict warnings."""
from __future__ import annotations

from datetime import date, datetime, timedelta
from server.pilot_clock import pilot_now
import json
import re
from server.common import Problem, esc, field, select

SCHEMA="""
CREATE TABLE IF NOT EXISTS availability_slots (
 id INTEGER PRIMARY KEY,
 user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
 starts TEXT NOT NULL, ends TEXT NOT NULL,
 kind TEXT NOT NULL CHECK(kind IN ('free','busy')),
 CHECK(starts < ends),
 UNIQUE(user_id,starts,ends,kind)
);
CREATE INDEX IF NOT EXISTS availability_owner ON availability_slots(user_id,starts,ends);
"""
COMPLEMENT={
 "Фотограф":{"Модель","Визажист","Стилист","Бренд","Агентство"},
 "Модель":{"Фотограф","Видеограф","Визажист","Стилист","Агентство","Бренд"},
 "Визажист":{"Модель","Фотограф","Стилист","Видеограф"},
 "Стилист":{"Модель","Фотограф","Визажист","Бренд"},
 "Видеограф":{"Модель","Визажист","Стилист","Бренд"},
 "Агентство":{"Модель","Фотограф","Визажист","Стилист","Видеограф"},
 "Бренд":{"Модель","Фотограф","Видеограф","Стилист"}
}

def parse_day(value):
    try:
        if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}",value):
            raise ValueError()
        d=date.fromisoformat(value)
        if not 1900<=d.year<=2100:
            raise ValueError()
        return d
    except ValueError:
        raise Problem(400,"Укажи корректную дату.") from None

def interval(day,clock,duration):
    d=parse_day(day)
    if not re.fullmatch(r"([01][0-9]|2[0-3]):[0-5][0-9]",clock) or not re.fullmatch(r"[0-9]{1,4}",duration) or not 15<=int(duration)<=1440:
        raise Problem(400,"Укажи время и длительность от 15 до 1440 минут.")
    start=datetime.fromisoformat(d.isoformat()+"T"+clock)
    return start,start+timedelta(minutes=int(duration))

def iso(dt):
    return dt.isoformat(timespec="minutes")

def merged(intervals):
    spans=[]
    for start,end in sorted(intervals):
        if spans and start<=spans[-1][1]:
            spans[-1]=(spans[-1][0],max(end,spans[-1][1]))
        else:
            spans.append((start,end))
    return spans

def overlap(a,b):
    return a[0]<b[1] and b[0]<a[1]

def blocked_time(db,uid,exclude_shoot=None):
    """Only callers' own intervals, or internal search computations. Never render details for peers."""
    spans=[(datetime.fromisoformat(r["starts"]),datetime.fromisoformat(r["ends"]))
           for r in db.execute("SELECT starts,ends FROM availability_slots WHERE user_id=? AND kind='busy'",(uid,))]
    for row in db.execute("SELECT id,terms FROM shoots WHERE status='confirmed' AND (organizer=? OR recipient=?)",(uid,uid)):
        if row["id"]==exclude_shoot:
            continue
        t=json.loads(row["terms"])
        spans.append(interval(t["date"],t["time"],t["duration"]))
    return merged(spans)

def conflict(db,uid,terms,exclude_shoot=None):
    candidate=interval(terms["date"],terms["time"],terms["duration"])
    return any(overlap(candidate,busy) for busy in blocked_time(db,uid,exclude_shoot))

def search_window(query):
    day=query.get("available_date","")
    clock=query.get("available_time","")
    duration=query.get("available_duration","") or "60"
    if not day:
        if clock or query.get("available_duration",""):
            raise Problem(400,"Сначала выбери дату для поиска доступности.")
        return None
    d=parse_day(day)
    now=pilot_now().replace(second=0,microsecond=0)
    if not now.date()<=d<=now.date()+timedelta(days=365):
        raise Problem(400,"Выбери дату от сегодня до одного года вперед.")
    if not re.fullmatch(r"[0-9]{1,4}",duration) or not 15<=int(duration)<=1440:
        raise Problem(400,"Длительность от 15 до 1440 минут.")
    if clock:
        start,end=interval(day,clock,duration)
        if start<now:
            raise Problem(400,"Укажи будущий момент начала съемки.")
        return start,end,int(duration)
    midnight=datetime.combine(d,datetime.min.time())
    return max(midnight,now),midnight+timedelta(days=1),int(duration)

def is_available(db,uid,window):
    """Positive match only for user-published windows, minus private busy intervals."""
    start,end,minutes=window
    free=merged([(datetime.fromisoformat(r["starts"]),datetime.fromisoformat(r["ends"]))
       for r in db.execute("SELECT starts,ends FROM availability_slots WHERE user_id=? AND kind='free' AND starts<? AND ends>?",(uid,iso(end),iso(start)))])
    if not free:
        return False
    busy=blocked_time(db,uid)
    required=timedelta(minutes=minutes)
    for left,right in free:
        left,right=max(left,start),min(right,end)
        if left>=right:
            continue
        cursor=left
        for bstart,bend in busy:
            if bend<=cursor or bstart>=right:
                continue
            if min(bstart,right)-cursor>=required:
                return True
            cursor=max(cursor,bend)
            if cursor>=right:
                break
        if right-cursor>=required:
            return True
    return False

def search_fields(query):
    return (field("available_date","Дата съемки (МСК)",query.get("available_date",""),kind="date")+
      field("available_time","Время МСК (необязательно)",query.get("available_time",""),kind="time")+
      field("available_duration","Минут (по умолчанию 60)",query.get("available_duration",""),limit=4))

def recommend(user,person):
    """Simple, explainable evidence from the two profiles, not popularity or ratings."""
    score=0
    reasons=[]
    if user["city"] and person["city"] and user["city"].strip().casefold()==person["city"].strip().casefold():
        score+=4; reasons.append("Один город")
    if person["role"] in COMPLEMENT.get(user["role"],set()):
        score+=3; reasons.append("Дополняющая профессия")
    if user["tfp"] and person["tfp"]:
        score+=2; reasons.append("Оба готовы к TFP")
    words=lambda value:{w for w in re.findall(r"[^\W\d_]+",value.casefold()) if len(w)>=4}
    shared=words(user["specialties"]) & words(person["specialties"])
    if shared:
        score+=min(len(shared),3); reasons.append("Общие жанры")
    return score,reasons

class AvailabilityViews:
    def availability_panel(self):
        uid=self.user["id"]
        now=iso(pilot_now())
        rows=self.db.execute("SELECT * FROM availability_slots WHERE user_id=? AND ends>? ORDER BY starts,id",(uid,now)).fetchall()
        entries="".join(f'''<article class="pilot-summary-card"><span class="tag">{'В поиске доступности' if r["kind"]=="free" else "Личное занятое время"}</span><p>{esc(r["starts"].replace("T"," "))} - {esc(r["ends"].replace("T"," "))}</p>'''+self.form(f'/availability/{r["id"]}/remove','<label><input type="checkbox" name="confirm" value="1" required> Удалить интервал</label>',"Удалить")+"</article>" for r in rows)
        form=field("day","Дата (МСК)",kind="date",required=True)+field("clock","Начало (МСК)",kind="time",required=True)+field("duration","Длительность, мин.","60",required=True,limit=4)+select("kind","Тип интервала",[("free","Свободен для съемок (в поиске)"),("busy","Занят (личное время)")])
        return '<section id="availability" class="pilot-panel"><h2>Моя доступность</h2><p>Добавь свободные часы, если хочешь появляться в поиске по дате. Личные занятые интервалы и подтвержденные съемки исключают совпадения. Другие видят только совпадение поиска, не причины, названия, места или календарь. Отсутствие совпадения не означает, что специалист занят. Данные не бронируют время. Все даты и часы пилота указаны в МСК (UTC+03). Если ранее вводил другое местное время, проверь сохраненные интервалы; они не пересчитаны.</p>'+self.form("/availability",form,"Добавить интервал")+'<div class="pilot-summary-grid">'+(entries or '<p>Свободные и занятые интервалы пока не заданы.</p>')+'</div></section>'

    def availability_post(self,path,f):
        if path!="/availability" and not re.fullmatch(r"/availability/[0-9]{1,18}/remove",path):
            return False
        uid=self.user["id"]
        self.db.execute("BEGIN IMMEDIATE")
        if path=="/availability":
            start,end=interval(f.get("day",""),f.get("clock",""),f.get("duration",""))
            now=pilot_now()
            if start<now.replace(second=0,microsecond=0) or start.date()>now.date()+timedelta(days=365) or f.get("kind") not in ("free","busy"):
                raise Problem(400,"Выбери тип интервала и дату в ближайший год.")
            # Keep past records out of the active calendar and prevent unbounded accumulation.
            self.db.execute("DELETE FROM availability_slots WHERE user_id=? AND ends<=?",(uid,iso(now)))
            count=self.db.execute("SELECT COUNT(*) FROM availability_slots WHERE user_id=?",(uid,)).fetchone()[0]
            if count>=100:
                raise Problem(409,"Лимит 100 интервалов. Удали ненужные.")
            cursor=self.db.execute("INSERT OR IGNORE INTO availability_slots(user_id,starts,ends,kind) VALUES (?,?,?,?)",(uid,iso(start),iso(end),f["kind"]))
            if not cursor.rowcount:
                raise Problem(409,"Такой интервал уже есть.")
        else:
            sid=int(path.split("/")[2])
            if f.get("confirm")!="1":
                raise Problem(400,"Подтверди удаление интервала.")
            if not self.db.execute("DELETE FROM availability_slots WHERE id=? AND user_id=?",(sid,uid)).rowcount:
                raise Problem(404,"Интервал не найден.")
        self.db.commit()
        self.redirect("/calendar#availability")
        return True
