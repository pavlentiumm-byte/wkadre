"""Rich, isolated synthetic walkthrough. Never modifies an existing database."""
from contextlib import closing
from datetime import timedelta
import io
import json
import time
from pathlib import Path
from server.app import connect
from server.common import validate_terms
from server.pilot_clock import pilot_today
from server.profiles import normalize_image
from server.try_pilot import create_demo, CITY
from server import communication as com

def visual(index):
    """Geometric example work, not a photo or an actual person's image."""
    from PIL import Image, ImageDraw
    palettes=[
        ("#e6dbcc","#536a59","#9c5847","#f5eee4"),
        ("#d5cdc0","#242b2a","#b56b38","#f7eece"),
        ("#dfcfc6","#683f45","#b6a19a","#faf1df"),
        ("#d6dce0","#354961","#b7a08a","#faf1df"),
        ("#efe5d6","#b56553","#d5a25f","#3f5849"),
    ]
    bg,deep,accent,light=palettes[index%len(palettes)]
    im=Image.new("RGB",(720,900),bg)
    d=ImageDraw.Draw(im)
    if index%3==0:
        d.rectangle((0,0,720,420),fill=deep)
        d.ellipse((140,160,590,610),fill=light)
        d.rectangle((390,480,720,900),fill=accent)
        d.line((0,720,720,350),fill=deep,width=16)
    elif index%3==1:
        d.polygon([(0,630),(720,120),(720,900),(0,900)],fill=deep)
        d.rectangle((120,100,540,580),fill=accent)
        d.ellipse((200,210,470,490),fill=light)
    else:
        d.rectangle((0,0,300,900),fill=deep)
        d.ellipse((135,160,640,660),fill=accent)
        d.rectangle((280,400,720,900),fill=light)
        d.arc((70,230,630,790),0,270,fill=deep,width=18)
    buf=io.BytesIO()
    im.save(buf,"PNG")
    return normalize_image(buf.getvalue())

