"""Authenticated account controls for the synthetic, loopback-only pilot."""
from __future__ import annotations

import base64
import json
import re
import secrets
import time

from server.common import Problem, esc, field, require_user

SCHEMA = """
CREATE TABLE IF NOT EXISTS recovery_codes (
 user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
 secret_hash TEXT NOT NULL, created_at INTEGER NOT NULL
);
"""

def rate_limit(db, key):
    """Use a committed counter even when credentials are incorrect."""
    now=int(time.time())
    db.execute("BEGIN IMMEDIATE")
    db.execute("DELETE FROM login_attempts WHERE until <= ?",(now,))
    row=db.execute("SELECT count FROM login_attempts WHERE key=?",(key,)).fetchone()
    if row and row[0]>=8:
        db.rollback()
        raise Problem(429,"Слишком много попыток. Попробуй через 15 минут.")
    db.execute("INSERT INTO login_attempts VALUES (?,1,?) ON CONFLICT(key) DO UPDATE SET count=count+1",(key,now+900))
    db.commit()

def new_password(f):
    password=f.get("new_password","")
    if not 12<=len(password)<=128 or password!=f.get("repeat_password",""):
        raise Problem(400,"Новый пароль: от 12 до 128 символов. Повтори его без ошибок.")
    return password

def password_fields():
    return field("new_password","Новый пароль (от 12 символов)",kind="password",required=True,limit=128)+field("repeat_password","Повтори новый пароль",kind="password",required=True,limit=128)

def own_export(db,uid):
    """Explicit allowlist: never include credentials, other users' messages, or moderation records."""
    def rows(sql):
        return [dict(row) for row in db.execute(sql,(uid,))]
    profile=rows("SELECT username,name,role,city,specialties,bio,tfp,rate,created_at FROM users WHERE id=?")[0]
    projects=rows("SELECT id,title,description,credits,project_kind,created_at FROM portfolio_projects WHERE user_id=? ORDER BY id")
    for project in projects:
        images=[]
        for img in db.execute("SELECT caption,width,height,created_at,image FROM portfolio_images WHERE project_id=? ORDER BY id",(project["id"],)):
            data=dict(img)
            data["jpeg_base64"]=base64.b64encode(data.pop("image")).decode("ascii")
            images.append(data)
        project["images"]=images
    return {
        "format_version":1,
        "profile":profile,
        "professional_details":rows("SELECT role,fields FROM professional_details WHERE user_id=?"),
        "services":rows("SELECT title,description,price,duration,created_at FROM services WHERE user_id=?"),
        "portfolio":projects,
        "appearance":rows("SELECT palette,theme FROM appearance WHERE user_id=?"),
        "language":rows("SELECT language FROM language_preferences WHERE user_id=?"),
        "social_links":rows("SELECT network,url FROM social_links WHERE user_id=?"),
        "my_shoot_messages":rows("SELECT shoot_id,body,at FROM messages WHERE sender=?"),
        "my_dialog_messages":rows("SELECT dialog_id,body,created_at,read_at FROM dialog_messages WHERE sender=?"),
        "my_team_budgets":rows("SELECT b.team_id,b.category,b.title,b.quantity100,b.unit,b.price_cents,b.actual_cents,b.revision FROM project_budget_items b JOIN teams t ON t.id=b.team_id WHERE t.owner=?"),
        "my_team_messages":rows("SELECT team_id,body,created_at FROM team_messages WHERE author=?"),
        "my_casting_applications":rows("SELECT casting_id,role,note,status,created_at FROM casting_applications WHERE applicant=?"),
        "my_casting_assessments":rows("SELECT c.id casting_id,a.id application_id,n.stage,n.notes,n.updated_at FROM casting_assessments n JOIN casting_applications a ON a.id=n.application_id JOIN castings c ON c.id=a.casting_id WHERE c.owner=?"),
        "my_sent_deliverables":rows("SELECT shoot_id,note,url,status,revision,updated_at FROM shoot_deliveries WHERE sender=?"),
        "my_delivery_events":rows("SELECT shoot_id,sender,action,revision,created_at FROM delivery_events WHERE actor=?"),
        "my_organized_shoots":rows("SELECT id,terms,status,revision,updated_at FROM shoots WHERE organizer=?"),
        "my_castings":rows("SELECT id,terms,deadline,status,created_at FROM castings WHERE owner=?"),
        "my_reviews":rows("SELECT rating,body,status,created_at FROM shoot_reviews WHERE author=?"),
        "my_completion_attestations":rows("SELECT shoot_id,status,updated_at FROM completion_attestations WHERE recipient=?"),
        "my_inspiration":rows("SELECT f.project_id,f.published_at FROM inspiration_posts f JOIN portfolio_projects p ON p.id=f.project_id WHERE p.user_id=?"),
        "my_locations":rows("SELECT title,kind,city,area,light,equipment,description,hourly_rate,min_minutes,status,created_at FROM locations WHERE owner=?"),
        "my_location_favorites":rows("SELECT location_id FROM location_favorites WHERE user_id=?"),
        "my_location_options":rows("SELECT shoot_id,location_id FROM shoot_location_options WHERE user_id=?"),
        "my_availability":rows("SELECT starts,ends,kind FROM availability_slots WHERE user_id=?"),
        "my_saved_searches":rows("SELECT title,filters FROM saved_searches WHERE owner=?"),
        "my_collections":[dict(c,people=[r[0] for r in db.execute("SELECT person FROM collection_members WHERE collection_id=?",(c["id"],))]) for c in rows("SELECT id,title FROM candidate_collections WHERE owner=?")],
        "my_profile_cover":rows("SELECT image_id FROM profile_covers WHERE user_id=?"),
        "my_favorites":rows("SELECT person FROM favorites WHERE owner=?"),
    }

