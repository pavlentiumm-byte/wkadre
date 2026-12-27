"""Synthetic location listings and private shoot shortlists, never booking or exposing a shoot."""
from __future__ import annotations

import json
import re
import time

from server import communication as com, profiles
from server.common import Problem, esc, field, select

SCHEMA="""
CREATE TABLE IF NOT EXISTS locations (
 id INTEGER PRIMARY KEY,
 owner INTEGER NOT NULL REFERENCES users(id),
 title TEXT NOT NULL, kind TEXT NOT NULL, city TEXT NOT NULL, area TEXT NOT NULL,
 light TEXT NOT NULL, equipment TEXT NOT NULL, description TEXT NOT NULL,
 hourly_rate INTEGER, min_minutes INTEGER, status TEXT NOT NULL CHECK(status IN ('active','archived')),
 revision INTEGER NOT NULL DEFAULT 1, created_at INTEGER NOT NULL, updated_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS location_owner ON locations(owner,status);
CREATE TABLE IF NOT EXISTS location_favorites (
 user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
 location_id INTEGER NOT NULL REFERENCES locations(id) ON DELETE CASCADE,
 PRIMARY KEY(user_id,location_id)
);
CREATE TABLE IF NOT EXISTS shoot_location_options (
 shoot_id INTEGER NOT NULL REFERENCES shoots(id) ON DELETE CASCADE,
 user_id INTEGER NOT NULL REFERENCES users(id),
 location_id INTEGER NOT NULL REFERENCES locations(id) ON DELETE CASCADE,
 PRIMARY KEY(shoot_id,user_id,location_id)
);
"""
KINDS={"studio":"Фотостудия","interior":"Интерьер","outdoor":"Улица / природа","parking":"Паркинг","other":"Другое"}
LIGHT={"daylight":"Естественный","flash":"Импульсный","continuous":"Постоянный","mixed":"Смешанный","unknown":"Не указан"}

def price_label(row):
    return "Цена обсуждается" if row["hourly_rate"] is None else "Бесплатно (по описанию)" if not row["hourly_rate"] else f'{row["hourly_rate"]} ₽/час'

def validation(f):
    fields={}
    for name,label,length,required in (
        ("title","Название",100,True),("city","Город",100,True),("area","Район или описание места",150,False),
        ("equipment","Оборудование и реквизит",600,False),("description","Условия и описание",1500,True)):
        fields[name]=profiles.valid_text(f.get(name,""),label,length,required)
    if f.get("kind") not in KINDS or f.get("light") not in LIGHT:
        raise Problem(400,"Выбери тип локации и свет.")
    fields.update(kind=f["kind"],light=f["light"],
        hourly_rate=profiles.optional_int(f.get("hourly_rate",""),"Цена за час",0,999999999),
        min_minutes=profiles.optional_int(f.get("min_minutes",""),"Минимальная длительность",15,1440))
    return fields

def location(db,lid):
    return db.execute("SELECT l.*,u.name owner_name FROM locations l JOIN users u ON u.id=l.owner WHERE l.id=?",(lid,)).fetchone()

def visible(db,row,uid):
    return row and (row["owner"]==uid or (row["status"]=="active" and not com.blocked(db,uid,row["owner"])))

