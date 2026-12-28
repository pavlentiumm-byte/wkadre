"""Private, explicitly saved catalog searches and named candidate collections."""
import json
import re
from urllib.parse import urlencode
from server import communication as com, profiles
from server.common import Problem, ROLES, esc, field, select

SCHEMA="""
CREATE TABLE IF NOT EXISTS saved_searches(
 id INTEGER PRIMARY KEY, owner INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
 title TEXT NOT NULL, filters TEXT NOT NULL, UNIQUE(owner,title)
);
CREATE TABLE IF NOT EXISTS candidate_collections(
 id INTEGER PRIMARY KEY, owner INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
 title TEXT NOT NULL, UNIQUE(owner,title)
);
CREATE TABLE IF NOT EXISTS collection_members(
 collection_id INTEGER NOT NULL REFERENCES candidate_collections(id) ON DELETE CASCADE,
 person INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
 PRIMARY KEY(collection_id,person)
);
"""
KEYS=("q","role","city","max_rate","min_height","max_turnaround","sort","tfp")
MAX_SAVED=20
MAX_MEMBERS=100

def normalized_filters(values):
    out={k:values.get(k,"").strip() for k in KEYS}
    if len(out["q"])>100 or len(out["city"])>100 or (out["role"] and out["role"] not in ROLES):
        raise Problem(400,"Проверь поисковые фильтры.")
    if out["sort"] not in ("","recommended") or out["tfp"] not in ("","1"):
        raise Problem(400,"Проверь порядок и формат поиска.")
    for key,label,lo,hi in (("max_rate","Цена",0,999999999),("min_height","Рост",100,230),("max_turnaround","Срок обработки",1,180)):
        profiles.optional_int(out[key],label,lo,hi)
    if out["min_height"] and out["role"]!="Модель" or out["max_turnaround"] and out["role"] not in ("Фотограф","Видеограф"):
        raise Problem(400,"Профессиональный фильтр не соответствует выбранной роли.")
    return {k:v for k,v in out.items() if v}

def hidden_filters(values):
    return "".join(f'<input type="hidden" name="filter_{esc(k)}" value="{esc(v)}">' for k,v in values.items())

