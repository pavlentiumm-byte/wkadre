"""Professional profile, service and portfolio routes."""
import json
import re
import time
from server import profiles, communication as com, design, settings_views
from server.common import Problem, ROLES, esc, field, select

class ProfileViews:
    def own_profile(self):
        """Read-only owner view; edit controls link to existing protected routes."""
        u=self.user
        uid=u["id"]
        cover=profiles.profile_cover(self.db,uid)
        media=(f'<img class="own-profile-photo" src="/portfolio/images/{cover["id"]}" alt="Работа из портфолио">' if cover else
               f'<div class="own-profile-placeholder" aria-label="Обложка не выбрана">{esc(u["name"][:1].upper())}</div>')
        rate=f'от {u["rate"]} ₽/час' if u["rate"] is not None else "Цена обсуждается"
        tfp='<span class="tag">TFP</span>' if u["tfp"] else ""
        projects=self.db.execute("SELECT id,title,description,credits,project_kind FROM portfolio_projects WHERE user_id=? ORDER BY id DESC",(uid,)).fetchall()
        services=self.db.execute("SELECT id,title,description,price,duration FROM services WHERE user_id=? ORDER BY id DESC",(uid,)).fetchall()
        details=profiles.get_details(self.db,uid,u["role"])
        fields=profiles.fields_for(u["role"])
        detail_rows=''.join(f'<dt>{esc(fields[k][0])}</dt><dd>{esc(v)}</dd>' for k,v in details.items())
        work=''.join(self.project_card(row) for row in projects) or '<p class="own-profile-empty">Добавь свою первую тестовую серию, чтобы показать стиль работы.</p>'
        pricing=''.join(self.service_card(row) for row in services) or '<p class="own-profile-empty">Услуги пока не добавлены. Можно указать отдельные форматы съемки и стоимость.</p>'
        return f"""
        <div class="own-profile">
          <section class="pilot-panel own-profile-hero" id="profile-basics">
            <div class="own-profile-media">{media}<a class="pilot-secondary" href="/portfolio">Настроить обложку</a></div>
            <div class="own-profile-identity">
              <span class="own-profile-kicker">ЛИЧНАЯ СТРАНИЦА · ТЕСТОВЫЙ РЕЖИМ</span>
              <h2>{esc(u["name"])}</h2>
              <p class="own-profile-role">{esc(u["role"])} · {esc(u["city"] or "Город не указан")}</p>
              <div class="pilot-profile-tags"><span class="tag">{esc(rate)}</span>{tfp}</div>
              <p class="own-profile-specialty">{esc(u["specialties"] or "Специализация пока не указана")}</p>
              <p class="pilot-text">{esc(u["bio"] or "Расскажи о себе, своем стиле и проектах.")}</p>
              <div class="own-profile-actions"><a class="primary" href="/profile/edit">Редактировать профиль</a><a class="pilot-secondary" href="/calendar#availability">Моя доступность</a></div>
            </div>
          </section>
          <div class="own-profile-overview"><div>
            <section class="pilot-panel own-profile-section"><div class="own-profile-heading"><h2>Портфолио и снепы <small>{len(projects)}</small></h2><a class="pilot-secondary" href="/portfolio">Управлять</a></div><div class="own-profile-work">{work}</div></section>
            <section class="pilot-panel own-profile-section"><div class="own-profile-heading"><h2>Услуги и цены <small>{len(services)}</small></h2><a class="pilot-secondary" href="/services">Управлять</a></div><div class="own-profile-work">{pricing}</div></section>
          </div><div class="own-profile-side">
            <section class="pilot-panel own-profile-section" id="professional-details"><div class="own-profile-heading"><h2>Профессиональные параметры</h2><a class="pilot-secondary" href="/profile/edit#professional-details">Изменить</a></div>{('<dl class="pilot-terms">'+detail_rows+'</dl>') if detail_rows else '<p class="own-profile-empty">Заполни параметры своей профессии.</p>'}</section>
            {settings_views.public_links(self.db,uid,uid)}
            <section class="pilot-panel own-profile-section"><h2>Управление</h2><div class="own-profile-actions"><a class="pilot-secondary" href="/settings">Настройки</a><a class="pilot-secondary" href="/locations/mine">Мои локации</a></div></section>
          </div></div>
          {self.received_reviews(uid)}
          <details class="own-profile-guidance"><summary>Подсказки по заполнению профиля</summary>{design.profile_checklist(self.db,u)}</details>
        </div>"""

    def own_profile_edit(self):
        u=self.user
        profile=(field("name","Псевдоним",u["name"],required=True,limit=80)
                 +select("role","Профессия",[(r,r) for r in ROLES],u["role"])
                 +field("city","Город",u["city"],limit=100)
                 +field("specialties","Жанры и специализация",u["specialties"],limit=200)
                 +field("bio","О себе",u["bio"],"textarea",limit=2000)
                 +field("rate","Стоимость в ₽/час",u["rate"] if u["rate"] is not None else "",limit=9)
                 +f'<label><input type="checkbox" name="tfp" value="1"{" checked" if u["tfp"] else ""}> Готовность к TFP</label>')
        details=profiles.get_details(self.db,u["id"],u["role"])
        detail_form=f'<input type="hidden" name="details_role" value="{esc(u["role"])}">'+''.join(field("detail_"+k,label,details.get(k,""),limit=limit) for k,(label,limit,bounds) in profiles.fields_for(u["role"]).items())
        return ('<div class="own-profile"><p><a class="pilot-secondary" href="/profile">← Вернуться к профилю</a></p>'
                '<section class="pilot-panel" id="profile-basics"><h2>Основная информация</h2>'+self.form("/profile",profile)+'</section>'
                '<section class="pilot-panel" id="professional-details"><h2>Профессиональные параметры</h2><p>Параметры сохраняются отдельно для каждой профессии. Если меняешь профессию, сначала сохрани основной профиль.</p>'+self.form("/profile/details",detail_form)+'</section>'
                '<section class="pilot-panel"><h2>Фото и работы</h2><div class="own-profile-actions"><a class="pilot-secondary" href="/portfolio">Портфолио, снепы и обложка</a><a class="pilot-secondary" href="/services">Услуги и цены</a></div></section></div>')

    def professional_show(self,p):
        details=profiles.get_details(self.db,p["id"],p["role"])
        detail_rows=''.join(f'<dt>{esc(profiles.fields_for(p["role"])[k][0])}</dt><dd>{esc(v)}</dd>' for k,v in details.items())
        data=f'<div class="pilot-panel"><h2>Профессиональные параметры</h2><dl class="pilot-terms">{detail_rows}</dl></div>' if detail_rows else ""
        services=self.db.execute("SELECT id,title,description,price,duration FROM services WHERE user_id=? ORDER BY id DESC",(p["id"],)).fetchall()
        service_html=''.join(self.service_card(s) for s in services)
        if service_html:
            data+='<div class="pilot-panel"><h2>Услуги и цены</h2>'+service_html+'</div>'
        projects=self.db.execute("SELECT id,title,description,credits,project_kind FROM portfolio_projects WHERE user_id=? ORDER BY id DESC",(p["id"],)).fetchall()
        if projects:
            data+='<div class="pilot-panel"><h2>Портфолио</h2>'+"".join(self.project_card(row) for row in projects)+'</div>'
        return data

    def service_card(self,s,owner=False):
        price=f'{s["price"]} ₽' if s["price"] is not None else "Цена обсуждается"
        duration=f' · {s["duration"]} мин.' if s["duration"] is not None else ""
        actions=self.form(f'/services/{s["id"]}/delete','<label><input type="checkbox" name="confirm" value="1" required> Удалить услугу</label>',"Удалить") if owner else ""
        edit=f'<a class="pilot-secondary" href="/services/{s["id"]}/edit">Изменить</a>' if owner else ""
        return f'<article class="pilot-service"><h3>{esc(s["title"])}</h3><p>{esc(price+duration)}</p><p class="pilot-text">{esc(s["description"])}</p>{edit}{actions}</article>'

    def project_card(self,row,owner=False):
        images=self.db.execute("SELECT id,caption,width,height FROM portfolio_images WHERE project_id=? ORDER BY id",(row["id"],)).fetchall()
        gallery=''.join(f'<figure><img loading="lazy" src="/portfolio/images/{im["id"]}" alt="{esc(im["caption"] or row["title"])}"><figcaption>{esc(im["caption"])}</figcaption></figure>' for im in images[:3])
        actions=f'<a class="pilot-secondary" href="/portfolio/{row["id"]}">Открыть серию ({len(images)})</a>'
        return f'<article class="pilot-service"><span class="tag">{esc(profiles.PROJECT_KINDS[row["project_kind"]])}</span><h3>{esc(row["title"])}</h3><p class="pilot-text">{esc(row["description"])}</p><p>{esc(row["credits"])}</p><div class="pilot-gallery">{gallery}</div>{actions}</article>'

    def get_project(self,pid):
        row=self.db.execute("SELECT id,user_id,title,description,credits,project_kind FROM portfolio_projects WHERE id=?",(pid,)).fetchone()
        if not row or com.blocked(self.db,self.user["id"],row["user_id"]):
            raise Problem(404,"Серия не найдена.")
        return row

    def service_form(self,row=None):
        d=dict(row) if row else {}
        return (field("title","Название услуги",d.get("title",""),required=True,limit=100)
                +field("description","Описание и условия",d.get("description",""),kind="textarea",limit=1000)
                +field("price","Цена, ₽ (или оставить пустой)",d.get("price") if d.get("price") is not None else "",limit=9)
                +field("duration","Длительность, мин.",d.get("duration") if d.get("duration") is not None else "",limit=4))

    def project_form(self, row=None):
        d=dict(row) if row else {}
        return (field("title","Название серии",d.get("title",""),required=True,limit=100)
                +select("kind","Раздел",list(profiles.PROJECT_KINDS.items()),d.get("project_kind","portfolio"))
                +field("description","Описание",d.get("description",""),kind="textarea",limit=1000)
                +field("credits","Команда и авторство",d.get("credits",""),limit=400))

    def professional_get(self,path):
        uid=self.user["id"]
        if path=="/services":
            rows=self.db.execute("SELECT * FROM services WHERE user_id=? ORDER BY id DESC",(uid,)).fetchall()
            self.page("Услуги и цены",'<div class="pilot-panel"><h2>Добавить услугу</h2>'+self.form("/services",self.service_form(),"Добавить")+'</div><div class="pilot-panel"><h2>Мои услуги</h2>'+("".join(self.service_card(s,True) for s in rows) or '<p>Пока нет услуг.</p>')+'</div>')
            return True
        if match:=re.fullmatch(r"/services/([0-9]{1,18})/edit",path):
            row=self.db.execute("SELECT * FROM services WHERE id=? AND user_id=?",(int(match[1]),uid)).fetchone()
            if not row:
                raise Problem(404,"Услуга не найдена.")
            self.page("Редактировать услугу",'<div class="pilot-panel">'+self.form(path,self.service_form(row))+'</div>')
            return True
        if path=="/portfolio":
            rows=self.db.execute("SELECT * FROM portfolio_projects WHERE user_id=? ORDER BY id DESC",(uid,)).fetchall()
            cover=profiles.profile_cover(self.db,uid)
            cover_pref=self.db.execute("SELECT image_id FROM profile_covers WHERE user_id=?",(uid,)).fetchone()
            status="Выбрано конкретное фото" if cover_pref and cover_pref["image_id"] else "Обложка скрыта" if cover_pref else "Автоматический выбор"
            cover_card='<section class="pilot-panel"><h2>Обложка профиля</h2><p>В каталоге и профиле показывается только фото из обычной серии, не снепы. Выбери конкретный кадр внутри серии или скрой обложку.</p>'+ (f'<img class="pilot-chosen-cover" loading="lazy" src="/portfolio/images/{cover["id"]}" alt="Текущая обложка">' if cover else '<p>Обложка не отображается.</p>')+f'<p><span class="tag">{status}</span></p>'+self.form("/profile/cover",'<input type="hidden" name="mode" value="auto">',"Выбирать первое фото")+self.form("/profile/cover",'<input type="hidden" name="mode" value="none">',"Скрыть обложку")+'</section>'
            self.page("Мое портфолио",cover_card+'<div class="pilot-panel"><h2>Новая серия</h2><p>До 10 серий, по 8 фотографий в каждой. Используй только вымышленные тестовые фото и собственные изображения.</p>'+self.form("/portfolio",self.project_form(),"Создать серию")+'</div><div class="pilot-panel"><h2>Мои серии</h2>'+("".join(self.project_card(r,True) for r in rows) or '<p>Пока нет серий.</p>')+'</div>')
            return True
        if match:=re.fullmatch(r"/portfolio/images/([0-9]{1,18})",path):
            row=self.db.execute("SELECT i.image,p.user_id FROM portfolio_images i JOIN portfolio_projects p ON p.id=i.project_id WHERE i.id=?",(int(match[1]),)).fetchone()
            if not row or com.blocked(self.db,uid,row["user_id"]):
                raise Problem(404,"Фото не найдено.")
            self.send_content(200,row["image"],"image/jpeg")
            return True
        if match:=re.fullmatch(r"/portfolio/([0-9]{1,18})",path):
            row=self.get_project(int(match[1]))
            owner=row["user_id"]==uid
            images=self.db.execute("SELECT id,caption,width,height FROM portfolio_images WHERE project_id=? ORDER BY id",(row["id"],)).fetchall()
            gallery=""
            for im in images:
                controls=self.form(f'/portfolio/images/{im["id"]}/delete','<label><input type="checkbox" name="confirm" required value="1"> Удалить фото</label>',"Удалить") if owner else ""
                if owner and row["project_kind"]!="snaps":
                    current=self.db.execute("SELECT image_id FROM profile_covers WHERE user_id=?",(uid,)).fetchone()
                    controls+= ('<p class="tag">Выбрана обложкой</p>' if current and current["image_id"]==im["id"] else self.form("/profile/cover",f'<input type="hidden" name="mode" value="image"><input type="hidden" name="image" value="{im["id"]}">',"Сделать обложкой"))
                gallery+=f'<figure><img loading="lazy" src="/portfolio/images/{im["id"]}" alt="{esc(im["caption"] or row["title"])}"><figcaption>{esc(im["caption"])}</figcaption>{controls}</figure>'
            actions=""
            if owner:
                actions='<div class="pilot-panel"><h2>Редактировать серию</h2>'+self.form(f'/portfolio/{row["id"]}/edit',self.project_form(row))+'</div>'
                actions+=f'<div class="pilot-panel"><h2>Добавить фото</h2><p>JPEG, PNG, WebP до 8 МБ и 20 Мп. Фото автоматически уменьшается и очищается от метаданных.</p><form class="pilot-form" action="/portfolio/{row["id"]}/upload" method="post" enctype="multipart/form-data"><input type="hidden" name="csrf" value="{esc(self.csrf)}"><label class="form-label">Фото<input type="file" name="photo" accept="image/jpeg,image/png,image/webp" required></label>{field("caption","Подпись",limit=200)}<button class="primary">Загрузить</button></form></div>'
                actions+=self.inspiration_control(row)
                actions+='<div class="pilot-panel">'+self.form(f'/portfolio/{row["id"]}/delete','<label><input type="checkbox" name="confirm" required value="1"> Удалить серию со всеми фото</label>',"Удалить серию")+'</div>'
            self.page(row["title"],f'<div class="pilot-panel"><span class="tag">{esc(profiles.PROJECT_KINDS[row["project_kind"]])}</span><p class="pilot-text">{esc(row["description"])}</p><p>{esc(row["credits"])}</p><div class="pilot-gallery">{gallery}</div></div>{actions}')
            return True
        return False

    def professional_post(self,path,f):
        uid=self.user["id"]
        if path=="/profile/cover":
            self.db.execute("BEGIN IMMEDIATE")
            mode=f.get("mode","")
            if mode=="auto":
                self.db.execute("DELETE FROM profile_covers WHERE user_id=?",(uid,))
            elif mode in ("none","image"):
                iid=None
                if mode=="image":
                    raw=f.get("image","")
                    if not re.fullmatch(r"[0-9]{1,18}",raw):
                        raise Problem(400,"Укажи фото.")
                    iid=int(raw)
                    if not self.db.execute("""SELECT 1 FROM portfolio_images i JOIN portfolio_projects p ON p.id=i.project_id
                        WHERE i.id=? AND p.user_id=? AND p.project_kind!='snaps'""",(iid,uid)).fetchone():
                        raise Problem(404,"Фото недоступно для обложки.")
                self.db.execute("INSERT INTO profile_covers(user_id,image_id) VALUES(?,?) ON CONFLICT(user_id) DO UPDATE SET image_id=excluded.image_id",(uid,iid))
            else:
                raise Problem(400,"Укажи режим обложки.")
            self.db.commit()
            self.redirect("/portfolio")
            return True
        if path=="/profile/details":
            if f.get("details_role",self.user["role"])!=self.user["role"]:
                raise Problem(409,"Профессия изменилась. Обнови профиль перед сохранением параметров.")
            d=profiles.validate_details(self.user["role"],f)
            self.db.execute("INSERT INTO professional_details VALUES (?,?,?) ON CONFLICT(user_id,role) DO UPDATE SET fields=excluded.fields",(uid,self.user["role"],json.dumps(d,ensure_ascii=False)))
            self.db.commit()
            self.redirect("/profile")
            return True
        if path=="/services" or re.fullmatch(r"/services/([0-9]{1,18})/(edit|delete)",path):
            match=re.fullmatch(r"/services/([0-9]{1,18})/(edit|delete)",path)
            self.db.execute("BEGIN IMMEDIATE")
            if match:
                sid=int(match[1])
                row=self.db.execute("SELECT * FROM services WHERE id=? AND user_id=?",(sid,uid)).fetchone()
                if not row:
                    raise Problem(404,"Услуга не найдена.")
                if match[2]=="delete":
                    if f.get("confirm")!="1":
                        raise Problem(400,"Подтверди удаление.")
                    self.db.execute("DELETE FROM services WHERE id=? AND user_id=?",(sid,uid))
                    self.db.commit()
                    self.redirect("/services")
                    return True
            elif self.db.execute("SELECT count(*) FROM services WHERE user_id=?",(uid,)).fetchone()[0]>=10:
                raise Problem(400,"Максимум 10 услуг.")
            title=profiles.valid_text(f.get("title",""),"Название",100,True)
            description=profiles.valid_text(f.get("description",""),"Описание",1000)
            price=profiles.optional_int(f.get("price","").strip(),"Цена",0,999999999)
            duration=profiles.optional_int(f.get("duration","").strip(),"Длительность",15,1440)
            if match:
                self.db.execute("UPDATE services SET title=?,description=?,price=?,duration=? WHERE id=? AND user_id=?",(title,description,price,duration,sid,uid))
            else:
                self.db.execute("INSERT INTO services(user_id,title,description,price,duration,created_at) VALUES (?,?,?,?,?,?)",(uid,title,description,price,duration,int(time.time())))
            self.db.commit()
            self.redirect("/services")
            return True
        if path=="/portfolio" or re.fullmatch(r"/portfolio/([0-9]{1,18})/(edit|delete|upload)",path):
            match=re.fullmatch(r"/portfolio/([0-9]{1,18})/(edit|delete|upload)",path)
            self.db.execute("BEGIN IMMEDIATE")
            if match:
                pid=int(match[1])
                row=self.get_project(pid)
                if row["user_id"]!=uid:
                    raise Problem(404,"Серия не найдена.")
                if match[2]=="delete":
                    if f.get("confirm")!="1":
                        raise Problem(400,"Подтверди удаление серии.")
                    self.db.execute("DELETE FROM portfolio_projects WHERE id=? AND user_id=?",(pid,uid))
                    self.db.commit()
                    self.redirect("/portfolio")
                    return True
                if match[2]=="upload":
                    if not isinstance(f.get("photo"),bytes):
                        raise Problem(400,"Выбери фото.")
                    if self.db.execute("SELECT count(*) FROM portfolio_images WHERE project_id=?",(pid,)).fetchone()[0]>=8:
                        raise Problem(400,"Максимум 8 фотографий в серии.")
                    caption=profiles.valid_text(f.get("caption",""),"Подпись",200)
                    encoded,width,height=profiles.normalize_image(f["photo"])
                    current=self.db.execute("SELECT COALESCE(SUM(length(i.image)),0) FROM portfolio_images i JOIN portfolio_projects p ON p.id=i.project_id WHERE p.user_id=?",(uid,)).fetchone()[0]
                    if current+len(encoded)>profiles.MAX_USER_BYTES:
                        raise Problem(400,"Достигнут лимит хранения 15 МБ.")
                    self.db.execute("DELETE FROM inspiration_posts WHERE project_id=?",(pid,))
                    self.db.execute("INSERT INTO portfolio_images(project_id,image,width,height,caption,created_at) VALUES (?,?,?,?,?,?)",(pid,encoded,width,height,caption,int(time.time())))
                    self.db.commit()
                    self.redirect(f"/portfolio/{pid}")
                    return True
            elif self.db.execute("SELECT count(*) FROM portfolio_projects WHERE user_id=?",(uid,)).fetchone()[0]>=10:
                raise Problem(400,"Максимум 10 серий.")
            title=profiles.valid_text(f.get("title",""),"Название",100,True)
            description=profiles.valid_text(f.get("description",""),"Описание",1000)
            credits=profiles.valid_text(f.get("credits",""),"Команда",400)
            kind=f.get("kind","")
            if kind not in profiles.PROJECT_KINDS:
                raise Problem(400,"Укажи раздел портфолио.")
            if match:
                self.db.execute("DELETE FROM inspiration_posts WHERE project_id=?",(pid,))
                self.db.execute("UPDATE portfolio_projects SET title=?,description=?,credits=?,project_kind=? WHERE id=? AND user_id=?",(title,description,credits,kind,pid,uid))
                if kind=="snaps":
                    self.db.execute("UPDATE profile_covers SET image_id=NULL WHERE user_id=? AND image_id IN (SELECT id FROM portfolio_images WHERE project_id=?)",(uid,pid))
            else:
                cursor=self.db.execute("INSERT INTO portfolio_projects(user_id,title,description,credits,project_kind,created_at) VALUES (?,?,?,?,?,?)",(uid,title,description,credits,kind,int(time.time())))
                pid=cursor.lastrowid
            self.db.commit()
            self.redirect(f"/portfolio/{pid}")
            return True
        if match:=re.fullmatch(r"/portfolio/images/([0-9]{1,18})/delete",path):
            iid=int(match[1])
            self.db.execute("BEGIN IMMEDIATE")
            row=self.db.execute("SELECT i.project_id FROM portfolio_images i JOIN portfolio_projects p ON p.id=i.project_id WHERE i.id=? AND p.user_id=?",(iid,uid)).fetchone()
            if not row:
                raise Problem(404,"Фото не найдено.")
            if f.get("confirm")!="1":
                raise Problem(400,"Подтверди удаление.")
            self.db.execute("DELETE FROM inspiration_posts WHERE project_id=?",(row["project_id"],))
            self.db.execute("DELETE FROM portfolio_images WHERE id=?",(iid,))
            self.db.commit()
            self.redirect(f'/portfolio/{row["project_id"]}')
            return True
        return False