class LocationViews:
    def get_location(self,lid,active_only=False):
        row=location(self.db,lid)
        if not visible(self.db,row,self.user["id"]) or (active_only and row["status"]!="active"):
            raise Problem(404,"Локация не найдена или недоступна.")
        return row

    def location_fields(self,r=None):
        r=dict(r or {})
        def val(key,default=""):
            return r[key] if key in r and r[key] is not None else default
        return (field("title","Название (вымышленное)",val("title"),required=True,limit=100)
          +select("kind","Тип локации",list(KINDS.items()),val("kind","studio"))
          +field("city","Город",val("city"),required=True,limit=100)
          +field("area","Район или ориентир (без реального адреса)",val("area"),limit=150)
          +select("light","Свет",list(LIGHT.items()),val("light","unknown"))
          +field("equipment","Оборудование и реквизит",val("equipment"),kind="textarea",limit=600)
          +field("description","Условия и описание",val("description"),kind="textarea",required=True,limit=1500)
          +field("hourly_rate","Цена, ₽/час (пусто = обсуждается, 0 = бесплатно)",val("hourly_rate"),limit=9)
          +field("min_minutes","Минимум минут (необязательно)",val("min_minutes"),limit=4))

    def location_list(self,path,query):
        uid=self.user["id"]
        kind,light=query.get("kind",""),query.get("light","")
        if (kind and kind not in KINDS) or (light and light not in LIGHT):
            raise Problem(400,"Некорректный фильтр.")
        city=query.get("city","")[:100].strip().casefold()
        keyword=query.get("q","")[:100].strip().casefold()
        maximum=profiles.optional_int(query.get("max_rate",""),"Цена",0,999999999)
        own=path=="/locations/mine"
        fav=path=="/locations/favorites"
        all_rows=self.db.execute("""SELECT l.*,u.name owner_name,
            EXISTS(SELECT 1 FROM location_favorites f WHERE f.user_id=? AND f.location_id=l.id) saved
            FROM locations l JOIN users u ON u.id=l.owner ORDER BY l.updated_at DESC,l.id DESC""",(uid,)).fetchall()
        cards=[]
        hidden=[]
        for r in all_rows:
            if own and r["owner"]!=uid or fav and not r["saved"]:
                continue
            if (not own and r["status"]!="active") or not visible(self.db,r,uid):
                if fav:
                    hidden.append(self.form(f'/locations/{r["id"]}/favorite','<p>Сохраненная локация сейчас недоступна.</p><input type="hidden" name="remove" value="1">',"Убрать из избранного"))
                continue
            if kind and r["kind"]!=kind or light and r["light"]!=light or city and city not in r["city"].casefold():
                continue
            if maximum is not None and (r["hourly_rate"] is None or r["hourly_rate"]>maximum):
                continue
            if keyword and keyword not in " ".join(r[k] for k in ("title","city","area","equipment","description")).casefold():
                continue
            badge="В архиве" if r["status"]=="archived" else KINDS[r["kind"]]
            cards.append(f'''<article class="card pilot-location"><div class="pilot-location-symbol" aria-hidden="true"><span>◇</span><small>Без фото · Тестовая локация</small></div><div class="card-info"><span class="tag">{esc(badge)}</span><h2><a href="/locations/{r["id"]}">{esc(r["title"])}</a></h2><p>{esc(r["city"])} · {esc(LIGHT[r["light"]])}</p><p>{esc(price_label(r))}</p><p>{esc(r["equipment"][:100] or "Оснащение не указано")}</p><a class="primary" href="/locations/{r["id"]}">Подробнее</a></div></article>''')
        filters=field("q","Поиск",query.get("q",""),limit=100)+field("city","Город",query.get("city",""),limit=100)+select("kind","Тип",[("","Все")]+list(KINDS.items()),kind)+select("light","Свет",[("","Любой")]+list(LIGHT.items()),light)+field("max_rate","Цена до, ₽/час",query.get("max_rate",""),limit=9)
        title="Мои локации" if own else "Избранные локации" if fav else "Студии и локации"
        self.page(title,'<p class="pilot-catalog-intro">Тестовые карточки, которые добавили участники. Это не проверенные реальные площадки и не сервис бронирования. Подбирай условия, сохрани варианты и обсуди их с автором.</p><div class="pilot-actions-inline"><a class="primary" href="/locations/new">Добавить локацию</a><a class="pilot-secondary" href="/locations">Все</a><a class="pilot-secondary" href="/locations/favorites">Избранные локации</a><a class="pilot-secondary" href="/locations/mine">Мои локации</a></div>'+f'<form class="pilot-filters" method="get" action="{esc(path)}">{filters}<button class="primary">Найти локации</button></form><p class="results">Найдено: {len(cards)}</p><div class="grid">'+(''.join(cards) or '<p class="empty">Подходящих локаций пока нет. Создай вымышленную карточку для проверки процесса.</p>')+'</div>'+(''.join(hidden)))

    def location_detail(self,r):
        uid=self.user["id"]; lid=r["id"]
        owner=r["owner"]==uid
        is_active=r["status"]=="active"
        saved=self.db.execute("SELECT 1 FROM location_favorites WHERE user_id=? AND location_id=?",(uid,lid)).fetchone()
        controls=""
        if owner:
            controls+=f'<a class="pilot-secondary" href="/locations/{lid}/edit">Редактировать</a>'
            controls+=self.form(f'/locations/{lid}/status',f'<input type="hidden" name="revision" value="{r["revision"]}"><input type="hidden" name="status" value="{"archived" if is_active else "active"}"><label><input type="checkbox" name="confirm" value="1" required> Подтвердить изменение видимости</label>',"В архив" if is_active else "Опубликовать снова")
        elif is_active:
            controls+=f'<a class="primary" href="/people/{r["owner"]}/dialog">Написать автору карточки</a><a class="pilot-secondary" href="/people/{r["owner"]}">Профиль автора</a>'
        if is_active:
            controls+=self.form(f'/locations/{lid}/favorite',"","Убрать из избранного" if saved else "В избранное")
            shoots=self.db.execute("SELECT id,terms FROM shoots WHERE (organizer=? OR recipient=?) AND status IN ('pending','confirmed') ORDER BY updated_at DESC,id DESC",(uid,uid)).fetchall()
            options=[(str(s["id"]),json.loads(s["terms"])["title"]) for s in shoots]
            if options:
                controls+='<h2>Сохранить в план моей съемки</h2><p>Вариант виден только тебе, не изменяет условия и не уведомляет автора локации.</p>'+self.form(f'/locations/{lid}/shortlist',select("shoot","Моя съемка",options),"Сохранить вариант")
        specs=[("Тип",KINDS[r["kind"]]),("Город",r["city"]),("Район / ориентир",r["area"] or "Не указан"),("Свет",LIGHT[r["light"]]),("Оборудование",r["equipment"] or "Не указано"),("Стоимость",price_label(r)),("Минимум времени",f'{r["min_minutes"]} мин.' if r["min_minutes"] else "Не указан")]
        self.page(r["title"],'<section class="pilot-panel"><span class="tag">Тестовая карточка · '+("Опубликована" if is_active else "В архиве")+'</span><p>Автор карточки: '+esc(r["owner_name"])+'</p><dl class="pilot-terms">'+''.join(f'<dt>{esc(k)}</dt><dd>{esc(v)}</dd>' for k,v in specs)+'</dl><h2>Описание и условия</h2><p class="pilot-text">'+esc(r["description"])+'</p><p>Условия по описанию автора; наличие свободного времени, цена и право доступа не проверены.</p></section><section class="pilot-panel">'+controls+'</section>')

    def location_get(self,path,query):
        if path in ("/locations","/locations/mine","/locations/favorites"):
            self.location_list(path,query)
            return True
        if path=="/locations/new":
            self.page("Добавить локацию",'<section class="pilot-panel"><p>Создай только вымышленную карточку. Не указывай настоящие адреса, контакты, чужие данные или реальные предложения.</p>'+self.form(path,self.location_fields()+'<label><input type="checkbox" name="publish" value="1" required> Подтверждаю, что карточка вымышленная и согласен показать ее авторизованным участникам.</label>',"Опубликовать локацию")+'</section>')
            return True
        if match:=re.fullmatch(r"/locations/([0-9]{1,18})(/edit)?",path):
            r=self.get_location(int(match[1]))
            if match[2]:
                if r["owner"]!=self.user["id"]:
                    raise Problem(404,"Локация не найдена.")
                self.page("Редактировать локацию",'<section class="pilot-panel">'+self.form(path,f'<input type="hidden" name="revision" value="{r["revision"]}">'+self.location_fields(r),"Сохранить изменения")+'</section>')
            else:
                self.location_detail(r)
            return True
        return False

    def location_post(self,path,f):
        uid=self.user["id"]
        if path=="/locations/new":
            fields=validation(f)
            if f.get("publish")!="1":
                raise Problem(400,"Подтверди, что карточка вымышленная, и согласие на публикацию.")
            self.db.execute("BEGIN IMMEDIATE")
            if self.db.execute("SELECT COUNT(*) FROM locations WHERE owner=?",(uid,)).fetchone()[0]>=30:
                raise Problem(409,"Лимит 30 карточек на аккаунт.")
            now=int(time.time())
            cursor=self.db.execute("""INSERT INTO locations(owner,title,kind,city,area,light,equipment,description,hourly_rate,min_minutes,status,created_at,updated_at)
                VALUES(:owner,:title,:kind,:city,:area,:light,:equipment,:description,:hourly_rate,:min_minutes,'active',:now,:now)""",dict(fields,owner=uid,now=now))
            self.db.commit()
            self.redirect(f"/locations/{cursor.lastrowid}")
            return True
        if match:=re.fullmatch(r"/locations/([0-9]{1,18})/(edit|status|favorite|shortlist)",path):
            lid,action=int(match[1]),match[2]
            self.db.execute("BEGIN IMMEDIATE")
            if action=="favorite" and f.get("remove")=="1":
                self.db.execute("DELETE FROM location_favorites WHERE user_id=? AND location_id=?",(uid,lid))
                self.db.commit()
                self.redirect("/locations/favorites")
                return True
            r=self.get_location(lid,active_only=action in ("favorite","shortlist"))
            if action in ("edit","status"):
                if r["owner"]!=uid:
                    raise Problem(404,"Локация не найдена.")
                if f.get("revision")!=str(r["revision"]):
                    raise Problem(409,"Карточка изменилась. Обнови страницу.")
                now=int(time.time())
                if action=="edit":
                    fields=validation(f)
                    self.db.execute("""UPDATE locations SET title=:title,kind=:kind,city=:city,area=:area,light=:light,
                      equipment=:equipment,description=:description,hourly_rate=:hourly_rate,min_minutes=:min_minutes,
                      revision=revision+1,updated_at=:now WHERE id=:id""",dict(fields,now=now,id=lid))
                else:
                    if f.get("confirm")!="1" or f.get("status") not in ("active","archived") or f["status"]==r["status"]:
                        raise Problem(400,"Подтверди изменение видимости карточки.")
                    self.db.execute("UPDATE locations SET status=?,revision=revision+1,updated_at=? WHERE id=?",(f["status"],now,lid))
            elif action=="favorite":
                deleted=self.db.execute("DELETE FROM location_favorites WHERE user_id=? AND location_id=?",(uid,lid))
                if not deleted.rowcount:
                    self.db.execute("INSERT INTO location_favorites VALUES(?,?)",(uid,lid))
            else:
                if not re.fullmatch(r"[0-9]{1,18}",f.get("shoot","")):
                    raise Problem(400,"Выбери свою съемку.")
                s=self.shoot(int(f["shoot"]))
                if s["status"] not in ("pending","confirmed"):
                    raise Problem(403,"Нельзя менять план завершенной или отмененной съемки.")
                if self.db.execute("SELECT COUNT(*) FROM shoot_location_options WHERE shoot_id=? AND user_id=?",(s["id"],uid)).fetchone()[0]>=20:
                    raise Problem(409,"Лимит 20 вариантов для съемки.")
                self.db.execute("INSERT OR IGNORE INTO shoot_location_options VALUES(?,?,?)",(s["id"],uid,lid))
                self.db.commit()
                self.redirect(f'/shoots/{s["id"]}#location-options')
                return True
            self.db.commit()
            self.redirect(f"/locations/{lid}")
            return True
        if match:=re.fullmatch(r"/shoots/([0-9]{1,18})/locations/([0-9]{1,18})/remove",path):
            self.db.execute("BEGIN IMMEDIATE")
            s=self.shoot(int(match[1]))
            if f.get("confirm")!="1":
                raise Problem(400,"Подтверди удаление варианта.")
            if not self.db.execute("DELETE FROM shoot_location_options WHERE shoot_id=? AND user_id=? AND location_id=?",(s["id"],uid,int(match[2]))).rowcount:
                raise Problem(404,"Вариант не найден.")
            self.db.commit()
            self.redirect(f'/shoots/{s["id"]}#location-options')
            return True
        return False

    def location_options(self,s):
        uid=self.user["id"]
        rows=self.db.execute("""SELECT l.*,u.name owner_name FROM shoot_location_options o
            JOIN locations l ON l.id=o.location_id JOIN users u ON u.id=l.owner
            WHERE o.shoot_id=? AND o.user_id=? ORDER BY l.title,l.id""",(s["id"],uid)).fetchall()
        cards=[]
        for r in rows:
            available=visible(self.db,r,uid) and r["status"]=="active"
            entry=f'<p><a href="/locations/{r["id"]}">{esc(r["title"])}</a> · {esc(price_label(r))}</p>' if available else '<p>Сохраненный вариант сейчас недоступен.</p>'
            if available and s["organizer"]==uid and s["status"] in ("pending","confirmed") and not com.blocked(self.db,s["organizer"],s["recipient"]):
                entry+=f'<a class="pilot-secondary" href="/shoots/{s["id"]}/edit?location={r["id"]}">Предложить это место в условиях</a>'
            entry+=self.form(f'/shoots/{s["id"]}/locations/{r["id"]}/remove','<label><input type="checkbox" name="confirm" value="1" required> Убрать вариант</label>',"Убрать")
            cards.append('<article class="pilot-summary-card">'+entry+'</article>')
        return '<section id="location-options" class="pilot-panel"><h2>Мои варианты локаций</h2><p>Это личный список, не видимый другому участнику или автору карточки. Чтобы предложить место партнеру, организатор меняет условия съемки, которые требуют согласования. Никакого бронирования.</p><a class="pilot-secondary" href="/locations">Подобрать локацию</a><div class="pilot-summary-grid">'+(''.join(cards) or '<p>Вариантов пока нет.</p>')+'</div></section>'

    def proposed_location(self,s,query):
        terms=json.loads(s["terms"])
        if "location" not in query:
            return terms
        lid=query["location"]
        if not re.fullmatch(r"[0-9]{1,18}",lid) or not self.db.execute("SELECT 1 FROM shoot_location_options WHERE shoot_id=? AND user_id=? AND location_id=?",(s["id"],self.user["id"],int(lid))).fetchone():
            raise Problem(404,"Вариант не найден.")
        r=self.get_location(int(lid),active_only=True)
        terms["city"]=r["city"]
        terms["location"]=(r["title"]+(" · "+r["area"] if r["area"] else ""))[:250]
        return terms
