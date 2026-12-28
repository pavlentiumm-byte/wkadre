"""Optional synthetic demo: always create a new private database, never overwrite a user file."""
from __future__ import annotations

import argparse
from contextlib import closing
from datetime import date, timedelta
from server.pilot_clock import pilot_today
import io
import json
import os
from pathlib import Path
import secrets
import tempfile
import time
from server.app import ROOT, connect, init_db, make_server, password_hash
from server.common import validate_terms
from server.profiles import normalize_image

DEMO_USERS=(
    ("demo_photo","Демо · Фотограф","Фотограф","Fashion, портрет",3000,1),
    ("demo_model","Демо · Модель","Модель","Fashion, editorial",None,1),
    ("demo_style","Демо · Стилист","Стилист","Editorial, fashion",2500,1),
    ("demo_makeup","Демо · Визажист","Визажист","Портрет, коммерция",2200,0),
    ("demo_studio","Демо · Автор локации","Другое","Студийный свет",None,0),
    ("demo_brand","Демо · Бренд","Бренд","Fashion, e-com",None,0),
)
CITY="Санкт-Петербург"

def abstract_image():
    """A synthetic color study, not a photograph, face, or real specialist's work."""
    try:
        from PIL import Image, ImageDraw
    except ImportError:
        return None
    image=Image.new("RGB",(840,1080),"#d8d1c2")
    draw=ImageDraw.Draw(image)
    draw.rectangle((0,0,840,495),fill="#354b40")
    draw.polygon([(0,650),(840,420),(840,1080),(0,1080)],fill="#a9b5a1")
    draw.ellipse((185,215,665,695),fill="#e8cdb5")
    draw.rectangle((480,720,840,1080),fill="#8b452e")
    buffer=io.BytesIO()
    image.save(buffer,"PNG")
    return normalize_image(buffer.getvalue())