def create_showcase(path):
    path=Path(path).absolute()
    password=create_demo(path)  # Exclusive creation; refuses every existing file.
    now=int(time.time())
    day=lambda offset:(pilot_today()+timedelta(days=offset)).isoformat()
    def dump(data): return json.dumps(data,ensure_ascii=False)
    with closing(connect(path)) as db:
        with db:
            ids={r["username"]:r["id"] for r in db.execute("SELECT id,username FROM users")}
            photo,model,style,makeup,studio,brand=(ids["demo_"+k] for k in ("photo","model","style","makeup","studio","brand"))
            roles={r["id"]:r["role"] for r in db.execute("SELECT id,role FROM users")}
            # Clearly synthetic example galleries, not people or impersonations.
            for index,(uid,title,kind,genre) in enumerate([
                (model,"Демо · Силуэт и линия","editorial","Модельная композиция"),
                (style,"Демо · Текстуры и цвет","portfolio","Стилистика"),
                (makeup,"Демо · Палитра beauty","portfolio","Палитра макияжа"),
                (brand,"Демо · Концепция каталога","commercial","E-commerce"),
                (photo,"Демо · Жесткий свет","editorial","Свет и цвет")
            ]):
                pid=db.execute("INSERT INTO portfolio_projects(user_id,title,description,credits,project_kind,created_at) VALUES(?,?,?,?,?,?)",(uid,title,f"Вымышленная графическая композиция: {genre}. Не фотографии реальных людей.","Синтетическая иллюстрация для демонстрации",kind,now)).lastrowid
                raw,w,h=visual(index)
                db.execute("INSERT INTO portfolio_images(project_id,image,width,height,caption,created_at) VALUES(?,?,?,?,?,?)",(pid,raw,w,h,"Демо · Геометрическая иллюстрация",now))
                if uid in (model,makeup,photo):
                    db.execute("INSERT INTO inspiration_posts VALUES(?,?)",(pid,now))
            for person,title,price,duration in [(model,"Демо · Модельная съемка",1800,60),(style,"Демо · Подбор образа",2500,90),(makeup,"Демо · Fashion-макияж",2200,60)]:
                db.execute("INSERT INTO services(user_id,title,description,price,duration,created_at) VALUES(?,?,?,?,?,?)",(person,title,"Условная ставка для демонстрации, не реальная услуга.",price,duration,now))
            db.execute("INSERT INTO professional_details VALUES(?,?,?)",(makeup,roles[makeup],dump({"techniques":"Fashion, beauty","hair_services":"Укладка","experience":"3"})))
            db.execute("INSERT INTO professional_details VALUES(?,?,?)",(style,roles[style],dump({"direction":"Editorial, минимализм","experience":"4"})))

            def terms(title,offset,role,**extra):
                return validate_terms(dict(title="Демо · "+title,concept="Вымышленная рабочая съемка; только тестовый сценарий.",
                    date=day(offset),time="13:00",city=CITY,location="Вымышленная студия «Форма»",role=role,
                    duration="90",format="tfp",currency="RUB",organizer_deliverable="Согласовать подборку кадров",
                    recipient_deliverable="Участие и подбор лучших кадров",delivery_date=day(offset+5),
                    usage="Только условное демо-портфолио, публикация по согласованию.",**extra))
            def shoot(organizer,recipient,t,status):
                rev={"pending":1,"confirmed":2,"completed":3}[status]
                sid=db.execute("INSERT INTO shoots(organizer,recipient,terms,status,revision,updated_at) VALUES(?,?,?,?,?,?)",(organizer,recipient,dump(t),status,rev,now)).lastrowid
                db.execute("INSERT INTO history(shoot_id,actor,action,revision,note,details,at) VALUES(?,?,?,?,?,'{}',?)",(sid,organizer,"created",1,"Демо · Предложение",now))
                if rev>=2:
                    db.execute("INSERT INTO history(shoot_id,actor,action,revision,note,details,at) VALUES(?,?,?,?,?,'{}',?)",(sid,recipient,"accept",2,"Демо · Согласовано",now))
                if rev>=3:
                    db.execute("INSERT INTO history(shoot_id,actor,action,revision,note,details,at) VALUES(?,?,?,?,?,'{}',?)",(sid,organizer,"complete",3,"Демо · Завершено",now))
                return sid
            # Brand and photographer have a confirmed campaign; photographer and model have a finished test editorial.
            t=terms("Каталог «Север»",10,roles[photo])
            t.update(format="paid",amount="5000",price_unit="shoot",organizer_deliverable="Демо · Техническое задание и товары",recipient_deliverable="Демо · 12 обработанных кадров",requirements="Демо · три вымышленных образа, нейтральный фон")
            t=validate_terms(t)
            brand_shoot=shoot(brand,photo,t,"confirmed")
            past=terms("Материалы editorial",-8,roles[model])
            past.update(organizer_deliverable="Демо · 8 обработанных кадров",recipient_deliverable="Демо · Список выбранных кадров")
            past_shoot=shoot(photo,model,validate_terms(past),"completed")
            pending=shoot(makeup,photo,terms("Beauty-портрет",5,roles[photo]),"pending")
            com.notify(db,photo,makeup,"shoot_invite","Демо · Новое предложение beauty",f"/shoots/{pending}",now)
            com.notify(db,photo,brand,"shoot_status","Демо · Каталог подтвержден",f"/shoots/{brand_shoot}",now)
            db.execute("INSERT INTO messages(shoot_id,sender,body,at) VALUES(?,?,?,?)",(brand_shoot,brand,"Демо · Тестовый съемочный лист готов; подтвердим образ в проекте.",now))
            db.execute("INSERT INTO messages(shoot_id,sender,body,at) VALUES(?,?,?,?)",(brand_shoot,photo,"Демо · Подготовлю схему света.",now))
            # Versioned synthetic handoff only; no links or actual files, no fake ratings.
            db.execute("INSERT INTO shoot_deliveries(shoot_id,sender,note,url,status,revision,updated_at) VALUES(?,?,?,'','submitted',1,?)",(past_shoot,photo,"Демо · Условный комплект из 8 кадров. В демо нет внешнего альбома.",now))
            db.execute("INSERT INTO delivery_events(shoot_id,sender,actor,action,revision,created_at) VALUES(?,?,?,'submitted',1,?)",(past_shoot,photo,photo,now))
            db.execute("INSERT INTO shoot_deliveries(shoot_id,sender,note,url,status,revision,updated_at) VALUES(?,?,?,'','received',2,?)",(past_shoot,model,"Демо · Условный список выбранных кадров.",now))
            db.executemany("INSERT INTO delivery_events(shoot_id,sender,actor,action,revision,created_at) VALUES(?,?,?,?,?,?)",[(past_shoot,model,model,"submitted",1,now),(past_shoot,model,photo,"received",2,now)])
            com.notify(db,model,photo,"delivery_status","Демо · Результат передан",f"/shoots/{past_shoot}/deliverables",now)

            photo_cast=db.execute("SELECT id FROM castings WHERE owner=?",(photo,)).fetchone()[0]
            brand_cast=db.execute("SELECT id FROM castings WHERE owner=?",(brand,)).fetchone()[0]
            # A real casting invitation snapshots the agreed fields. Align the test casting with that snapshot.
            brand_terms=dict(t)
            brand_terms.pop("role",None)
            db.execute("UPDATE castings SET terms=? WHERE id=?",(dump(brand_terms),brand_cast))
            photo_terms=json.loads(db.execute("SELECT terms FROM castings WHERE id=?",(photo_cast,)).fetchone()[0])
            photo_terms.pop("role",None)
            db.execute("UPDATE castings SET terms=? WHERE id=?",(dump(photo_terms),photo_cast))
            # Accepted invitation consumes one real capacity slot; other applicants remain in the private pipeline.
            db.execute("INSERT INTO casting_applications(casting_id,applicant,role,note,status,shoot_id,created_at,updated_at) VALUES(?,?,?,?,'invited',?,?,?)",(brand_cast,photo,roles[photo],"Демо · Портфолио и график готовы",brand_shoot,now,now))
            for cid,uid,stage in [(photo_cast,makeup,"shortlist"),(photo_cast,style,"reserve"),(brand_cast,model,"shortlist"),(brand_cast,makeup,"review")]:
                aid=db.execute("INSERT INTO casting_applications(casting_id,applicant,role,note,status,created_at,updated_at,revision) VALUES(?,?,?,?,'applied',?,?,2)",(cid,uid,roles[uid],"Демо · Подхожу по направлению и времени.",now,now)).lastrowid
                db.execute("INSERT INTO casting_assessments VALUES(?,?,?,?)",(aid,stage,"Демо · Приватная заметка организатора для сравнения.",now))
                owner=db.execute("SELECT owner FROM castings WHERE id=?",(cid,)).fetchone()[0]
                com.notify(db,owner,uid,"casting_application","Демо · Новый отклик",f"/castings/{cid}",now)
            team=db.execute("SELECT id FROM teams WHERE owner=?",(photo,)).fetchone()[0]
            db.execute("UPDATE teams SET brief=? WHERE id=?",("Демо · Editorial: графичная композиция и минимализм. Общий бриф; личные цены и условия отдельно.",team))
            campaign=db.execute("INSERT INTO teams(owner,shoot_id,title,brief,status,created_at,updated_at) VALUES(?,?,?,?,'active',?,?)",(brand,brand_shoot,"Демо · Кампания «Север»","Демо · Общая задача: три образа, 12 кадров, единая палитра.",now,now)).lastrowid
            for tid,uid in [(team,model),(team,style),(team,makeup),(campaign,brand),(campaign,photo),(campaign,makeup)]:
                db.execute("INSERT INTO team_members(team_id,person,role,status,created_at,updated_at) VALUES(?,?,?,'accepted',?,?)",(tid,uid,roles[uid],now,now))
            for tid,author,assignee,title,offset,stage,done in [
                (team,photo,style,"Демо · Подобрать образ",2,"preparation",0),
                (team,photo,makeup,"Демо · Согласовать палитру",1,"preparation",1),
                (team,photo,model,"Демо · Проверить образ",3,"shoot",0),
                (campaign,brand,photo,"Демо · Подготовить съемочный лист",8,"preparation",0),
                (campaign,brand,makeup,"Демо · Подготовить макияж",10,"shoot",0),
                (campaign,brand,photo,"Демо · Сдать готовые кадры",15,"delivery",0)]:
                db.execute("INSERT INTO team_tasks(team_id,author,assignee,title,notes,deadline,stage,done,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?)",(tid,author,assignee,title,"Демо · Общая задача команды",day(offset),stage,done,now,now))
            db.execute("UPDATE team_tasks SET stage='preparation',assignee=? WHERE team_id=? AND stage='unspecified'",(photo,team))
            db.execute("INSERT INTO team_messages(team_id,author,body,created_at) VALUES(?,?,?,?)",(team,style,"Демо · Варианты образа готовы, обсудим общее настроение.",now))
            db.execute("INSERT INTO team_references(team_id,author,title,url,created_at) VALUES(?,?,?,?,?)",(team,photo,"Демо · Условная ссылка (не открывать)","https://example.com/demo-reference",now))
            for tid,cat,title,qty,unit,price,actual in [(team,"studio","Демо · Студия",200,"hour",150000,None),(team,"props","Демо · Реквизит",100,"package",80000,65000),(team,"makeup","Демо · Макияж",100,"service",220000,None),(campaign,"photo_video","Демо · Фото",100,"service",500000,None),(campaign,"studio","Демо · Зал",300,"hour",150000,None)]:
                db.execute("INSERT INTO project_budget_items(team_id,category,title,quantity100,unit,price_cents,actual_cents) VALUES(?,?,?,?,?,?,?)",(tid,cat,title,qty,unit,price,actual))
            for uid,role,title,peers in [(photo,"Модель","Демо · Модели editorial",(model,style)),(brand,"Визажист","Демо · Beauty команда",(makeup,photo))]:
                db.execute("INSERT INTO saved_searches(owner,title,filters) VALUES(?,?,?)",(uid,title,dump({"role":role,"city":CITY,"sort":"recommended"})))
                coll=db.execute("INSERT INTO candidate_collections(owner,title) VALUES(?,?)",(uid,title)).lastrowid
                db.executemany("INSERT INTO collection_members(collection_id,person) VALUES(?,?)",[(coll,p) for p in peers])
                db.executemany("INSERT OR IGNORE INTO favorites(owner,person) VALUES(?,?)",[(uid,p) for p in peers])
            dialog=db.execute("INSERT INTO dialogs(person_a,person_b,updated_at) VALUES(?,?,?)",(min(photo,model),max(photo,model),now)).lastrowid
            db.executemany("INSERT INTO dialog_messages(dialog_id,sender,body,created_at) VALUES(?,?,?,?)",[(dialog,photo,"Демо · Привет! Посмотри условия творческой съемки.",now),(dialog,model,"Демо · Хорошо, сверю образ и время.",now)])
            com.notify(db,photo,model,"dialog_message","Демо · Новое сообщение",f"/dialogs/{dialog}",now)
            db.execute("UPDATE dialog_messages SET read_at=? WHERE dialog_id=? AND sender=?",(now,dialog,photo))
            for left,right,body,offset in [
                (makeup,photo,"Демо · Отправлю палитру макияжа к вечеру.",3600),
                (brand,photo,"Демо · Обсудим концепцию кампании и даты?",86400),
                (model,makeup,"Демо · Согласуем макияж и прическу.",1800),
                (brand,model,"Демо · Благодарим за отклик на съемку.",7200),
            ]:
                at=now-offset
                did=db.execute("INSERT INTO dialogs(person_a,person_b,updated_at) VALUES(?,?,?)",(min(left,right),max(left,right),at)).lastrowid
                db.execute("INSERT INTO dialog_messages(dialog_id,sender,body,created_at) VALUES(?,?,?,?)",(did,left,body,at))
                com.notify(db,right,left,"dialog_message","Демо · Новое сообщение",f"/dialogs/{did}",at)
            loc=db.execute("SELECT id FROM locations WHERE owner=?",(studio,)).fetchone()[0]
            db.execute("INSERT INTO location_favorites(user_id,location_id) VALUES(?,?)",(photo,loc))
            if db.execute("PRAGMA foreign_key_check").fetchone():
                raise RuntimeError("Showcase database integrity check failed.")
    return password
