"""Authenticated casting and application routes."""
import json
import re
import time
from datetime import date
from server.pilot_clock import pilot_today
from server import profiles, castings, briefs, communication as com
from server.common import Problem, ROLES, FORMATS, STATES, FIELDS, LABELS, esc, field, select, validate_terms

class CastingViews:
    def casting_row(self,cid):
        row=self.db.execute("SELECT c.*,u.name owner_name FROM castings c JOIN users u ON u.id=c.owner WHERE c.id=?",(cid,)).fetchone()
        if not row:
            raise Problem(404,"Кастинг не найден.")
        return row

    def casting_form(self,terms=None,roles=None,deadline=""):
        t=terms or {"format":"discuss","currency":"RUB","duration":"60"}
        out=briefs.brief_fields(t,casting=True,deadline=deadline)
        pairs=list((roles or {}).items())
        out+='<h3>Кого ищем</h3><p>До четырех разных профессий, от 1 до 10 мест в каждой.</p>'
        for i in range(1,5):
            r,n=pairs[i-1] if i<=len(pairs) else ("","")
            out+='<div class="pilot-slot">'+select(f"role_{i}",f"Профессия {i}",[("","Не выбрана")]+[(r,r) for r in ROLES],r)+field(f"count_{i}","Количество мест",n,limit=2)+'</div>'
        return out

    def casting_terms(self,f,old_deadline=None):
        slots=castings.validate_role_slots(f,ROLES)
        terms=validate_terms(dict(f,role=next(iter(slots))))
        terms.pop("role")
        deadline=castings.validate_deadline(f.get("deadline",""),terms["date"],old_deadline)
        return terms,slots,deadline

    def casting_card(self,c):
        t=json.loads(c["terms"])
        free=castings.open_slots(self.db,c["id"])
        status="Открыт" if castings.open_for_applications(c) else "Закрыт"
        tags=' '.join(f'<span class="tag">{esc(r)}: {n} мест</span>' for r,n in free.items())
        return f'<article class="pilot-panel pilot-casting-card" data-filter-city="{esc(t["city"])}" data-filter-roles="{esc("|".join(r for r,n in free.items() if n>0))}" data-filter-format="{esc(t["format"])}"><span class="tag">{status}</span><h2><a href="/castings/{c["id"]}">{esc(t["title"])}</a></h2><p>{esc(t["city"])} · {esc(t["date"])} · {esc(FORMATS[t["format"]])}</p><p>{esc(c["owner_name"])}</p><div class="tags">{tags}</div><p>Отклики до {esc(c["deadline"])}</p><a class="pilot-secondary" href="/castings/{c["id"]}">Открыть кастинг</a></article>'

    def casting_application_label(self,row):
        if row["shoot_id"] and row["shoot_status"] is not None:
            return f'Съемка: {STATES[row["shoot_status"]]}'
        return castings.STATUSES[row["status"]]

    def owner_applications(self,cid):
        return self.db.execute("""SELECT a.*,u.name applicant_name,u.city,u.specialties,u.role current_role,u.tfp,u.rate,
            s.status shoot_status,COALESCE(n.stage,'review') assessment_stage,COALESCE(n.notes,'') assessment_notes
            FROM casting_applications a JOIN users u ON u.id=a.applicant
            LEFT JOIN shoots s ON s.id=a.shoot_id LEFT JOIN casting_assessments n ON n.application_id=a.id
            WHERE a.casting_id=? ORDER BY a.id DESC""",(cid,)).fetchall()

    def compare_candidates(self,c,query):
        uid=self.user["id"]
        if c["owner"]!=uid:
            raise Problem(404,"Кастинг не найден.")
        eligible=[a for a in self.owner_applications(c["id"]) if a["status"]=="applied" and not com.blocked(self.db,uid,a["applicant"])]
        options=[("","Не выбран")]+[(a["id"],a["applicant_name"]+" · "+a["role"]) for a in eligible]
        chosen=[query.get(f"candidate_{i}","") for i in range(1,5)]
        ids=[int(v) for v in chosen if re.fullmatch(r"[0-9]{1,18}",v)]
        if any(v and not re.fullmatch(r"[0-9]{1,18}",v) for v in chosen) or (ids and len(ids)!=len(set(ids))):
            raise Problem(400,"Выбери от двух до четырех разных кандидатов.")
        eligible_by_id={a["id"]:a for a in eligible}
        if any(i not in eligible_by_id for i in ids):
            raise Problem(404,"Кандидат недоступен для этого кастинга.")
        if ids and not 2<=len(ids)<=4:
            raise Problem(400,"Выбери от двух до четырех разных кандидатов.")
        fields="".join(select(f"candidate_{i}",f"Кандидат {i}",options,chosen[i-1]) for i in range(1,5))
        body=f'<p><a class="pilot-secondary" href="/castings/{c["id"]}">Вернуться к откликам</a></p><p>Сравниваем только активные отклики и открытые данные профилей. Выбор кандидата для сравнения не отправляет приглашение и не резервирует место.</p><form class="pilot-filters" action="/castings/{c["id"]}/compare" method="get">{fields}<button class="primary">Сравнить</button></form>'
        cards=[]
        for aid in ids:
            a=eligible_by_id[aid]
            info=profiles.get_details(self.db,a["applicant"],a["current_role"])
            labels=profiles.fields_for(a["current_role"])
            public_details="".join(f'<dt>{esc(labels[k][0])}</dt><dd>{esc(v)}</dd>' for k,v in info.items() if k in labels and k in ("height","experience","genres","turnaround","techniques","hair_services","direction","video_genres"))
            rate=f'{a["rate"]} ₽/час' if a["rate"] is not None else "Цена обсуждается"
            portfolio=self.db.execute("SELECT COUNT(*) FROM portfolio_projects WHERE user_id=?",(a["applicant"],)).fetchone()[0]
            cards.append(f'<article class="pilot-panel pilot-candidate-compare"><span class="tag">{esc(a["role"])} · {esc(castings.ASSESSMENTS[a["assessment_stage"]])}</span><h2>{esc(a["applicant_name"])}</h2><dl class="pilot-terms"><dt>Город</dt><dd>{esc(a["city"] or "Не указан")}</dd><dt>Специализация</dt><dd>{esc(a["specialties"] or "Не указана")}</dd><dt>Цена</dt><dd>{esc(rate)}</dd><dt>TFP</dt><dd>{"Да" if a["tfp"] else "Не указано"}</dd><dt>Серий портфолио</dt><dd>{portfolio}</dd>{public_details}</dl><a class="pilot-secondary" href="/people/{a["applicant"]}">Открыть профиль</a></article>')
        self.page("Сравнение кандидатов",body+('<div class="pilot-compare-grid">'+"".join(cards)+'</div>' if cards else '<p>Выбери активных кандидатов для сравнения.</p>'))

    def casting_pipeline(self,c,query):
        uid=self.user["id"]
        cid=c["id"]
        apps=self.owner_applications(cid)
        capacity=castings.roles_for(self.db,cid)
        reserved=castings.reserved(self.db,cid)
        slots=castings.open_slots(self.db,cid)
        actual=castings.open_for_applications(c)
        role=query.get("candidate_role","")
        status=query.get("candidate_status","")
        stage=query.get("candidate_stage","")
        if (role and role not in ROLES) or (status and status not in castings.STATUSES) or (stage and stage not in castings.ASSESSMENTS):
            raise Problem(400,"Некорректный фильтр откликов.")
        stats="".join(f'<article class="pilot-summary-card"><h3>{esc(r)}</h3><p>Откликов на рассмотрении: {sum(a["role"]==r and a["status"]=="applied" for a in apps)}</p><p>Мест: {capacity[r]} · Зарезервировано: {reserved.get(r,0)} · Свободно: {slots[r]}</p></article>' for r in capacity)
        filters=select("candidate_role","Роль",[("","Все")]+[(r,r) for r in ROLES],role)+select("candidate_status","Статус отклика",[("","Все")]+list(castings.STATUSES.items()),status)+select("candidate_stage","Личная пометка",[("","Все")]+list(castings.ASSESSMENTS.items()),stage)
        body=f'<section class="pilot-panel"><h2>Работа с откликами</h2><p>Только для организатора. Личные пометки и заметки не видны кандидатам, не влияют на рейтинг и не резервируют места.</p><div class="pilot-summary-grid">{stats}</div><p><a class="primary" href="/castings/{cid}/compare">Сравнить кандидатов</a></p><form class="pilot-filters" method="get" action="/castings/{cid}">{filters}<button class="primary">Фильтровать отклики</button><a class="pilot-secondary" href="/castings/{cid}">Сбросить</a></form>'
        count=0
        for app in apps:
            if role and app["role"]!=role or status and app["status"]!=status or stage and app["assessment_stage"]!=stage:
                continue
            count+=1
            aid=app["id"]
            blocked=com.blocked(self.db,uid,app["applicant"])
            person=f'<a href="/people/{app["applicant"]}">{esc(app["applicant_name"])}</a>' if not blocked else esc(app["applicant_name"])+" · Профиль недоступен"
            body+=f'<article class="pilot-service pilot-applicant-card"><h3>{person}</h3><p>{esc(app["role"])} · {esc(self.casting_application_label(app))}</p><p class="pilot-text">{esc(app["note"])}</p>'
            if app["status"]=="applied":
                if not blocked:
                    assessment=select("stage","Моя пометка",list(castings.ASSESSMENTS.items()),app["assessment_stage"])+field("notes","Мои заметки (приватно, без личных сведений)",app["assessment_notes"],kind="textarea",limit=1000)
                    hidden=f'<input type="hidden" name="app_revision" value="{app["revision"]}"><input type="hidden" name="revision" value="{c["revision"]}">'
                    body+='<div class="pilot-assessment"><span class="tag">Только организатор</span>'+self.form(f"/castings/{cid}/applications/{aid}/review",hidden+assessment,"Сохранить пометку")+'</div>'
                    if actual and slots.get(app["role"],0)>0:
                        body+=self.form(f"/castings/{cid}/applications/{aid}/invite",hidden,"Предложить съемку")
                # Existing application may be closed even after blocking; no new contact is created.
                body+=self.form(f"/castings/{cid}/applications/{aid}/reject",f'<input type="hidden" name="app_revision" value="{app["revision"]}">',"Отклонить отклик")
            if app["shoot_id"]:
                body+=f'<a class="pilot-secondary" href="/shoots/{app["shoot_id"]}">Открыть карточку съемки</a>'
            if app["status"] not in ("applied","withdrawn") and app["assessment_notes"]:
                body+=f'<p class="pilot-muted">Прежняя личная пометка: {esc(castings.ASSESSMENTS[app["assessment_stage"]])}</p><p class="pilot-text">{esc(app["assessment_notes"])}</p>'
            body+='</article>'
        if not count:
            body+='<p>Нет откликов по выбранному фильтру.</p>'
        return body+"</section>"

    def casting_get(self,path,query):
        uid=self.user["id"]
        if path in ("/castings","/castings/mine","/castings/applications"):
            links='<div class="pilot-actions-inline"><a class="primary" href="/castings/new">Создать кастинг</a><a class="pilot-secondary" href="/castings/mine">Мои объявления</a><a class="pilot-secondary" href="/castings/applications">Мои отклики</a><a class="pilot-secondary" href="/castings">Все кастинги</a></div>'
            if path=="/castings/applications":
                items=self.db.execute("""SELECT a.*,c.terms,c.deadline,s.status shoot_status FROM casting_applications a
                    JOIN castings c ON c.id=a.casting_id LEFT JOIN shoots s ON s.id=a.shoot_id
                    WHERE a.applicant=? ORDER BY a.id DESC""",(uid,)).fetchall()
                cards=''.join(f'<article class="pilot-panel"><h2><a href="/castings/{r["casting_id"]}">{esc(json.loads(r["terms"])["title"])}</a></h2><p>{esc(r["role"])} · {esc(self.casting_application_label(r))}</p>'+ (f'<a class="primary" href="/shoots/{r["shoot_id"]}">Открыть съемку</a>' if r["shoot_id"] else '')+'</article>' for r in items)
                self.page("Мои отклики",links+'<div class="pilot-list">'+(cards or '<p>Пока нет откликов.</p>')+'</div>')
                return True
            rows=self.db.execute("SELECT c.*,u.name owner_name FROM castings c JOIN users u ON u.id=c.owner ORDER BY c.updated_at DESC,c.id DESC LIMIT 500").fetchall()
            role=query.get("role","")
            city=query.get("city","")[:100].casefold()
            q=query.get("q","")[:120].casefold()
            fmt=query.get("format","")
            cards=[]
            excluded=com.excluded_people(self.db,uid)
            for row in rows:
                if row["owner"] in excluded:
                    continue
                t=json.loads(row["terms"])
                slots=castings.open_slots(self.db,row["id"])
                if path=="/castings/mine":
                    if row["owner"]!=uid:
                        continue
                elif not castings.open_for_applications(row) or not any(n>0 for n in slots.values()):
                    continue
                if city and city not in t["city"].casefold() or fmt and fmt!=t["format"] or role and slots.get(role,0)<=0 or q and q not in " ".join((t["title"],t["concept"],t["requirements"])).casefold():
                    continue
                cards.append(self.casting_card(row))
            filters='<form class="pilot-filters" method="get">'+field("q","Поиск",query.get("q",""),limit=120)+field("city","Город",query.get("city",""),limit=100)+select("role","Профессия",[("","Все")]+[(r,r) for r in ROLES],role)+select("format","Формат",[("","Все")]+list(FORMATS.items()),fmt)+'<button class="primary">Найти</button></form>'
            self.page("Мои объявления" if path.endswith("/mine") else "Кастинги и поиск команды",links+filters+'<div class="pilot-list">'+("".join(cards) or '<p class="empty">Пока нет подходящих объявлений.</p>')+'</div>')
            return True
        if path=="/castings/new":
            key=query.get("template","")
            values={"format":"discuss","currency":"RUB","duration":"60",**briefs.template_values(key)}
            self.page("Создать кастинг",'<div class="pilot-panel">'+briefs.template_picker(path,key)+self.form("/castings/new",self.casting_form(values),"Опубликовать кастинг")+'</div>')
            return True
        if match:=re.fullmatch(r"/castings/([0-9]{1,18})/(compare|copy)",path):
            c=self.casting_row(int(match[1]))
            if c["owner"]!=uid:
                raise Problem(404,"Кастинг не найден.")
            if match[2]=="compare":
                self.compare_candidates(c,query)
            else:
                t=json.loads(c["terms"])
                t["title"]=("Копия · "+t["title"])[:100]
                t["date"]=t["time"]=t["delivery_date"]=t["location"]=t["comment"]=""
                self.page("Копия кастинга",'<section class="pilot-panel"><p>Только условия и роли. Старые даты, место, комментарий, отклики и приглашения не копируются. Остальные условия были открытыми в исходном объявлении. Проверь новый текст и сумму перед публикацией.</p>'+self.form("/castings/new",self.casting_form(t,castings.roles_for(self.db,c["id"])),"Опубликовать кастинг")+'</section>')
            return True
        if match:=re.fullmatch(r"/castings/([0-9]{1,18})(/edit)?",path):
            c=self.casting_row(int(match[1]))
            owner=c["owner"]==uid
            if not owner and com.blocked(self.db,uid,c["owner"]):
                raise Problem(404,"Кастинг не найден.")
            if match[2]:
                if not owner:
                    raise Problem(404,"Кастинг не найден.")
                fields=f'<input type="hidden" name="revision" value="{c["revision"]}">'+self.casting_form(json.loads(c["terms"]),castings.roles_for(self.db,c["id"]),c["deadline"])
                self.page("Изменить кастинг",'<div class="pilot-panel">'+self.form(path,fields)+'</div>')
                return True
            t=json.loads(c["terms"])
            slots=castings.open_slots(self.db,c["id"])
            actual=castings.open_for_applications(c)
            desc=briefs.terms_description(t)
            status="Открыт" if actual else "Закрыт"
            body=f'<div class="pilot-panel"><span class="tag">{status}</span><p>Организатор: <a href="/people/{c["owner"]}">{esc(c["owner_name"])}</a></p><p>Отклики до {esc(c["deadline"])}</p><dl class="pilot-terms">{desc}</dl><h3>Свободные места</h3><ul>'+''.join(f'<li>{esc(r)}: {n}</li>' for r,n in slots.items())+'</ul></div>'
            if owner:
                body+=f'<div class="pilot-panel"><a class="pilot-secondary" href="/castings/{c["id"]}/edit">Изменить объявление</a> <a class="pilot-secondary" href="/castings/{c["id"]}/copy">Создать копию кастинга</a>'
                if c["status"]=="open":
                    body+=self.form(f'/castings/{c["id"]}/state',f'<input type="hidden" name="revision" value="{c["revision"]}"><input type="hidden" name="state" value="closed">',"Закрыть набор")
                elif c["deadline"]>=pilot_today().isoformat():
                    body+=self.form(f'/castings/{c["id"]}/state',f'<input type="hidden" name="revision" value="{c["revision"]}"><input type="hidden" name="state" value="open">',"Открыть набор")
                body+="</div>"+self.casting_pipeline(c,query)
            else:
                app=self.db.execute("""SELECT a.*,s.status shoot_status FROM casting_applications a
                    LEFT JOIN shoots s ON s.id=a.shoot_id WHERE a.casting_id=? AND a.applicant=?""",(c["id"],uid)).fetchone()
                if app:
                    body+=f'<div class="pilot-panel"><h2>Мой отклик</h2><p>{esc(app["role"])} · {esc(self.casting_application_label(app))}</p><p>{esc(app["note"])}</p>'
                    if app["status"]=="applied":
                        body+=self.form(f'/castings/{c["id"]}/withdraw',f'<input type="hidden" name="app_revision" value="{app["revision"]}">',"Отозвать отклик")
                    if app["shoot_id"]:
                        body+=f'<a class="primary" href="/shoots/{app["shoot_id"]}">Открыть карточку съемки</a>'
                    body+='</div>'
                if actual and (not app or app["status"]=="withdrawn") and any(n>0 for n in slots.values()):
                    options=[(r,r) for r,n in slots.items() if n>0]
                    body+='<div class="pilot-panel"><h2>Откликнуться</h2>'+self.form(f'/castings/{c["id"]}/apply',f'<input type="hidden" name="revision" value="{c["revision"]}"><input type="hidden" name="app_revision" value="{app["revision"] if app else 0}">'+select("role","Роль",options,self.user["role"])+field("note","Почему ты подходишь",kind="textarea",limit=1000),"Отправить отклик")+'</div>'
            self.page(t["title"],body)
            return True
        return False

    def casting_post(self,path,f):
        uid=self.user["id"]
        if path=="/castings/new":
            terms,roles,deadline=self.casting_terms(f)
            self.db.execute("BEGIN IMMEDIATE")
            if self.db.execute("SELECT COUNT(*) FROM castings WHERE owner=? AND status='open' AND deadline>=?",(uid,pilot_today().isoformat())).fetchone()[0]>=20:
                raise Problem(400,"Можно иметь до 20 открытых объявлений.")
            now=int(time.time())
            cursor=self.db.execute("INSERT INTO castings(owner,terms,deadline,status,created_at,updated_at) VALUES (?,?,?,'open',?,?)",(uid,json.dumps(terms,ensure_ascii=False),deadline,now,now))
            cid=cursor.lastrowid
            self.db.executemany("INSERT INTO casting_roles VALUES (?,?,?)",[(cid,r,n) for r,n in roles.items()])
            self.db.commit()
            self.redirect(f"/castings/{cid}")
            return True
        if match:=re.fullmatch(r"/castings/([0-9]{1,18})/(edit|state|apply|withdraw)",path):
            cid=int(match[1])
            action=match[2]
            self.db.execute("BEGIN IMMEDIATE")
            c=self.casting_row(cid)
            is_owner=c["owner"]==uid
            now=int(time.time())
            if action in ("edit","state"):
                if not is_owner:
                    raise Problem(404,"Кастинг не найден.")
                if f.get("revision")!=str(c["revision"]):
                    raise Problem(409,"Кастинг изменился. Обнови страницу.")
                if action=="edit":
                    terms,roles,deadline=self.casting_terms(f,c["deadline"])
                    if c["status"]=="open" and c["deadline"]<pilot_today().isoformat()<=deadline and self.db.execute("SELECT COUNT(*) FROM castings WHERE owner=? AND status='open' AND deadline>=?",(uid,pilot_today().isoformat())).fetchone()[0]>=20:
                        raise Problem(400,"Можно иметь до 20 открытых объявлений.")
                    reserved=castings.reserved(self.db,cid)
                    if any(roles.get(r,0)<n for r,n in reserved.items()):
                        raise Problem(409,"Нельзя убрать места, уже зарезервированные приглашениями.")
                    pending={r["role"] for r in self.db.execute("SELECT DISTINCT role FROM casting_applications WHERE casting_id=? AND status='applied'",(cid,))}
                    if any(r not in roles for r in pending):
                        raise Problem(409,"Сначала обработай отклики на удаляемую профессию.")
                    self.db.execute("UPDATE castings SET terms=?,deadline=?,revision=revision+1,updated_at=? WHERE id=?",(json.dumps(terms,ensure_ascii=False),deadline,now,cid))
                    self.db.execute("DELETE FROM casting_roles WHERE casting_id=?",(cid,))
                    self.db.executemany("INSERT INTO casting_roles VALUES (?,?,?)",[(cid,r,n) for r,n in roles.items()])
                else:
                    state=f.get("state","")
                    if state not in ("open","closed") or state==c["status"] or (state=="open" and c["deadline"]<pilot_today().isoformat()):
                        raise Problem(400,"Нельзя изменить статус набора.")
                    if state=="open" and self.db.execute("SELECT COUNT(*) FROM castings WHERE owner=? AND status='open' AND deadline>=?",(uid,pilot_today().isoformat())).fetchone()[0]>=20:
                        raise Problem(400,"Можно иметь до 20 открытых объявлений.")
                    self.db.execute("UPDATE castings SET status=?,revision=revision+1,updated_at=? WHERE id=?",(state,now,cid))
            else:
                if is_owner:
                    raise Problem(403,"Нельзя откликнуться на собственный кастинг.")
                app=self.db.execute("SELECT * FROM casting_applications WHERE casting_id=? AND applicant=?",(cid,uid)).fetchone()
                if action=="withdraw":
                    if not app or app["status"]!="applied":
                        raise Problem(409,"Этот отклик нельзя отозвать.")
                    if f.get("app_revision")!=str(app["revision"]):
                        raise Problem(409,"Отклик изменился. Обнови страницу.")
                    self.db.execute("UPDATE casting_applications SET status='withdrawn',revision=revision+1,updated_at=? WHERE id=?",(now,app["id"]))
                    self.db.execute("DELETE FROM casting_assessments WHERE application_id=?",(app["id"],))
                    com.notify(self.db,c["owner"],uid,"casting_withdrawn","Отклик отозван",f"/castings/{cid}",now)
                else:
                    if com.blocked(self.db,uid,c["owner"]):
                        raise Problem(404,"Кастинг не найден.")
                    if f.get("revision")!=str(c["revision"]):
                        raise Problem(409,"Условия кастинга изменились. Обнови страницу.")
                    role=f.get("role","")
                    if not castings.open_for_applications(c) or castings.open_slots(self.db,cid).get(role,0)<1:
                        raise Problem(409,"Набор завершен или места закончились.")
                    if app and app["status"]!="withdrawn":
                        raise Problem(409,"Ты уже откликнулся на этот кастинг.")
                    if app and f.get("app_revision")!=str(app["revision"]):
                        raise Problem(409,"Отклик изменился. Обнови страницу.")
                    note=profiles.valid_text(f.get("note",""),"Комментарий",1000)
                    if app:
                        self.db.execute("UPDATE casting_applications SET role=?,note=?,status='applied',revision=revision+1,updated_at=? WHERE id=?",(role,note,now,app["id"]))
                    else:
                        self.db.execute("INSERT INTO casting_applications(casting_id,applicant,role,note,status,created_at,updated_at) VALUES (?,?,?,?,'applied',?,?)",(cid,uid,role,note,now,now))
                    com.notify(self.db,c["owner"],uid,"casting_application","Новый отклик на кастинг",f"/castings/{cid}",now)
            self.db.commit()
            self.redirect(f"/castings/{cid}")
            return True
        if match:=re.fullmatch(r"/castings/([0-9]{1,18})/applications/([0-9]{1,18})/(invite|reject|review)",path):
            cid,aid,action=int(match[1]),int(match[2]),match[3]
            self.db.execute("BEGIN IMMEDIATE")
            c=self.casting_row(cid)
            if c["owner"]!=uid:
                raise Problem(404,"Кастинг не найден.")
            app=self.db.execute("SELECT * FROM casting_applications WHERE id=? AND casting_id=?",(aid,cid)).fetchone()
            if not app or app["status"]!="applied":
                raise Problem(409,"Отклик уже обработан или недоступен.")
            if f.get("app_revision")!=str(app["revision"]):
                raise Problem(409,"Отклик изменился. Обнови страницу.")
            now=int(time.time())
            if action=="review":
                if com.blocked(self.db,uid,app["applicant"]):
                    raise Problem(403,"Новые пометки для этого отклика недоступны.")
                if f.get("revision")!=str(c["revision"]):
                    raise Problem(409,"Условия кастинга изменились. Обнови страницу.")
                stage=f.get("stage","")
                if stage not in castings.ASSESSMENTS:
                    raise Problem(400,"Выбери допустимую личную пометку.")
                notes=profiles.valid_text(f.get("notes",""),"Заметки",1000)
                self.db.execute("""INSERT INTO casting_assessments VALUES(?,?,?,?)
                    ON CONFLICT(application_id) DO UPDATE SET stage=excluded.stage,notes=excluded.notes,updated_at=excluded.updated_at""",(aid,stage,notes,now))
                self.db.execute("UPDATE casting_applications SET revision=revision+1 WHERE id=?",(aid,))
                self.db.commit()
                self.redirect(f"/castings/{cid}")
                return True
            if action=="reject":
                self.db.execute("UPDATE casting_applications SET status='rejected',revision=revision+1,updated_at=? WHERE id=?",(now,aid))
                com.notify(self.db,app["applicant"],uid,"casting_rejected","Отклик отклонен",f"/castings/{cid}",now)
                self.db.commit()
                self.redirect(f"/castings/{cid}")
                return True
            if f.get("revision")!=str(c["revision"]):
                raise Problem(409,"Условия кастинга изменились. Обнови страницу.")
            if com.blocked(self.db,uid,app["applicant"]):
                raise Problem(403,"Приглашение недоступно.")
            if not castings.open_for_applications(c) or castings.open_slots(self.db,cid).get(app["role"],0)<1:
                raise Problem(409,"Свободных мест больше нет или кастинг закрыт.")
            terms=json.loads(c["terms"])
            terms["role"]=app["role"]
            terms=validate_terms(terms)
            cursor=self.db.execute("INSERT INTO shoots(organizer,recipient,terms,status,updated_at) VALUES (?,?,?,'pending',?)",(uid,app["applicant"],json.dumps(terms,ensure_ascii=False),now))
            sid=cursor.lastrowid
            self.add_history(sid,"created",1,"Приглашение по кастингу",{},now)
            com.notify(self.db,app["applicant"],uid,"shoot_invite","Приглашение на съемку по кастингу",f"/shoots/{sid}",now)
            self.db.execute("UPDATE casting_applications SET status='invited',shoot_id=?,revision=revision+1,updated_at=? WHERE id=?",(sid,now,aid))
            self.db.commit()
            self.redirect(f"/shoots/{sid}")
            return True
        return False

