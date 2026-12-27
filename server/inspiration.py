"""Opt-in showcase of existing portfolio series, not private workspace material."""
import re
import hashlib
import json
import time
from server import communication as com, profiles
from server.common import Problem, esc, field, select

SCHEMA="""
CREATE TABLE IF NOT EXISTS inspiration_posts (
 project_id INTEGER PRIMARY KEY REFERENCES portfolio_projects(id) ON DELETE CASCADE,
 published_at INTEGER NOT NULL
);
"""
ALLOWED={"portfolio","editorial"}

def generation(db,project):
    """Bind consent to exactly the current title, description, credits and photo bytes."""
    h=hashlib.sha256(json.dumps(dict(project),ensure_ascii=False,sort_keys=True).encode())
    for row in db.execute("SELECT id,caption,width,height,image FROM portfolio_images WHERE project_id=? ORDER BY id",(project["id"],)):
        im=dict(row); raw=im.pop("image")
        h.update(json.dumps(im,ensure_ascii=False,sort_keys=True).encode())
        h.update(hashlib.sha256(raw).digest())
    return h.hexdigest()

class InspirationViews:
    def inspiration_control(self,project):
        pid=project["id"]
        if project["project_kind"] not in ALLOWED:
            return '<section class="pilot-panel"><h2>Вдохновение</h2><p>Снепы и коммерческие серии в ленту не добавляются.</p></section>'
        published=self.db.execute("SELECT 1 FROM inspiration_posts WHERE project_id=?",(pid,)).fetchone()
        if published:
            return '<section class="pilot-panel"><h2>Вдохновение</h2><p>Серия опубликована в ленте авторизованных участников. Любая правка серии или фото снимает ее с ленты.</p>'+self.form(f"/portfolio/{pid}/inspiration",'<input type="hidden" name="action" value="withdraw">',"Убрать из ленты")+'</section>'
        return '<section class="pilot-panel"><h2>Вдохновение</h2><p>Лента отличается от просмотра отдельного профиля. Публикуй только полностью вымышленные материалы или свои синтетические иллюстрации; не публикуй закрытые брифы и чужие личные данные.</p>'+self.form(f"/portfolio/{pid}/inspiration",f'<input type="hidden" name="action" value="publish"><input type="hidden" name="generation" value="{generation(self.db,project)}"><label><input type="checkbox" name="confirm" value="1" required> Согласен показать всю текущую серию и авторство в ленте участникам пилота.</label>',"Показать в ленте")+'</section>'

    def inspiration_get(self,path,query):
        if path!="/inspiration":
            return False
        uid=self.user["id"]
        kind=query.get("kind","")
        if kind and kind not in ALLOWED:
            raise Problem(400,"Недопустимый раздел.")
        q=query.get("q","")[:100].strip().casefold()
        blocked=com.excluded_people(self.db,uid)
        rows=self.db.execute("""SELECT p.id,p.user_id,p.title,p.description,p.credits,p.project_kind,u.name,u.city,
            (SELECT id FROM portfolio_images i WHERE i.project_id=p.id ORDER BY i.id LIMIT 1) cover
            FROM inspiration_posts f JOIN portfolio_projects p ON p.id=f.project_id JOIN users u ON u.id=p.user_id
            WHERE p.project_kind IN ('portfolio','editorial') ORDER BY f.published_at DESC,p.id DESC""").fetchall()
        cards=[]
        for r in rows:
            if r["user_id"] in blocked or not r["cover"] or kind and r["project_kind"]!=kind:
                continue
            if q and q not in " ".join(r[k] for k in ("title","description","city","name")).casefold():
                continue
            cards.append(f'''<article class="card pilot-person"><img loading="lazy" class="pilot-cover" src="/portfolio/images/{r["cover"]}" alt="{esc(r["title"])}"><div class="card-info"><span class="tag">{esc(profiles.PROJECT_KINDS[r["project_kind"]])}</span><h2><a href="/portfolio/{r["id"]}">{esc(r["title"])}</a></h2><p>{esc(r["name"])} · {esc(r["city"] or "Город не указан")}</p><p>{esc(r["description"][:150])}</p><a class="primary" href="/portfolio/{r["id"]}">Посмотреть серию</a></div></article>''')
            if len(cards)>=60:
                break
        form='<form class="pilot-filters" action="/inspiration" method="get">'+field("q","Поиск по идеям",query.get("q",""),limit=100)+select("kind","Раздел",[("","Все"),("portfolio","Портфолио"),("editorial","Editorial")],kind)+'<button class="primary">Найти</button></form>'
        self.page("Вдохновение",'<p class="pilot-catalog-intro">Только серии, которые авторы отдельно разрешили показать. Здесь нет автоматических публикаций из команд, снепов и коммерческих работ.</p><p><a class="pilot-secondary" href="/portfolio">Мое портфолио</a></p>'+form+'<div class="grid">'+(''.join(cards) or '<p class="empty">В ленте пока нет подходящих серий. Можно добровольно показать свою серию из портфолио.</p>')+'</div>')
        return True

    def inspiration_post(self,path,f):
        m=re.fullmatch(r"/portfolio/([0-9]{1,18})/inspiration",path)
        if not m:
            return False
        pid=int(m[1])
        self.db.execute("BEGIN IMMEDIATE")
        row=self.get_project(pid)
        if row["user_id"]!=self.user["id"]:
            raise Problem(404,"Серия не найдена.")
        if f.get("action")=="withdraw":
            self.db.execute("DELETE FROM inspiration_posts WHERE project_id=?",(pid,))
        elif f.get("action")=="publish":
            if f.get("confirm")!="1" or row["project_kind"] not in ALLOWED:
                raise Problem(400,"Нужно явное согласие и подходящий раздел серии.")
            if f.get("generation")!=generation(self.db,row):
                raise Problem(409,"Серия изменилась. Открой ее снова и проверь материалы.")
            if not self.db.execute("SELECT 1 FROM portfolio_images WHERE project_id=?",(pid,)).fetchone():
                raise Problem(400,"Сначала добавь хотя бы одно тестовое изображение.")
            self.db.execute("INSERT OR IGNORE INTO inspiration_posts VALUES(?,?)",(pid,int(time.time())))
        else:
            raise Problem(400,"Неизвестное действие.")
        self.db.commit()
        self.redirect(f"/portfolio/{pid}")
        return True