class DiscoveryViews:
    def saved_search_panel(self,query):
        # This is not tracking history: nothing is persisted before an explicit POST.
        try:
            filters=normalized_filters(query)
        except (Problem,ValueError):
            return ""
        if not filters:
            return '<p><a class="pilot-secondary" href="/saved-searches">Мои поиски</a></p>'
        return '<details class="pilot-panel pilot-save-search"><summary>Сохранить текущие фильтры</summary><p>Только для тебя. Дата, время и длительность доступности не сохраняются; при новом поиске выбери их заново. Не вводи личные сведения в название или запрос.</p>'+self.form("/saved-searches",hidden_filters(filters)+field("title","Название поиска",required=True,limit=60),"Сохранить поиск")+'<p><a class="pilot-secondary" href="/saved-searches">Мои поиски</a></p></details>'

    def collection_row(self,cid):
        row=self.db.execute("SELECT id,title FROM candidate_collections WHERE id=? AND owner=?",(cid,self.user["id"])).fetchone()
        if not row:
            raise Problem(404,"Подборка не найдена.")
        return row

    def available_person(self,pid):
        row=self.db.execute("SELECT id,name,role,city FROM users WHERE id=? AND id!=?",(pid,self.user["id"])).fetchone()
        if not row or com.blocked(self.db,self.user["id"],pid):
            raise Problem(404,"Профиль недоступен.")
        return row

    def collection_people(self,cid):
        return [r for r in self.db.execute("""SELECT u.id,u.name,u.role,u.city FROM collection_members m JOIN users u ON u.id=m.person
             WHERE m.collection_id=? ORDER BY u.name,u.id""",(cid,)) if not com.blocked(self.db,self.user["id"],r["id"])]

    def discovery_get(self,path):
        uid=self.user["id"]
        if path=="/saved-searches":
            rows=self.db.execute("SELECT * FROM saved_searches WHERE owner=? ORDER BY id DESC",(uid,)).fetchall()
            cards="".join(f'<article class="pilot-service"><h2>{esc(r["title"])}</h2><a class="primary" href="/saved-searches/{r["id"]}">Открыть поиск</a>'+self.form(f'/saved-searches/{r["id"]}/delete','<label><input type="checkbox" name="confirm" value="1" required> Удалить сохраненный поиск</label>',"Удалить")+'</article>' for r in rows)
            self.page("Мои поиски",'<section class="pilot-panel"><p>Здесь только твои явно сохраненные фильтры; результаты всегда рассчитываются заново. Уведомления и рассылки не создаются.</p><a class="primary" href="/catalog">Новый поиск</a>'+(cards or '<p>Нет сохраненных поисков.</p>')+'</section>')
            return True
        if match:=re.fullmatch(r"/saved-searches/([0-9]{1,18})",path):
            row=self.db.execute("SELECT filters FROM saved_searches WHERE id=? AND owner=?",(int(match[1]),uid)).fetchone()
            if not row:
                raise Problem(404,"Поиск не найден.")
            self.redirect("/catalog?"+urlencode(normalized_filters(json.loads(row["filters"]))))
            return True
        if path=="/collections":
            rows=self.db.execute("SELECT id,title FROM candidate_collections WHERE owner=? ORDER BY id DESC",(uid,)).fetchall()
            cards="".join(f'<article class="pilot-summary-card"><h2>{esc(r["title"])}</h2><p>Доступных профилей: {len(self.collection_people(r["id"]))}</p><a class="primary" href="/collections/{r["id"]}">Открыть подборку</a></article>' for r in rows)
            self.page("Мои подборки",'<section class="pilot-panel"><p>Личные рабочие списки для идей и проектов. Люди не получают уведомление, если ты их добавишь. Списки не являются командой или приглашением.</p>'+self.form("/collections",field("title","Название подборки",required=True,limit=60),"Создать подборку")+'<p><a class="pilot-secondary" href="/catalog">Найти специалистов</a></p></section><div class="pilot-summary-grid">'+(cards or '<p>Подборок пока нет.</p>')+'</div>')
            return True
        if match:=re.fullmatch(r"/collections/([0-9]{1,18})",path):
            c=self.collection_row(int(match[1]))
            cards=""
            for p in self.collection_people(c["id"]):
                cards+=f'<article class="pilot-summary-card"><h3><a href="/people/{p["id"]}">{esc(p["name"])}</a></h3><p>{esc(p["role"])} · {esc(p["city"] or "Город не указан")}</p><a class="pilot-secondary" href="/people/{p["id"]}/invite">Предложить съемку</a>'+self.form(f'/collections/{c["id"]}/members/{p["id"]}/remove',"","Убрать из подборки")+'</article>'
            self.page(c["title"],'<p><span class="tag">Только ты</span> <a class="pilot-secondary" href="/collections">Все подборки</a> <a class="pilot-secondary" href="/catalog">Добавить из каталога</a></p><div class="pilot-summary-grid">'+(cards or '<p>Нет доступных добавленных профилей.</p>')+'</div><section class="pilot-panel">'+self.form(f'/collections/{c["id"]}/delete','<label><input type="checkbox" name="confirm" required value="1"> Удалить подборку</label>',"Удалить подборку")+'</section>')
            return True
        if match:=re.fullmatch(r"/people/([0-9]{1,18})/collection",path):
            p=self.available_person(int(match[1]))
            rows=self.db.execute("""SELECT c.id,c.title,EXISTS(SELECT 1 FROM collection_members m
                WHERE m.collection_id=c.id AND m.person=?) included FROM candidate_collections c WHERE c.owner=? ORDER BY c.id DESC""",(p["id"],uid)).fetchall()
            choices=[(r["id"],r["title"]) for r in rows if not r["included"]]
            existing="".join(f'<li>{esc(r["title"])}</li>' for r in rows if r["included"])
            body=f'<p><a href="/people/{p["id"]}">{esc(p["name"])}</a> · {esc(p["role"])}</p><p>Только для тебя, без приглашения и уведомлений.</p>'
            if existing: body+='<p>Уже в подборках:</p><ul>'+existing+'</ul>'
            if choices: body+=self.form(path,select("collection","Подборка",choices),"Добавить")
            body+='<h2>Новая подборка</h2>'+self.form(path,field("title","Название",required=True,limit=60),"Создать и добавить")+'<p><a class="pilot-secondary" href="/collections">Мои подборки</a> <a class="pilot-secondary" href="/catalog">Назад в каталог</a></p>'
            self.page("В рабочую подборку",'<section class="pilot-panel">'+body+'</section>')
            return True
        return False

    def new_collection(self,title):
        uid=self.user["id"]
        if self.db.execute("SELECT COUNT(*) FROM candidate_collections WHERE owner=?",(uid,)).fetchone()[0]>=MAX_SAVED:
            raise Problem(400,"Максимум 20 подборок.")
        if self.db.execute("SELECT 1 FROM candidate_collections WHERE owner=? AND title=?",(uid,title)).fetchone():
            raise Problem(409,"Подборка с таким названием уже есть.")
        return self.db.execute("INSERT INTO candidate_collections(owner,title) VALUES(?,?)",(uid,title)).lastrowid

    def discovery_post(self,path,f):
        uid=self.user["id"]
        if path=="/saved-searches":
            if set(f)-{"filter_"+k for k in KEYS}-{"csrf","title"}:
                raise Problem(400,"В поиск можно сохранить только текущие фильтры.")
            title=profiles.valid_text(f.get("title",""),"Название поиска",60,True)
            filters=normalized_filters({k:f.get("filter_"+k,"") for k in KEYS})
            if not filters:
                raise Problem(400,"Сначала выбери фильтры.")
            self.db.execute("BEGIN IMMEDIATE")
            if self.db.execute("SELECT COUNT(*) FROM saved_searches WHERE owner=?",(uid,)).fetchone()[0]>=MAX_SAVED:
                raise Problem(400,"Максимум 20 сохраненных поисков.")
            if self.db.execute("SELECT 1 FROM saved_searches WHERE owner=? AND title=?",(uid,title)).fetchone():
                raise Problem(409,"Поиск с этим названием уже существует.")
            self.db.execute("INSERT INTO saved_searches(owner,title,filters) VALUES(?,?,?)",(uid,title,json.dumps(filters,ensure_ascii=False)))
            self.db.commit()
            self.redirect("/saved-searches")
            return True
        if match:=re.fullmatch(r"/saved-searches/([0-9]{1,18})/delete",path):
            self.db.execute("BEGIN IMMEDIATE")
            if f.get("confirm")!="1":
                raise Problem(400,"Подтверди удаление.")
            if not self.db.execute("DELETE FROM saved_searches WHERE id=? AND owner=?",(int(match[1]),uid)).rowcount:
                raise Problem(404,"Поиск не найден.")
            self.db.commit()
            self.redirect("/saved-searches")
            return True
        if path=="/collections":
            title=profiles.valid_text(f.get("title",""),"Название",60,True)
            self.db.execute("BEGIN IMMEDIATE")
            cid=self.new_collection(title)
            self.db.commit()
            self.redirect(f"/collections/{cid}")
            return True
        if match:=re.fullmatch(r"/people/([0-9]{1,18})/collection",path):
            self.db.execute("BEGIN IMMEDIATE")
            p=self.available_person(int(match[1]))
            if f.get("collection"):
                if not re.fullmatch(r"[0-9]{1,18}",f["collection"]) or f.get("title"):
                    raise Problem(400,"Выбери один способ добавления.")
                cid=self.collection_row(int(f["collection"]))["id"]
            else:
                cid=self.new_collection(profiles.valid_text(f.get("title",""),"Название",60,True))
            if not self.db.execute("SELECT 1 FROM collection_members WHERE collection_id=? AND person=?",(cid,p["id"])).fetchone():
                if self.db.execute("SELECT COUNT(*) FROM collection_members WHERE collection_id=?",(cid,)).fetchone()[0]>=MAX_MEMBERS:
                    raise Problem(400,"Максимум 100 профилей в подборке.")
                self.db.execute("INSERT INTO collection_members(collection_id,person) VALUES(?,?)",(cid,p["id"]))
            self.db.commit()
            self.redirect(f"/collections/{cid}")
            return True
        if match:=re.fullmatch(r"/collections/([0-9]{1,18})/(delete|members/([0-9]{1,18})/remove)",path):
            self.db.execute("BEGIN IMMEDIATE")
            cid=self.collection_row(int(match[1]))["id"]
            if match[2]=="delete":
                if f.get("confirm")!="1":
                    raise Problem(400,"Подтверди удаление.")
                self.db.execute("DELETE FROM candidate_collections WHERE id=? AND owner=?",(cid,uid))
                destination="/collections"
            else:
                self.db.execute("DELETE FROM collection_members WHERE collection_id=? AND person=?",(cid,int(match[3])))
                destination=f"/collections/{cid}"
            self.db.commit()
            self.redirect(destination)
            return True
        return False
