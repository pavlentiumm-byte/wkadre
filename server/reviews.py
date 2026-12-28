"""Reviews by mutually confirmed direct participants, with local-only moderation."""
from __future__ import annotations

import json
import re
import time
from server.pilot_clock import pilot_now
from server import availability, communication as com
from server.common import Problem, STATES, esc, field, select

SCHEMA="""
CREATE TABLE IF NOT EXISTS completion_attestations (
 shoot_id INTEGER PRIMARY KEY REFERENCES shoots(id) ON DELETE CASCADE,
 recipient INTEGER NOT NULL REFERENCES users(id),
 status TEXT NOT NULL CHECK(status IN ('confirmed','disputed')),
 updated_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS shoot_reviews (
 id INTEGER PRIMARY KEY,
 shoot_id INTEGER NOT NULL REFERENCES shoots(id),
 author INTEGER NOT NULL REFERENCES users(id),
 target INTEGER NOT NULL REFERENCES users(id),
 rating INTEGER NOT NULL CHECK(rating BETWEEN 1 AND 5),
 body TEXT NOT NULL, created_at INTEGER NOT NULL,
 status TEXT NOT NULL DEFAULT 'visible' CHECK(status IN ('visible','withdrawn','hidden')),
 UNIQUE(shoot_id,author), CHECK(author != target)
);
CREATE INDEX IF NOT EXISTS review_target ON shoot_reviews(target,status,id);
CREATE TABLE IF NOT EXISTS review_reports (
 id INTEGER PRIMARY KEY,
 review_id INTEGER NOT NULL REFERENCES shoot_reviews(id),
 reporter INTEGER NOT NULL REFERENCES users(id),
 reason TEXT NOT NULL, detail TEXT NOT NULL,
 created_at INTEGER NOT NULL,
 status TEXT NOT NULL DEFAULT 'open' CHECK(status IN ('open','reviewed','dismissed')),
 resolution TEXT NOT NULL DEFAULT '', reviewed_at INTEGER,
 UNIQUE(review_id,reporter)
);
CREATE INDEX IF NOT EXISTS review_report_queue ON review_reports(status,id);
"""
REASONS=("Личные данные","Оскорбления или угрозы","Не относится к съемке","Спам","Другое")

def attest(db,sid):
    return db.execute("SELECT status FROM completion_attestations WHERE shoot_id=?",(sid,)).fetchone()

def ended(s):
    t=json.loads(s["terms"])
    return availability.interval(t["date"],t["time"],t["duration"])[1]<=pilot_now()

def completion_label(db,s):
    if s["status"]!="completed":
        return STATES[s["status"]]
    a=attest(db,s["id"])
    if a and a[0]=="confirmed":
        return "Завершена · подтверждено обоими"
    if a and a[0]=="disputed":
        return "Завершена · получатель не подтвердил"
    return "Завершена · отметка организатора"

def can_review(db,s):
    att=attest(db,s["id"])
    return s["status"]=="completed" and ended(s) and att is not None and att[0]=="confirmed"

def visible_to(db,review,uid):
    if review["status"]!="visible":
        return False
    # Subjects may read and report existing reviews about themselves even after a block.
    if uid==review["target"]:
        return True
    return not com.blocked(db,uid,review["author"]) and not com.blocked(db,uid,review["target"])

# Apply the same visibility predicate to listings and aggregates. The subject can
# inspect reviews about them even if a block prevents opening the author's profile.
VISIBILITY="""r.target=? AND r.status='visible' AND (
    ?=r.target OR NOT EXISTS (
        SELECT 1 FROM blocked_users b WHERE
        (b.blocker=? AND b.blocked IN (r.author,r.target)) OR
        (b.blocked=? AND b.blocker IN (r.author,r.target))
    ))"""

def received(db,target,viewer):
    return db.execute("""SELECT r.id,r.author,r.rating,r.body,u.name author_name
        FROM shoot_reviews r JOIN users u ON u.id=r.author WHERE """+VISIBILITY+
        " ORDER BY r.created_at DESC,r.id DESC LIMIT 50",(target,viewer,viewer,viewer)).fetchall()

def summary(db,target,viewer):
    row=db.execute("SELECT COUNT(*) n,AVG(r.rating) mean FROM shoot_reviews r WHERE "+VISIBILITY,
                   (target,viewer,viewer,viewer)).fetchone()
    if not row["n"]:
        return "Пока нет подтвержденных отзывов"
    return f'{row["mean"]:.1f} / 5 · Отзывов: {row["n"]}'