def create_demo(path):
    path=Path(path).absolute()
    if path.exists() or path.is_symlink():
        raise FileExistsError("Demo database already exists.")
    if any(Path(str(path)+suffix).exists() or Path(str(path)+suffix).is_symlink() for suffix in ("-wal","-shm","-journal")):
        raise ValueError("Database sidecar already exists.")
    # O_EXCL refuses existing databases and symlinks before initialization.
    fd=os.open(path,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600)
    os.close(fd)
    password=secrets.token_urlsafe(18)
    init_db(path)
    now=int(time.time())
    day=lambda offset:(pilot_today()+timedelta(days=offset)).isoformat()
    with closing(connect(path)) as db:
        with db:
            ids={}
            for username,name,role,specialties,rate,tfp in DEMO_USERS:
                cursor=db.execute("""INSERT INTO users(username,password,name,role,city,specialties,bio,tfp,rate,created_at)
                    VALUES(?,?,?,?,?,?,?,?,?,?)""",(username,password_hash(password),name,role,CITY,specialties,
                        "Вымышленный тестовый профиль для знакомства с ВКадре. Не реальный специалист.",tfp,rate,now))
                ids[username]=cursor.lastrowid
            photo,model,style,makeup,studio,brand=[ids[u[0]] for u in DEMO_USERS]
            db.execute("INSERT INTO professional_details VALUES(?,?,?)",(model,"Модель",json.dumps({"height":"176","experience":"2"})))
            db.execute("INSERT INTO professional_details VALUES(?,?,?)",(brand,"Бренд",json.dumps({"industry":"Синтетический fashion","cooperation":"Тестовый e-com"})))
            db.execute("INSERT INTO professional_details VALUES(?,?,?)",(photo,"Фотограф",json.dumps({"turnaround":"7","genres":"Fashion, портрет"})))
            db.execute("INSERT INTO services(user_id,title,description,price,duration,created_at) VALUES(?,?,?,?,?,?)",(photo,"Демо · Портретная съемка","Условная услуга, не реальное предложение.",3000,60,now))
            project=db.execute("INSERT INTO portfolio_projects(user_id,title,description,credits,project_kind,created_at) VALUES(?,?,?,?,?,?)",
                (photo,"Демо · Цвет и форма","Синтетическая геометрическая иллюстрация для проверки интерфейса.","Тестовая графика, не фотография","editorial",now)).lastrowid
            image=abstract_image()
            if image:
                raw,w,h=image
                db.execute("INSERT INTO portfolio_images(project_id,image,width,height,caption,created_at) VALUES(?,?,?,?,?,?)",
                    (project,raw,w,h,"Демо · Геометрия, не реальная фоторабота",now))
                # Explicit demo data only, equivalent to the synthetic author's opt-in.
                db.execute("INSERT INTO inspiration_posts VALUES(?,?)",(project,now))
            for person in (model,style,makeup):
                for offset in (3,7):
                    db.execute("INSERT INTO availability_slots(user_id,starts,ends,kind) VALUES(?,?,?,?)",(person,day(offset)+"T12:00",day(offset)+"T17:00","free"))
            terms=validate_terms({"title":"Демо · Fashion editorial","concept":"Вымышленная тестовая съемка, не реальное приглашение.","date":day(3),"time":"13:00","city":CITY,"location":"Вымышленная студия","role":"Модель","duration":"90","format":"tfp","currency":"RUB"})
            sid=db.execute("INSERT INTO shoots(organizer,recipient,terms,status,updated_at) VALUES(?,?,?,'pending',?)",(photo,model,json.dumps(terms,ensure_ascii=False),now)).lastrowid
            db.execute("INSERT INTO history(shoot_id,actor,action,revision,note,details,at) VALUES(?,?,?,?,?,?,?)",(sid,photo,"created",1,"","{}",now))
            db.execute("INSERT INTO notifications(recipient,actor,category,label,path,created_at) VALUES(?,?,?,?,?,?)",(model,photo,"shoot_invite","Демо · Новое предложение съемки",f"/shoots/{sid}",now))
            cterms=dict(terms,title="Демо · Кастинг на editorial",date=day(7),role="Стилист")
            cid=db.execute("INSERT INTO castings(owner,terms,deadline,status,created_at,updated_at) VALUES(?,?,?,'open',?,?)",(photo,json.dumps(cterms,ensure_ascii=False),day(5),now,now)).lastrowid
            db.executemany("INSERT INTO casting_roles(casting_id,role,capacity) VALUES(?,?,?)",[(cid,"Стилист",1),(cid,"Визажист",1)])
            bterms=dict(terms,title="Демо · Брендовый e-com",concept="Тестовый бренд собирает команду для вымышленного каталога.",date=day(10),role="Фотограф",format="paid",amount="3000")
            bid=db.execute("INSERT INTO castings(owner,terms,deadline,status,created_at,updated_at) VALUES(?,?,?,'open',?,?)",(brand,json.dumps(bterms,ensure_ascii=False),day(8),now,now)).lastrowid
            db.executemany("INSERT INTO casting_roles(casting_id,role,capacity) VALUES(?,?,?)",[(bid,"Фотограф",1),(bid,"Модель",2),(bid,"Визажист",1)])
            db.execute("""INSERT INTO locations(owner,title,kind,city,area,light,equipment,description,hourly_rate,min_minutes,status,created_at,updated_at)
                VALUES(?,?,?,?,?,?,?,?,?,?,'active',?,?)""",(studio,"Демо · Студия «Форма»","studio",CITY,"Вымышленная локация","mixed","Условная циклорама, софтбокс","Только пример, не существует и не бронируется.",1500,60,now,now))
            tid=db.execute("INSERT INTO teams(owner,title,brief,status,created_at,updated_at) VALUES(?,?,?,'active',?,?)",
                (photo,"Демо · Творческая команда","Условный проект для проверки приглашений, задач и референсов.",now,now)).lastrowid
            db.execute("INSERT INTO team_members(team_id,person,role,status,created_at,updated_at) VALUES(?,?,?,'accepted',?,?)",(tid,photo,"Фотограф",now,now))
            db.execute("INSERT INTO team_tasks(team_id,author,title,notes,deadline,created_at,updated_at) VALUES(?,?,?,?,?,?,?)",(tid,photo,"Демо · Собрать мудборд","Вымышленная задача.",day(2),now,now))
            if db.execute("PRAGMA foreign_key_check").fetchone():
                raise RuntimeError("Demo database integrity check failed.")
    return password

def main():
    parser=argparse.ArgumentParser(description="Wkadre local synthetic demo; creates a new database each time")
    parser.add_argument("--port",default=8081,type=int)
    parser.add_argument("--showcase",action="store_true",help="Create richer synthetic examples in a new private database")
    args=parser.parse_args()
    base=ROOT/".pilot-data"
    base.mkdir(mode=0o700,parents=True,exist_ok=True)
    folder=Path(tempfile.mkdtemp(prefix="demo-",dir=base))
    path=folder/"demo.sqlite3"
    if args.showcase:
        from server.showcase import create_showcase
        password=create_showcase(path)
    else:
        password=create_demo(path)
    print("Только локальный пилот и вымышленные материалы. Даты и время: МСК (UTC+03).",flush=True)
    print(f"База: {path}",flush=True)
    print("Тестовые логины: "+", ".join(u[0] for u in DEMO_USERS),flush=True)
    print("Общий случайный пароль только для этих демо-аккаунтов: "+password,flush=True)
    server=make_server(port=args.port,db_path=path,closed_registration=True)
    print(f"Открой http://127.0.0.1:{server.server_port}/ (Ctrl+C для остановки)",flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()

if __name__=="__main__":
    main()