class AccountViews:
    def account_get(self,path):
        if path=="/recover":
            if self.user:
                self.redirect("/settings/security")
            else:
                self.page("Восстановление пароля",'<section class="pilot-panel"><p>Используй одноразовый код, ранее сохраненный в настройках аккаунта. В пилоте нет восстановления по email или SMS.</p>'+self.form("/recover",field("username","Логин",required=True,limit=32)+field("code","Код восстановления",required=True,limit=64)+password_fields(),"Восстановить пароль")+'<a href="/login">Вернуться ко входу</a></section>')
            return True
        if path!="/settings/security":
            return False
        require_user(self.user)
        uid=self.user["id"]
        count=self.db.execute("SELECT COUNT(*) FROM sessions WHERE user_id=? AND expires>?",(uid,int(time.time()))).fetchone()[0]
        code=self.db.execute("SELECT 1 FROM recovery_codes WHERE user_id=?",(uid,)).fetchone()
        current=field("current_password","Текущий пароль",kind="password",required=True,limit=128)
        self.page("Безопасность аккаунта",
            '<p><a class="pilot-secondary" href="/settings">К настройкам</a></p>'
            '<section class="pilot-panel"><h2>Смена пароля</h2><p>Все другие сеансы будут завершены. Старый код восстановления перестанет действовать.</p>'+self.form("/settings/password",current+password_fields(),"Изменить пароль")+'</section>'
            '<section class="pilot-panel"><h2>Код восстановления</h2><p>'+("Код уже создан. Новый код отменит предыдущий." if code else "Код еще не создан.")+' Сохрани код отдельно, он показывается только один раз. Не передавай его другим.</p>'+self.form("/settings/recovery",current,"Создать новый код")+'</section>'
            f'<section class="pilot-panel"><h2>Активные сеансы: {count}</h2><p>Заверши все другие сеансы, если входил с чужого устройства.</p>'+self.form("/settings/sessions",current,"Завершить другие сеансы")+'</section>'
            '<section class="pilot-panel"><h2>Мои данные</h2><p>JSON-файл содержит твой профиль, услуги, портфолио, настройки и написанные тобой сообщения. Это не полная выгрузка совместных материалов или модерации. Не пересылай файл без проверки содержимого.</p>'+self.form("/settings/export",current,"Скачать мои данные")+'<p>Удаление аккаунта пока не автоматизировано: совместные договоренности и переписка требуют отдельной политики хранения. Не используй реальные данные в пилоте.</p></section>')
        return True

    def account_post(self,path,f):
        if path not in ("/recover","/settings/password","/settings/recovery","/settings/sessions","/settings/export"):
            return False
        # Import lazily to keep the shared password functions in app.
        from server.app import password_hash, password_verify, token_hash
        if path=="/recover":
            if self.user:
                raise Problem(403,"Сначала выйди из аккаунта.")
            username=f.get("username","").lower().strip()
            code=f.get("code","").strip()
            if not re.fullmatch(r"[a-z0-9_]{3,32}",username) or not re.fullmatch(r"[A-Za-z0-9_-]{43}",code):
                raise Problem(400,"Проверь логин и код.")
            password=new_password(f)
            key=token_hash("recover:"+self.client_address[0]+":"+username)
            rate_limit(self.db,key)
            self.db.execute("BEGIN IMMEDIATE")
            row=self.db.execute("SELECT u.id,r.secret_hash FROM users u LEFT JOIN recovery_codes r ON r.user_id=u.id WHERE u.username=?",(username,)).fetchone()
            valid=password_verify(code,row["secret_hash"] if row and row["secret_hash"] else "00"*16+":"+"00"*64)
            if not row or not row["secret_hash"] or not valid:
                raise Problem(401,"Неверный логин или код восстановления.")
            uid=row["id"]
            self.db.execute("UPDATE users SET password=? WHERE id=?",(password_hash(password),uid))
            self.db.execute("DELETE FROM recovery_codes WHERE user_id=?",(uid,))
            self.db.execute("DELETE FROM sessions WHERE user_id=?",(uid,))
            self.db.execute("DELETE FROM login_attempts WHERE key=?",(key,))
            self.rotate_session(None)
            self.page("Пароль восстановлен",'<section class="pilot-panel"><p>Код использован. Все прежние сеансы завершены. Войди с новым паролем и создай новый код восстановления.</p><a class="primary" href="/login">Войти</a></section>')
            return True
        require_user(self.user)
        uid=self.user["id"]
        current=f.get("current_password","")
        if not 1<=len(current)<=128:
            raise Problem(400,"Укажи текущий пароль.")
        key=token_hash("reauth:"+str(uid))
        rate_limit(self.db,key)
        self.db.execute("BEGIN IMMEDIATE")
        stored=self.db.execute("SELECT password FROM users WHERE id=?",(uid,)).fetchone()
        if not stored or not password_verify(current,stored[0]):
            raise Problem(401,"Неверный текущий пароль.")
        self.db.execute("DELETE FROM login_attempts WHERE key=?",(key,))
        if path=="/settings/password":
            password=new_password(f)
            if password==current:
                raise Problem(400,"Выбери пароль, отличный от текущего.")
            self.db.execute("UPDATE users SET password=? WHERE id=?",(password_hash(password),uid))
            self.db.execute("DELETE FROM recovery_codes WHERE user_id=?",(uid,))
            self.db.execute("DELETE FROM sessions WHERE user_id=?",(uid,))
            self.rotate_session(uid)
            self.redirect("/settings/security")
        elif path=="/settings/recovery":
            code=secrets.token_urlsafe(32)
            self.db.execute("INSERT INTO recovery_codes VALUES (?,?,?) ON CONFLICT(user_id) DO UPDATE SET secret_hash=excluded.secret_hash,created_at=excluded.created_at",(uid,password_hash(code),int(time.time())))
            self.db.commit()
            self.page("Код восстановления",'<section class="pilot-panel"><p>Скопируй этот одноразовый код и храни отдельно. После ухода со страницы показать его снова нельзя.</p><p><code class="recovery-code">'+esc(code)+'</code></p><a class="primary" href="/settings/security">Готово</a></section>')
        elif path=="/settings/sessions":
            self.db.execute("DELETE FROM sessions WHERE user_id=?",(uid,))
            self.rotate_session(uid)
            self.redirect("/settings/security")
        else:
            payload=json.dumps(own_export(self.db,uid),ensure_ascii=False,indent=2)
            self.db.commit()
            self.send_content(200,payload,"application/json; charset=utf-8",headers=[("Content-Disposition",'attachment; filename="wkadre-my-data.json"')])
        return True