class ReviewViews:
    def received_reviews(self,target):
        rows=received(self.db,target,self.user["id"])
        cards=[]
        for r in rows:
            report=f'<a class="pilot-secondary" href="/reviews/{r["id"]}/report">Пожаловаться на отзыв</a>' if r["author"]!=self.user["id"] else ""
            cards.append(f'<article class="pilot-message"><strong>{esc(r["author_name"])} · {r["rating"]} / 5</strong><p>{esc(r["body"])}</p>{report}</article>')
        return '<section class="pilot-panel"><h2>Отзывы участников</h2><p>'+esc(summary(self.db,target,self.user["id"]))+'</p><p>Отзывы доступны только после подтверждения завершения съемки обоими участниками. Это оценки сотрудничества, не проверка личности или гарантия качества.</p>'+''.join(cards)+'</section>'

    def shoot_reviews(self,s):
        if s["status"]!="completed":
            return ""
        uid=self.user["id"]
        a=attest(self.db,s["id"])
        restricted=com.blocked(self.db,s["organizer"],s["recipient"])
        body='<section class="pilot-panel"><h2>Подтверждение завершения и отзывы</h2>'
        if can_review(self.db,s):
            body+='<p>Оба участника подтвердили завершение. Можно оставить отзыв о сотрудничестве.</p>'
            review=self.db.execute("SELECT id,rating,body,status FROM shoot_reviews WHERE shoot_id=? AND author=?",(s["id"],uid)).fetchone()
            if review:
                body+=f'<p>Твой отзыв: {esc({"visible":"опубликован","withdrawn":"отозван","hidden":"скрыт модератором"}[review["status"]])}.</p>'
                if review["status"]=="visible":
                    body+=self.form(f'/reviews/{review["id"]}/withdraw','<label><input type="checkbox" name="confirm" value="1" required> Убрать мой опубликованный отзыв</label>',"Отозвать отзыв")
            elif not restricted:
                fields=select("rating","Оценка сотрудничества",[("","Выбери оценку")]+[(str(n),str(n)+" / 5") for n in range(5,0,-1)],"")+field("body","Отзыв о сотрудничестве",kind="textarea",required=True,limit=1200)
                fields+='<label><input type="checkbox" name="publish" value="1" required> Согласен показать отзыв, оценку и мой псевдоним в каталоге авторизованным участникам. Не включаю личные данные, адреса или детали частной договоренности.</label>'
                body+=self.form(f'/shoots/{s["id"]}/review',fields,"Опубликовать отзыв")
            else:
                body+='<p>Новые отзывы недоступны из-за блокировки. История сохранена.</p>'
        elif a and a[0]=="disputed":
            body+='<p>Получатель не подтвердил завершение. Отзывы закрыты. Если вопрос решен, получатель может подтвердить завершение позже.</p>'
        else:
            body+='<p>Организатор отметил съемку завершенной. Для отзывов требуется отдельное подтверждение получателя после согласованного времени окончания.</p>'
        if not can_review(self.db,s) and uid==s["recipient"] and ended(s) and not restricted:
            body+=self.form(f'/shoots/{s["id"]}/attest','<input type="hidden" name="decision" value="confirmed"><label><input type="checkbox" name="confirm" value="1" required> Съемка действительно состоялась, подтверждаю завершение</label>',"Подтвердить завершение")
            if not a:
                body+=self.form(f'/shoots/{s["id"]}/attest','<input type="hidden" name="decision" value="disputed"><label><input type="checkbox" name="confirm" value="1" required> Не могу подтвердить завершение</label>',"Не подтверждаю")
        return body+"</section>"

    def review_get(self,path):
        if match:=re.fullmatch(r"/reviews/([0-9]{1,18})/report",path):
            review=self.db.execute("SELECT * FROM shoot_reviews WHERE id=?",(int(match[1]),)).fetchone()
            if not review or review["author"]==self.user["id"] or not visible_to(self.db,review,self.user["id"]):
                raise Problem(404,"Отзыв не найден.")
            fields=select("reason","Причина",[(r,r) for r in REASONS])+field("detail","Детали",kind="textarea",limit=1000)
            self.page("Жалоба на отзыв",'<section class="pilot-panel"><p>Жалоба доступна только локальному модератору. Она не скрывает отзыв автоматически.</p>'+self.form(path,fields,"Отправить жалобу")+'</section>')
            return True
        return False

    def review_post(self,path,f):
        uid=self.user["id"]
        if match:=re.fullmatch(r"/shoots/([0-9]{1,18})/(attest|review)",path):
            self.db.execute("BEGIN IMMEDIATE")
            s=self.shoot(int(match[1]))
            sid=s["id"]
            peer=s["recipient"] if s["organizer"]==uid else s["organizer"]
            if s["status"]!="completed" or not ended(s) or com.blocked(self.db,uid,peer):
                raise Problem(403,"Действие недоступно до окончания согласованной съемки или из-за блокировки.")
            now=int(time.time())
            if match[2]=="attest":
                if uid!=s["recipient"] or f.get("confirm")!="1" or f.get("decision") not in ("confirmed","disputed"):
                    raise Problem(403,"Только получатель может явно подтвердить или оспорить завершение.")
                old=attest(self.db,sid)
                if old and (old[0]=="confirmed" or old[0]==f["decision"]):
                    raise Problem(409,"Подтверждение уже записано. При возникновении проблемы воспользуйся жалобой.")
                self.db.execute("""INSERT INTO completion_attestations VALUES(?,?,?,?)
                    ON CONFLICT(shoot_id) DO UPDATE SET status=excluded.status,updated_at=excluded.updated_at""",(sid,uid,f["decision"],now))
                com.notify(self.db,peer,uid,"completion_attestation","Завершение подтверждено обоими" if f["decision"]=="confirmed" else "Завершение не подтверждено",f"/shoots/{sid}",now)
            else:
                if not can_review(self.db,s):
                    raise Problem(403,"Нужно подтверждение завершения обоими участниками.")
                rating=f.get("rating","")
                body=f.get("body","").strip()
                if not re.fullmatch(r"[1-5]",rating) or not 1<=len(body)<=1200 or f.get("publish")!="1":
                    raise Problem(400,"Укажи оценку, текст и согласие на публикацию.")
                if self.db.execute("SELECT 1 FROM shoot_reviews WHERE shoot_id=? AND author=?",(sid,uid)).fetchone():
                    raise Problem(409,"Один отзыв на участника и съемку. Повторная публикация недоступна.")
                self.db.execute("INSERT INTO shoot_reviews(shoot_id,author,target,rating,body,created_at) VALUES (?,?,?,?,?,?)",(sid,uid,peer,int(rating),body,now))
                com.notify(self.db,peer,uid,"review","Новый отзыв о сотрудничестве",f"/shoots/{sid}",now)
            self.db.commit()
            self.redirect(f"/shoots/{sid}")
            return True
        if match:=re.fullmatch(r"/reviews/([0-9]{1,18})/(withdraw|report)",path):
            self.db.execute("BEGIN IMMEDIATE")
            rid=int(match[1])
            r=self.db.execute("SELECT * FROM shoot_reviews WHERE id=?",(rid,)).fetchone()
            if not r:
                raise Problem(404,"Отзыв не найден.")
            if match[2]=="withdraw":
                if r["author"]!=uid or r["status"]!="visible":
                    raise Problem(404,"Отзыв не найден.")
                if f.get("confirm")!="1":
                    raise Problem(400,"Подтверди, что хочешь убрать свой отзыв.")
                self.db.execute("UPDATE shoot_reviews SET status='withdrawn' WHERE id=?",(rid,))
                self.db.commit()
                self.redirect(f'/shoots/{r["shoot_id"]}')
            else:
                if r["author"]==uid or not visible_to(self.db,r,uid):
                    raise Problem(404,"Отзыв не найден.")
                reason,detail=f.get("reason",""),f.get("detail","").strip()
                if reason not in REASONS or len(detail)>1000:
                    raise Problem(400,"Проверь причину жалобы и комментарий.")
                if self.db.execute("SELECT 1 FROM review_reports WHERE review_id=? AND reporter=?",(rid,uid)).fetchone():
                    raise Problem(409,"Ты уже отправлял жалобу на этот отзыв.")
                self.db.execute("INSERT INTO review_reports(review_id,reporter,reason,detail,created_at) VALUES (?,?,?,?,?)",(rid,uid,reason,detail,int(time.time())))
                self.db.commit()
                self.page("Жалоба сохранена","<p>Она доступна модератору пилота в закрытой очереди. Отзыв не скрыт автоматически.</p>")
            return True
        return False
