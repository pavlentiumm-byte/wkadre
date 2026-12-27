"""Authenticated casting and application routes."""
import json
import re
import time
from datetime import date
from server import profiles, castings, communication as com
from server.common import Problem, ROLES, FORMATS, STATES, FIELDS, LABELS, esc, field, select, validate_terms

class CastingViews:
    def casting_row(self,cid):
        row=self.db.execute("SELECT c.*,u.name owner_name FROM castings c JOIN users u ON u.id=c.owner WHERE c.id=?",(cid,)).fetchone()
        if not row:
            raise Problem(404,"Кастинг не найден.")
        return row

    def casting_form(self,terms=None,roles=None,deadline=""):
        t=terms or {"format":"discuss","currency":"RUB","duration":"60"}
        # Reuse the proven shoot form validation. Candidate role is chosen through slot rows.
        out=""
        for k in ("title","concept","date","time","city","location","duration"):
            out+=field(k,LABELS[k],t.get(k,""),"textarea" if k=="concept" else k if k in ("date","time") else "text",True,FIELDS[k])
        out+=field("deadline","Срок подачи заявок",deadline,"date",True)
        out+=select("format","Формат",list(FORMATS.items()),t.get("format","discuss"))
        out+=field("amount","Бюджет на участника (для оплаты)",t.get("amount",""),limit=20)+select("currency","Валюта",[(c,c) for c in ("RUB","USD","EUR")],t.get("currency","RUB"))
        out+=field("requirements","Требования к участникам",t.get("requirements",""),"textarea",limit=2000)+field("comment","Комментарии",t.get("comment",""),"textarea",limit=2000)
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
        return f'<article class="pilot-panel"><span class="tag">{status}</span><h2><a href="/castings/{c["id"]}">{esc(t["title"])}</a></h2><p>{esc(t["city"])} · {esc(t["date"])} · {esc(FORMATS[t["format"]])}</p><p>{esc(c["owner_name"])}</p><div class="tags">{tags}</div><p>Отклики до {esc(c["deadline"])}</p><a class="pilot-secondary" href="/castings/{c["id"]}">Открыть кастинг</a></article>'

    def casting_application_label(self,row):
        if row["shoot_id"] and row["shoot_status"] is not None:
            return f'Съемка: {STATES[row["shoot_status"]]}'
        return castings.STATUSES[row["status"]]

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
            self.page("Создать кастинг",'<div class="pilot-panel">'+self.form("/castings/new",self.casting_form(),"Опубликовать кастинг")+'</div>')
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
            desc=''.join(f'<dt>{esc(LABELS[k])}</dt><dd>{esc(FORMATS[v] if k=="format" else v)}</dd>' for k,v in t.items() if k!="title" and v)
            status="Открыт" if actual else "Закрыт"
            body=f'<div class="pilot-panel"><span class="tag">{status}</span><p>Организатор: <a href="/people/{c["owner"]}">{esc(c["owner_name"])}</a></p><p>Отклики до {esc(c["deadline"])}</p><dl class="pilot-terms">{desc}</dl><h3>Свободные места</h3><ul>'+''.join(f'<li>{esc(r)}: {n}</li>' for r,n in slots.items())+'</ul></div>'
            if owner:
                body+=f'<div class="pilot-panel"><a class="pilot-secondary" href="/castings/{c["id"]}/edit">Изменить объявление</a>'
                if c["status"]=="open":
                    body+=self.form(f'/castings/{c["id"]}/state',f'<input type="hidden" name="revision" value="{c["revision"]}"><input type="hidden" name="state" value="closed">',"Закрыть набор")
                elif c["deadline"]>=date.today().isoformat():
                    body+=self.form(f'/castings/{c["id"]}/state',f'<input type="hidden" name="revision" value="{c["revision"]}"><input type="hidden" name="state" value="open">',"Открыть набор")
                body+='</div><div class="pilot-panel"><h2>Отклики</h2>'
                apps=self.db.execute("""SELECT a.*,u.name applicant_name,s.status shoot_status FROM casting_applications a
                    JOIN users u ON u.id=a.applicant LEFT JOIN shoots s ON s.id=a.shoot_id WHERE a.casting_id=? ORDER BY a.id DESC""",(c["id"],)).fetchall()
                for app in apps:
                    body+=f'<article class="pilot-service"><h3><a href="/people/{app["applicant"]}">{esc(app["applicant_name"])}</a></h3><p>{esc(app["role"])} · {esc(self.casting_application_label(app))}</p><p class="pilot-text">{esc(app["note"])}</p>'
                    if app["status"]=="applied":
                        if actual and slots.get(app["role"],0)>0 and not com.blocked(self.db,uid,app["applicant"]):
                            body+=self.form(f'/castings/{c["id"]}/applications/{app["id"]}/invite',f'<input type="hidden" name="revision" value="{c["revision"]}">',"Предложить съемку")
                        body+=self.form(f'/castings/{c["id"]}/applications/{app["id"]}/reject',"","Отклонить отклик")
                    if app["shoot_id"]:
                        body+=f'<a class="pilot-secondary" href="/shoots/{app["shoot_id"]}">Открыть карточку съемки</a>'
                    body+='</article>'
                body+=('</div>' if apps else '<p>Откликов пока нет.</p></div>')
            else:
                app=self.db.execute("""SELECT a.*,s.status shoot_status FROM casting_applications a
                    LEFT JOIN shoots s ON s.id=a.shoot_id WHERE a.casting_id=? AND a.applicant=?""",(c["id"],uid)).fetchone()
                if app:
                    body+=f'<div class="pilot-panel"><h2>Мой отклик</h2><p>{esc(app["role"])} · {esc(self.casting_application_label(app))}</p><p>{esc(app["note"])}</p>'
                    if app["status"]=="applied":
                        body+=self.form(f'/castings/{c["id"]}/withdraw',"","Отозвать отклик")
                    if app["shoot_id"]:
                        body+=f'<a class="primary" href="/shoots/{app["shoot_id"]}">Открыть карточку съемки</a>'
                    body+='</div>'
                if actual and (not app or app["status"]=="withdrawn") and any(n>0 for n in slots.values()):
                    options=[(r,r) for r,n in slots.items() if n>0]
                    body+='<div class="pilot-panel"><h2>Откликнуться</h2>'+self.form(f'/castings/{c["id"]}/apply',f'<input type="hidden" name="revision" value="{c["revision"]}">'+select("role","Роль",options,self.user["role"])+field("note","Почему ты подходишь",kind="textarea",limit=1000),"Отправить отклик")+'</div>'
            self.page(t["title"],body)
            return True
        return False

    def casting_post(self,path,f):
        uid=self.user["id"]
        if path=="/castings/new":
            terms,roles,deadline=self.casting_terms(f)
            self.db.execute("BEGIN IMMEDIATE")
            if self.db.execute("SELECT COUNT(*) FROM castings WHERE owner=? AND status='open'",(uid,)).fetchone()[0]>=20:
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
                    if state not in ("open","closed") or state==c["status"] or (state=="open" and c["deadline"]<date.today().isoformat()):
                        raise Problem(400,"Нельзя изменить статус набора.")
                    self.db.execute("UPDATE castings SET status=?,revision=revision+1,updated_at=? WHERE id=?",(state,now,cid))
            else:
                if is_owner:
                    raise Problem(403,"Нельзя откликнуться на собственный кастинг.")
                app=self.db.execute("SELECT * FROM casting_applications WHERE casting_id=? AND applicant=?",(cid,uid)).fetchone()
                if action=="withdraw":
                    if not app or app["status"]!="applied":
                        raise Problem(409,"Этот отклик нельзя отозвать.")
                    self.db.execute("UPDATE casting_applications SET status='withdrawn',updated_at=? WHERE id=?",(now,app["id"]))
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
                    note=profiles.valid_text(f.get("note",""),"Комментарий",1000)
                    if app:
                        self.db.execute("UPDATE casting_applications SET role=?,note=?,status='applied',updated_at=? WHERE id=?",(role,note,now,app["id"]))
                    else:
                        self.db.execute("INSERT INTO casting_applications(casting_id,applicant,role,note,status,created_at,updated_at) VALUES (?,?,?,?,'applied',?,?)",(cid,uid,role,note,now,now))
                    com.notify(self.db,c["owner"],uid,"casting_application","Новый отклик на кастинг",f"/castings/{cid}",now)
            self.db.commit()
            self.redirect(f"/castings/{cid}")
            return True
        if match:=re.fullmatch(r"/castings/([0-9]{1,18})/applications/([0-9]{1,18})/(invite|reject)",path):
            cid,aid,action=int(match[1]),int(match[2]),match[3]
            self.db.execute("BEGIN IMMEDIATE")
            c=self.casting_row(cid)
            if c["owner"]!=uid:
                raise Problem(404,"Кастинг не найден.")
            app=self.db.execute("SELECT * FROM casting_applications WHERE id=? AND casting_id=?",(aid,cid)).fetchone()
            if not app or app["status"]!="applied":
                raise Problem(409,"Отклик уже обработан или недоступен.")
            now=int(time.time())
            if action=="reject":
                self.db.execute("UPDATE casting_applications SET status='rejected',updated_at=? WHERE id=?",(now,aid))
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
            self.db.execute("UPDATE casting_applications SET status='invited',shoot_id=?,updated_at=? WHERE id=?",(sid,now,aid))
            self.db.commit()
            self.redirect(f"/shoots/{sid}")
            return True
        return False

