"""Network integration tests for the pilot with separate cookie jars and a temporary SQLite database."""
import http.cookiejar
import json
from datetime import date,timedelta
import re
import tempfile
import threading
import unittest
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from server.app import make_server, connect
from server.pilot_clock import pilot_today


class Client:
    def __init__(self, base):
        self.base = base
        self.jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar))
        self.csrf = ""

    def request(self, path, data=None, csrf=True):
        if data is not None:
            data = dict(data)
            if csrf:
                data["csrf"] = self.csrf
            data = urllib.parse.urlencode(data).encode()
        try:
            response = self.opener.open(self.base+path, data, timeout=5)
        except urllib.error.HTTPError as error:
            response = error
        with response:
            text = response.read().decode()
            found = re.search(r'name="csrf" value="([^"]+)"', text)
            if found:
                self.csrf = found[1]
            return response.status, text

    def register(self, username, name, role):
        self.request("/")
        return self.request("/register",{"username": username, "name": name, "role": role, "password": "test-password-123"})


class PilotTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = Path(self.temp.name)/"test.sqlite3"
        self.server = make_server(port=0, db_path=self.db)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = f"http://127.0.0.1:{self.server.server_port}"
        self.a, self.b, self.c = (Client(self.base) for _ in range(3))
        self.assertEqual(self.a.register("alice", "Alice test", "Фотограф")[0],200)
        self.assertEqual(self.b.register("bob", "Bob test", "Модель")[0],200)
        self.assertEqual(self.c.register("eve", "Eve test", "Стилист")[0],200)
        self.terms={"title":"Test shoot", "concept":"<script>alert(1)</script>", "date":(pilot_today()+timedelta(days=20)).isoformat(),
                    "time":"12:00", "city":"Test only", "location":"Synthetic studio", "role":"Модель",
                    "duration":"90", "format":"tfp", "currency":"RUB", "amount":"",
                    "requirements":"5 photos", "comment":""}

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()
        self.temp.cleanup()

    def invite(self):
        status, page = self.a.request("/people/2/invite", self.terms)
        self.assertEqual(status,200)
        self.assertIn("На согласовании",page)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;",page)
        self.assertNotIn("<script>alert(1)</script>",page)

    def test_showcase_fresh_seed_has_independent_real_routes(self):
        from server.showcase import create_showcase
        demo_path=self.db.parent/"showcase.sqlite3"
        pw=create_showcase(demo_path)
        with connect(demo_path) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM users").fetchone()[0],6)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM shoot_reviews").fetchone()[0],0)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM shoots").fetchone()[0],4)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM shoot_deliveries").fetchone()[0],2)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM casting_applications").fetchone()[0],5)
            self.assertFalse(db.execute("PRAGMA foreign_key_check").fetchall())
            self.assertEqual(db.execute("PRAGMA integrity_check").fetchone()[0],"ok")
        with self.assertRaises(FileExistsError):
            create_showcase(demo_path)
        with self.assertRaises(FileExistsError):
            create_showcase(self.db)
        server=make_server(port=0,db_path=demo_path,closed_registration=True)
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        try:
            photo,model,makeup,brand=[Client(f"http://127.0.0.1:{server.server_port}") for _ in range(4)]
            for client,role in ((photo,"photo"),(model,"model"),(makeup,"makeup"),(brand,"brand")):
                client.request("/")
                self.assertEqual(client.request("/login",{"username":"demo_"+role,"password":pw})[0],200)
                self.assertIn("Твои люди.",client.request("/")[1])
                self.assertIn("Демо",client.request("/catalog")[1])
                self.assertIn("Демо",client.request("/portfolio")[1])
            self.assertIn("Демо · Студия",photo.request("/locations")[1])
            self.assertIn("Демо · Реквизит",photo.request("/teams/1/budget")[1])
            self.assertIn("Демо · Фото",brand.request("/teams/2/budget")[1])
            self.assertEqual(model.request("/teams/1/budget")[0],404)
            self.assertEqual(makeup.request("/teams/2/budget")[0],404)
            self.assertEqual(brand.request("/teams/1/budget")[0],404)
            self.assertIn("Демо · Editorial",makeup.request("/teams/1")[1])
            self.assertIn("12 обработанных кадров",photo.request("/shoots/2")[1])
            self.assertEqual(makeup.request("/shoots/2")[0],404)
            self.assertIn("Условный комплект из 8 кадров",model.request("/shoots/3/deliverables")[1])
            self.assertEqual(makeup.request("/shoots/3/deliverables")[0],404)
            self.assertIn("Демо · Приватная заметка",brand.request("/castings/2")[1])
            self.assertNotIn("Демо · Приватная заметка",model.request("/castings/2")[1])
            self.assertIn("Демо · Модели editorial",photo.request("/collections")[1])
            self.assertNotIn("Демо · Модели editorial",model.request("/collections")[1])
        finally:
            server.shutdown();server.server_close();thread.join()

    def test_demo_csp_static_allowlist_and_cross_origin_posts(self):
        with self.a.opener.open(self.base+"/demo/") as r:
            self.assertEqual(r.headers["X-Frame-Options"],"DENY")
            self.assertIn("connect-src 'none'",r.headers["Content-Security-Policy"])
            self.assertIn("form-action 'none'",r.headers["Content-Security-Policy"])
        with self.a.opener.open(self.base+"/demo/app.js") as r:
            self.assertEqual(r.status,200)
        for route in ("/demo/../server/app.py","/demo/.pilot-data/wkadre.sqlite3","/demo/assets/demo/unknown.txt"):
            try:
                self.a.opener.open(self.base+route)
                self.fail("Invalid demo path should not load")
            except urllib.error.HTTPError as r:
                self.assertEqual(r.code,404)
                self.assertIn("script-src 'sha256-",r.headers["Content-Security-Policy"])
                self.assertEqual(r.headers["X-Frame-Options"],"DENY")
        self.a.request("/profile")
        fields={"csrf":self.a.csrf,"name":"Forged","role":"Фотограф"}
        payload=urllib.parse.urlencode(fields).encode()
        with self.assertRaises(urllib.error.HTTPError) as cm:
            self.a.opener.open(urllib.request.Request(self.base+"/profile",payload,{"Origin":"https://unrelated.invalid"}))
        self.assertEqual(cm.exception.code,403)
        self.assertNotIn("Forged",self.a.request("/profile")[1])
        with self.assertRaises(urllib.error.HTTPError) as cm:
            self.a.opener.open(urllib.request.Request(self.base+"/profile",payload,{"Sec-Fetch-Site":"cross-site"}))
        self.assertEqual(cm.exception.code,403)
        self.assertNotIn("Forged",self.a.request("/profile")[1])

    def test_moscow_clock_day_boundary_and_actual_end(self):
        from datetime import datetime, timezone
        from unittest.mock import patch
        from server import pilot_clock, availability, reviews, project_plan, castings
        import json
        instant=datetime(2027,1,2,21,30,tzinfo=timezone.utc)
        self.assertEqual(pilot_clock.pilot_now(instant),datetime(2027,1,3,0,30))
        self.assertEqual(pilot_clock.pilot_today(instant).isoformat(),"2027-01-03")
        with self.assertRaises(ValueError):
            pilot_clock.pilot_now(datetime(2027,1,3,0,30))
        with patch("server.pilot_clock.utc_now",return_value=instant):
            self.assertFalse(castings.open_for_applications({"status":"open","deadline":"2027-01-02"}))
            self.assertTrue(castings.open_for_applications({"status":"open","deadline":"2027-01-03"}))
            self.assertEqual(project_plan.task_label({"done":0,"deadline":"2027-01-02"}),"В работе · срок прошел")
            self.assertEqual(self.a.request("/catalog?available_date=2027-01-02")[0],400)
            self.assertEqual(self.a.request("/catalog?available_date=2027-01-03&available_time=00:15")[0],400)
            self.assertEqual(self.a.request("/catalog?available_date=2027-01-03&available_time=00:40")[0],200)
            self.assertEqual(self.b.request("/availability",{"day":"2027-01-03","clock":"00:15","duration":"60","kind":"free"})[0],400)
            self.assertEqual(self.b.request("/availability",{"day":"2027-01-03","clock":"00:40","duration":"60","kind":"free"})[0],200)
            self.assertTrue(reviews.ended({"terms":json.dumps(dict(self.terms,date="2027-01-03",time="00:00",duration="30"))}))
            self.assertFalse(reviews.ended({"terms":json.dumps(dict(self.terms,date="2027-01-03",time="00:00",duration="31"))}))
            self.assertEqual(self.a.request("/people/2/invite",dict(self.terms,date="2027-01-03",time="00:00",duration="30"))[0],200)
            self.assertEqual(self.b.request("/shoots/1/transition",{"revision":"1","action":"accept"})[0],200)
            self.assertIn("Время съемки прошло",self.a.request("/communication/inbox-panel")[1])
            self.assertIn("МСК (UTC+03)",self.a.request("/calendar")[1])
            with connect(self.db) as db:
                t=json.loads(db.execute("SELECT terms FROM shoots WHERE id=1").fetchone()[0])
                self.assertEqual((t["date"],t["time"]),("2027-01-03","00:00"))

    def test_pricing_hypothesis_has_no_purchase_or_subscription(self):
        guest=Client(self.base)
        self.assertEqual(guest.request("/plans")[0],401)
        status,page=self.a.request("/plans")
        self.assertEqual(status,200)
        for label in ("Free","Pro","Business","199-399 ₽/мес","790-1490 ₽/мес","не действующие тарифы","ничего нельзя купить"):
            self.assertIn(label,page)
        self.assertNotIn('action="/plans',page)
        self.assertEqual(self.a.request("/plans",{"plan":"Pro"})[0],404)
        self.assertIn("Идея будущей подписки",self.a.request("/settings")[1])
        self.assertIn("МСК (UTC+03)",self.a.request("/people/2/invite")[1])

    def test_private_project_budget_exact_rounding_and_archive(self):
        self.assertEqual(self.a.request("/teams/new",{"title":"Test project","brief":"General brief","shoot":""})[0],200)
        route="/teams/1/budget"
        row={"category":"studio","title":"Private studio estimate","quantity":"1,25","unit":"hour","price":"0.02","actual":"0.02"}
        self.assertIn("Только организатор",self.a.request(route)[1])
        self.assertEqual(self.b.request(route)[0],404)
        self.assertEqual(self.a.request(route,row,csrf=False)[0],403)
        for changes in ({"quantity":"0"},{"quantity":"1.001"},{"price":"-1"},{"price":"1e2"},{"actual":"NaN"},{"category":"bad"},{"unit":"bad"}):
            self.assertEqual(self.a.request(route,dict(row,**changes))[0],400,changes)
        self.assertEqual(self.a.request(route,row)[0],200)
        page=self.a.request(route)[1]
        self.assertIn("0,03 ₽",page)
        self.assertIn("0,02 ₽",page)
        self.assertIn("1 из 1 строк",page)
        self.assertEqual(self.a.request(route,dict(row,title="Second private item",quantity="2",price="1000.27",actual=""))[0],200)
        page=self.a.request(route)[1]
        self.assertIn("2 000,57 ₽",page)
        self.assertIn("1 из 2 строк",page)
        self.assertEqual(self.a.request("/teams/1/invite",{"person":"2","role":"Модель"})[0],200)
        self.assertEqual(self.b.request(route)[0],404)
        self.assertEqual(self.b.request("/teams/1/respond",{"decision":"accept"})[0],200)
        self.assertNotIn("Личная смета проекта",self.b.request("/teams/1")[1])
        self.assertNotIn("Private studio estimate",self.b.request("/teams/1")[1])
        self.assertEqual(self.b.request(route)[0],404)
        self.assertEqual(self.b.request(route,row)[0],404)
        self.assertEqual(self.b.request(route+"/1/edit")[0],404)
        self.assertEqual(self.b.request(route+"/1/delete",{"revision":"1","confirm":"1"})[0],404)
        self.assertEqual(self.a.request(route+"/1/edit",dict(row,revision="1",actual="0"))[0],200)
        self.assertEqual(self.a.request(route+"/1/edit",dict(row,revision="1"))[0],409)
        self.assertEqual(self.a.request(route+"/1/delete",{"revision":"1","confirm":"1"})[0],409)
        self.assertEqual(self.a.request(route+"/1/delete",{"revision":"2","confirm":"0"})[0],400)
        self.assertEqual(self.a.request("/teams/1/state",{"revision":"1","state":"archived"})[0],200)
        self.assertIn("Private studio estimate",self.a.request(route)[1])
        self.assertNotIn('name="quantity"',self.a.request(route)[1])
        self.assertEqual(self.a.request(route,row)[0],403)
        self.assertEqual(self.a.request(route+"/1/edit")[0],403)
        self.assertEqual(self.a.request(route+"/1/delete",{"revision":"2","confirm":"1"})[0],403)
        from server.accounts import own_export
        with connect(self.db) as db:
            exported=own_export(db,1)["my_team_budgets"]
            self.assertEqual(len(exported),2)
            self.assertEqual(exported[0]["quantity100"],125)
            self.assertEqual(exported[0]["actual_cents"],0)
            self.assertIsNone(exported[1]["actual_cents"])
            self.assertEqual(own_export(db,2)["my_team_budgets"],[])
        self.assertEqual(self.a.request("/teams/1/state",{"revision":"2","state":"active"})[0],200)
        self.assertEqual(self.a.request(route+"/1/delete",{"revision":"2","confirm":"1"})[0],200)
        self.assertNotIn("Private studio estimate",self.a.request(route)[1])

    def test_team_task_stages_and_private_personal_deadlines(self):
        self.assertEqual(self.a.request("/teams/new",{"title":"General project","brief":"Shared brief"})[0],200)
        self.assertEqual(self.a.request("/teams/1/invite",{"person":"2","role":"Модель"})[0],200)
        self.assertEqual(self.b.request("/teams/1/respond",{"decision":"accept"})[0],200)
        due=(pilot_today()-timedelta(days=1)).isoformat()
        task={"title":"Prepare garment test","notes":"General team task","assignee":"2","deadline":due,"stage":"preparation"}
        self.assertEqual(self.a.request("/teams/1/tasks",dict(task,stage="bad"))[0],400)
        self.assertEqual(self.a.request("/teams/1/tasks",task)[0],200)
        self.assertIn("Подготовка · 0 из 1",self.b.request("/teams/1")[1])
        self.assertIn("срок прошел",self.b.request("/teams/1")[1])
        self.assertIn("Prepare garment test",self.b.request("/calendar")[1])
        self.assertIn("Prepare garment test",self.b.request("/communication/inbox-panel")[1])
        self.assertNotIn("Prepare garment test",self.a.request("/calendar")[1])
        self.assertNotIn("Prepare garment test",self.c.request("/calendar")[1])
        self.assertEqual(self.a.request("/teams/1/tasks/1/edit",dict(task,revision="1",stage="shoot"))[0],200)
        self.assertIn("День съемки · 0 из 1",self.b.request("/teams/1")[1])
        self.assertEqual(self.b.request("/teams/1/tasks/1/toggle",{"revision":"1"})[0],409)
        self.assertEqual(self.b.request("/teams/1/tasks/1/toggle",{"revision":"2"})[0],200)
        self.assertIn("День съемки · 1 из 1",self.b.request("/teams/1")[1])
        self.assertNotIn("Prepare garment test",self.b.request("/calendar")[1])
        # Migration of old task table is non-destructive and explicit about unspecified stages.
        import sqlite3
        from server import project_plan
        db=sqlite3.connect(":memory:")
        try:
            db.execute("CREATE TABLE team_tasks(id INTEGER PRIMARY KEY,title TEXT)")
            db.execute("INSERT INTO team_tasks VALUES(1,'Existing task')")
            project_plan.migrate(db)
            project_plan.migrate(db)
            self.assertEqual(db.execute("SELECT title,stage FROM team_tasks").fetchone(),("Existing task","unspecified"))
        finally:
            db.close()

    def test_private_result_delivery_versions_and_deadlines(self):
        day=(pilot_today()-timedelta(days=4)).isoformat()
        terms=dict(self.terms,date=day,delivery_date=(pilot_today()-timedelta(days=1)).isoformat(),
                   organizer_deliverable="Retouched photos",recipient_deliverable="Selected frames")
        self.assertEqual(self.a.request("/people/2/invite",terms)[0],200)
        route="/shoots/1/deliverables"
        send={"sender":"1","delivery_revision":"0","action":"submit","note":"<Synthetic delivery>","url":"https://example.com/album","confirm":"1"}
        self.assertEqual(self.a.request(route,send)[0],403)
        self.assertEqual(self.b.request("/shoots/1/transition",{"revision":"1","action":"accept"})[0],200)
        self.assertIn("Отправка открывается",self.a.request(route)[1])
        self.assertIn("Сроки моей передачи материалов",self.a.request("/calendar")[1])
        self.assertIn("срок прошел",self.b.request("/calendar")[1])
        self.assertEqual(self.a.request(route,send)[0],403)
        self.assertEqual(self.a.request("/shoots/1/transition",{"revision":"2","action":"complete"})[0],200)
        self.assertIn("Передать результат",self.a.request("/communication/inbox-panel")[1])
        self.assertEqual(self.c.request(route)[0],404)
        self.assertEqual(self.c.request(route,send)[0],404)
        self.assertEqual(self.b.request(route,send)[0],403)
        self.assertEqual(self.a.request(route,send,csrf=False)[0],403)
        self.assertEqual(self.a.request(route,dict(send,confirm=""))[0],403)
        for link in ("http://example.com/a","https://u:pass@example.com/a","https://example.com/a?token=secret","https://example.com/a#secret","https://127.0.0.1/a","https://example.com:8443/a"):
            self.assertEqual(self.a.request(route,dict(send,url=link))[0],400,link)
        self.assertEqual(self.a.request(route,send)[0],200)
        page=self.b.request(route)[1]
        self.assertIn("&lt;Synthetic delivery&gt;",page)
        self.assertIn("https://example.com/album",page)
        self.assertNotIn("https://example.com/album",self.b.request("/notifications")[1])
        self.assertIn("Проверь полученный результат",self.b.request("/communication/inbox-panel")[1])
        self.assertNotIn("https://example.com/album",self.b.request("/shoots/1")[1])
        self.assertEqual(self.a.request("/teams/new",{"title":"Test shared team","brief":"General brief","shoot":"1"})[0],200)
        self.assertEqual(self.a.request("/teams/1/invite",{"person":"3","role":"Стилист"})[0],200)
        self.assertEqual(self.c.request("/teams/1/respond",{"decision":"accept"})[0],200)
        self.assertNotIn("https://example.com/album",self.c.request("/teams/1")[1])
        self.assertEqual(self.c.request(route)[0],404)
        self.assertEqual(self.a.request(route,send)[0],409)
        self.assertEqual(self.a.request(route,{"sender":"1","delivery_revision":"1","action":"receive","confirm":"1"})[0],403)
        self.assertEqual(self.b.request(route,{"sender":"1","delivery_revision":"1","action":"request_changes","response_note":"Please change crop"})[0],200)
        self.assertIn("Please change crop",self.a.request(route)[1])
        self.assertEqual(self.a.request(route,dict(send,delivery_revision="2",note="Second version",url="https://example.com/revised"))[0],200)
        self.assertNotIn("https://example.com/album",self.b.request(route)[1])
        self.assertEqual(self.b.request(route,{"sender":"1","delivery_revision":"1","action":"receive","confirm":"1"})[0],409)
        self.assertEqual(self.b.request(route,{"sender":"1","delivery_revision":"3","action":"receive","confirm":"1"})[0],200)
        self.assertIn("Получение отмечено",self.a.request(route)[1])
        self.assertNotIn("Опубликовать отзыв",self.a.request("/shoots/1")[1])
        # Opposite direction is independent, and only own material is exported.
        self.assertEqual(self.b.request(route,{"sender":"2","delivery_revision":"0","action":"submit","note":"Own selected frames","url":"","confirm":"1"})[0],200)
        self.assertIn("Own selected frames",self.a.request(route)[1])
        self.assertEqual(self.a.request(route,{"sender":"2","delivery_revision":"1","action":"receive","confirm":"1"})[0],200)
        from server.accounts import own_export
        with connect(self.db) as db:
            self.assertEqual(own_export(db,1)["my_sent_deliverables"][0]["url"],"https://example.com/revised")
            self.assertEqual(own_export(db,2)["my_sent_deliverables"][0]["url"],"")
            self.assertEqual(own_export(db,3)["my_sent_deliverables"],[])
            self.assertEqual(db.execute("SELECT COUNT(*) FROM delivery_events").fetchone()[0],6)
        self.assertEqual(self.b.request("/people/1/block",{"confirm":"1"})[0],200)
        self.assertNotIn("https://example.com/revised",self.b.request(route)[1])
        self.assertEqual(self.a.request(route,dict(send,delivery_revision="4"))[0],403)
        self.assertEqual(self.a.request(route,{"sender":"1","delivery_revision":"4","action":"withdraw","confirm":"1"})[0],200)
        self.assertIn("Передача отозвана",self.b.request(route)[1])
        self.assertNotIn("https://example.com/revised",self.a.request(route)[1])

    def test_future_completed_shoot_cannot_deliver_yet(self):
        future=(pilot_today()+timedelta(days=3)).isoformat()
        self.assertEqual(self.a.request("/people/2/invite",dict(self.terms,date=future))[0],200)
        self.assertEqual(self.b.request("/shoots/1/transition",{"revision":"1","action":"accept"})[0],200)
        self.assertEqual(self.a.request("/shoots/1/transition",{"revision":"2","action":"complete"})[0],200)
        self.assertEqual(self.a.request("/shoots/1/deliverables",{"sender":"1","delivery_revision":"0","action":"submit","note":"Early","confirm":"1"})[0],403)
        self.assertIn("Отправка открывается",self.b.request("/shoots/1/deliverables")[1])

    def test_private_saved_filters_and_collections(self):
        import json
        self.assertEqual(self.b.request("/profile",{"name":"Bob test","role":"Модель","city":"Test only","specialties":"Fashion","rate":"3000","tfp":"1"})[0],200)
        search="/catalog?"+urllib.parse.urlencode({"role":"Модель","city":"Test only","max_rate":"4000","tfp":"1"})
        page=self.a.request(search)[1]
        self.assertIn("Bob test",page)
        self.assertIn("Сохранить текущие фильтры",page)
        with connect(self.db) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM saved_searches").fetchone()[0],0)
            notifications=db.execute("SELECT COUNT(*) FROM notifications").fetchone()[0]
        data={"title":"Private search <test>","filter_role":"Модель","filter_city":"Test only","filter_max_rate":"4000","filter_tfp":"1"}
        self.assertEqual(self.a.request("/saved-searches",data,csrf=False)[0],403)
        self.assertEqual(self.a.request("/saved-searches",dict(data,filter_available_date="2027-01-03"))[0],400)
        self.assertEqual(self.a.request("/saved-searches",dict(data,filter_min_height="500"))[0],400)
        self.assertEqual(self.a.request("/saved-searches",data)[0],200)
        self.assertIn("Private search &lt;test&gt;",self.a.request("/saved-searches")[1])
        self.assertNotIn("Private search",self.b.request("/saved-searches")[1])
        self.assertEqual(self.b.request("/saved-searches/1")[0],404)
        self.assertEqual(self.b.request("/saved-searches/1/delete",{"confirm":"1"})[0],404)
        self.assertIn("Bob test",self.a.request("/saved-searches/1")[1])
        self.assertEqual(self.a.request("/saved-searches",data)[0],409)
        self.assertEqual(self.a.request("/collections",{"title":"Project shortlist"})[0],200)
        self.assertEqual(self.b.request("/collections/1")[0],404)
        self.assertEqual(self.b.request("/people/3/collection",{"collection":"1"})[0],404)
        self.assertEqual(self.a.request("/people/2/collection",{"collection":"1"},csrf=False)[0],403)
        self.assertEqual(self.a.request("/people/2/collection",{"collection":"1"})[0],200)
        self.assertEqual(self.a.request("/people/2/collection",{"collection":"1"})[0],200)
        self.assertIn("Bob test",self.a.request("/collections/1")[1])
        self.assertNotIn("Project shortlist",self.b.request("/collections")[1])
        self.assertEqual(self.b.request("/collections/1/members/2/remove",{})[0],404)
        self.assertEqual(self.a.request("/people/3/collection",{"title":"Stylist list"})[0],200)
        self.assertIn("Eve test",self.a.request("/collections/2")[1])
        self.assertEqual(self.a.request("/collections/2/members/3/remove",{})[0],200)
        self.assertNotIn("Eve test",self.a.request("/collections/2")[1])
        with connect(self.db) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM collection_members").fetchone()[0],1)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM notifications").fetchone()[0],notifications)
            from server.accounts import own_export
            self.assertEqual(json.loads(own_export(db,1)["my_saved_searches"][0]["filters"])["role"],"Модель")
            self.assertEqual(own_export(db,2)["my_collections"],[])
        self.assertEqual(self.b.request("/people/1/block",{"confirm":"1"})[0],200)
        self.assertNotIn("Bob test",self.a.request("/collections/1")[1])
        self.assertNotIn("Bob test",self.a.request("/saved-searches/1")[1])
        self.assertEqual(self.a.request("/people/2/collection",{"collection":"1"})[0],404)
        self.assertEqual(self.a.request("/collections/1/delete",{"confirm":"1"})[0],200)
        self.assertEqual(self.a.request("/saved-searches/1/delete",{"confirm":"1"})[0],200)
        self.assertEqual(self.a.request("/saved-searches/1")[0],404)

    def test_catalog_pages_exact_count_and_cover_selection(self):
        import io
        from PIL import Image
        buf=io.BytesIO()
        Image.new("RGB",(32,32),"green").save(buf,"JPEG")
        raw=buf.getvalue()
        with connect(self.db) as db:
            for n in range(26):
                db.execute("INSERT INTO users(username,password,name,role,created_at) VALUES(?,?,?,?,0)",(f"synthetic_{n}","not-login",f"Candidate {n:02d}","Модель"))
            for title,kind in [("Snap set","snaps"),("Portfolio set","portfolio"),("Editorial set","editorial")]:
                pid=db.execute("INSERT INTO portfolio_projects(user_id,title,description,credits,project_kind,created_at) VALUES(2,?,'','',?,0)",(title,kind)).lastrowid
                db.execute("INSERT INTO portfolio_images(project_id,image,width,height,caption,created_at) VALUES(?,?,32,32,'synthetic',0)",(pid,raw))
        page=self.a.request("/catalog")[1]
        self.assertIn("Найдено: 28",page)
        self.assertEqual(page.count('class="card pilot-person"'),24)
        second=self.a.request("/catalog?page=2")[1]
        self.assertIn("Найдено: 28",second)
        self.assertEqual(second.count('class="card pilot-person"'),4)
        self.assertEqual(self.a.request("/catalog?page=0")[0],400)
        page=self.a.request("/people/2")[1]
        self.assertIn('class="pilot-profile-cover"><img loading="lazy" src="/portfolio/images/2"',page)
        self.assertEqual(self.b.request("/profile/cover",{"mode":"image","image":"1"})[0],404)
        self.assertEqual(self.a.request("/profile/cover",{"mode":"image","image":"3"})[0],404)
        self.assertEqual(self.b.request("/profile/cover",{"mode":"image","image":"3"},csrf=False)[0],403)
        self.assertEqual(self.b.request("/profile/cover",{"mode":"image","image":"3"})[0],200)
        self.assertIn('class="pilot-profile-cover"><img loading="lazy" src="/portfolio/images/3"',self.a.request("/people/2")[1])
        # Moving selected series to snaps clears the selected cover; no automatic fallback.
        self.assertEqual(self.b.request("/portfolio/3/edit",{"title":"Moved to snaps","kind":"snaps"})[0],200)
        self.assertIn('class="pilot-profile-placeholder"',self.a.request("/people/2")[1])
        self.assertEqual(self.b.request("/profile/cover",{"mode":"auto"})[0],200)
        self.assertIn('class="pilot-profile-cover"><img loading="lazy" src="/portfolio/images/2"',self.a.request("/people/2")[1])
        self.assertEqual(self.b.request("/profile/cover",{"mode":"none"})[0],200)
        self.assertIn('class="pilot-profile-placeholder"',self.a.request("/people/2")[1])
        self.assertEqual(self.b.request("/profile/cover",{"mode":"image","image":"2"})[0],200)
        self.assertEqual(self.b.request("/portfolio/images/2/delete",{"confirm":"1"})[0],200)
        self.assertIn('class="pilot-profile-placeholder"',self.a.request("/people/2")[1])

    def test_pwa_manifest_icons_and_static_requests_no_session(self):
        import json, io, base64, hashlib
        from PIL import Image
        client=Client(self.base)
        with connect(self.db) as db:
            before=db.execute("SELECT COUNT(*) FROM sessions").fetchone()[0]
        with client.opener.open(self.base+"/manifest.webmanifest") as r:
            self.assertEqual(r.headers.get_content_type(),"application/manifest+json")
            self.assertEqual(r.headers["Cache-Control"],"no-store")
            self.assertIsNone(r.headers.get("Set-Cookie"))
            manifest=json.loads(r.read())
        self.assertEqual(manifest["display"],"standalone")
        self.assertEqual(manifest["scope"],"/")
        self.assertEqual(manifest["start_url"],"/")
        for icon in manifest["icons"]:
            with client.opener.open(self.base+icon["src"]) as r:
                self.assertEqual(r.headers.get_content_type(),"image/png")
                self.assertEqual(r.headers["Cache-Control"],"no-store")
                self.assertIsNone(r.headers.get("Set-Cookie"))
                self.assertEqual(Image.open(io.BytesIO(r.read())).size,tuple(map(int,icon["sizes"].split("x"))))
        with client.opener.open(self.base+"/pwa/apple-touch-icon.png") as r:
            self.assertEqual(Image.open(io.BytesIO(r.read())).size,(180,180))
        with client.opener.open(self.base+"/pwa-register.js") as r:
            integrity="sha256-"+base64.b64encode(hashlib.sha256(r.read()).digest()).decode()
        with client.opener.open(self.base+"/pwa-worker.js") as r:
            self.assertEqual(r.headers.get_content_type(),"text/javascript")
            self.assertIsNone(r.headers.get("Set-Cookie"))
        with connect(self.db) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM sessions").fetchone()[0],before)
        with self.a.opener.open(self.base+"/app-install") as r:
            page=r.read().decode()
            self.assertIn('integrity="'+integrity+'"',page)
            self.assertIn("script-src '"+integrity+"'",r.headers["Content-Security-Policy"])
            self.assertIn('rel="manifest"',page)
            self.assertIn("worker-src 'self'",r.headers["Content-Security-Policy"])
            self.assertIn("no-store",r.headers["Cache-Control"])
            self.assertIn("HTTPS",page)
        self.assertEqual(self.a.request("/pwa/make_icons.py")[0],404)
        self.assertEqual(self.b.request("/pwa/../app.py")[0],404)

    def test_brief_templates_safe_copy_and_legacy_terms(self):
        import json
        for key in ("tfp","commercial","fashion","catalog","beauty"):
            status,page=self.a.request("/people/2/invite?template="+key)
            self.assertEqual(status,200)
            self.assertIn('name="delivery_date"',page)
            self.assertIn('name="date" type="date" value=""',page)
            self.assertIn('name="location" type="text" value=""',page)
        self.assertEqual(self.a.request("/castings/new?template=bad")[0],400)
        self.assertIn("Каталожная съемка",self.a.request("/castings/new?template=catalog")[1])
        self.assertEqual(self.a.request("/people/2/invite?template=unknown")[0],400)
        with connect(self.db) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM shoots").fetchone()[0],0)
        terms=dict(self.terms,format="paid",amount="5000",price_unit="hour",
                   organizer_deliverable="Private organizer deliverable",recipient_deliverable="Retouched files",
                   delivery_date=(pilot_today()+timedelta(days=25)).isoformat(),usage="<Private usage>")
        self.assertEqual(self.a.request("/people/2/invite",dict(terms,price_unit="bad"))[0],400)
        self.assertEqual(self.a.request("/people/2/invite",dict(terms,delivery_date="2020-01-01"))[0],400)
        self.assertEqual(self.a.request("/people/2/invite",terms)[0],200)
        page=self.b.request("/shoots/1")[1]
        self.assertIn("За час",page)
        self.assertIn("&lt;Private usage&gt;",page)
        self.assertEqual(self.c.request("/shoots/1")[0],404)
        status,page=self.a.request("/people/3/invite?copy=1")
        self.assertEqual(status,200)
        self.assertIn('<option value="hour" selected>',page)
        for private in (terms["organizer_deliverable"],terms["location"],terms["date"],terms["amount"],terms["recipient_deliverable"]):
            self.assertNotIn(private,page)
        self.assertEqual(self.b.request("/people/3/invite?copy=1")[0],404)
        self.assertEqual(self.b.request("/shoots/1/transition",{"revision":"1","action":"accept"})[0],200)
        self.assertEqual(self.a.request("/shoots/1/edit",dict(terms,revision="2",usage="New conditions"))[0],200)
        page=self.b.request("/shoots/1")[1]
        self.assertIn("Нужно повторное согласование",page)
        self.assertIn("New conditions",page)
        self.assertIn("&lt;Private usage&gt;",page)
        self.assertEqual(self.b.request("/shoots/1/transition",{"revision":"2","action":"accept"})[0],409)
        # Simulate JSON from a pre-brief server; saving unchanged legacy values must not reapprove.
        self.assertEqual(self.a.request("/people/3/invite",self.terms)[0],200)
        self.assertEqual(self.c.request("/shoots/2/transition",{"revision":"1","action":"accept"})[0],200)
        with connect(self.db) as db:
            db.execute("UPDATE shoots SET terms=? WHERE id=2",(json.dumps(self.terms),))
        self.assertEqual(self.a.request("/shoots/2/edit",dict(self.terms,revision="2"))[0],200)
        with connect(self.db) as db:
            self.assertEqual(tuple(db.execute("SELECT status,revision FROM shoots WHERE id=2").fetchone()),("confirmed",2))
        self.assertEqual(self.a.request("/shoots/2/edit",dict(self.terms,revision="2",organizer_deliverable="New delivery"))[0],200)
        self.assertIn("На согласовании",self.c.request("/shoots/2")[1])

    def test_casting_brief_copies_to_invited_shoot_and_stays_independent(self):
        deadline=(pilot_today()+timedelta(days=10)).isoformat()
        terms=dict(self.terms,format="paid",amount="4000",price_unit="package",
                   organizer_deliverable="Four looks",recipient_deliverable="Product photos",usage="Catalog only",
                   delivery_date=(pilot_today()+timedelta(days=25)).isoformat(),
                   deadline=deadline,role_1="Модель",count_1="1")
        self.assertEqual(self.a.request("/castings/new",terms)[0],200)
        self.assertEqual(self.b.request("/castings/1/apply",{"role":"Модель","revision":"1"})[0],200)
        self.assertEqual(self.a.request("/castings/1/applications/1/invite",{"revision":"1","app_revision":"1"})[0],200)
        self.assertIn("За пакет",self.b.request("/shoots/1")[1])
        self.assertIn("Catalog only",self.b.request("/shoots/1")[1])
        self.assertEqual(self.a.request("/castings/1/edit",dict(terms,revision="1",usage="New public brief"))[0],200)
        self.assertNotIn("New public brief",self.b.request("/shoots/1")[1])
        self.assertIn("Catalog only",self.b.request("/shoots/1")[1])
        self.assertNotIn(terms["delivery_date"],self.a.request("/castings/1/copy")[1])
        from server.accounts import own_export
        with connect(self.db) as db:
            self.assertIn("Catalog only",own_export(db,1)["my_organized_shoots"][0]["terms"])
            self.assertEqual(own_export(db,3)["my_organized_shoots"],[])

    def test_recipient_can_withdraw_confirmed_shoot_even_after_block(self):
        day=(pilot_today()+timedelta(days=10)).isoformat()
        terms=dict(self.terms,date=day,time="10:00",duration="60")
        self.assertEqual(self.b.request("/availability",{"day":day,"clock":"10:00","duration":"90","kind":"free"})[0],200)
        self.assertEqual(self.a.request("/people/2/invite",terms)[0],200)
        self.assertEqual(self.b.request("/shoots/1/transition",{"revision":"1","action":"accept"})[0],200)
        self.assertIn("Отменить мое участие",self.b.request("/shoots/1")[1])
        self.assertNotIn("Отменить мое участие",self.a.request("/shoots/1")[1])
        search="/catalog?"+urllib.parse.urlencode({"available_date":day,"available_time":"10:00","available_duration":"60"})
        self.assertNotIn("Bob test",self.c.request(search)[1])
        form={"revision":"2","action":"withdraw","confirm_withdraw":"1"}
        self.assertEqual(self.c.request("/shoots/1/transition",form)[0],404)
        self.assertEqual(self.a.request("/shoots/1/transition",form)[0],403)
        self.assertEqual(self.b.request("/shoots/1/transition",dict(form,revision="1"))[0],409)
        self.assertEqual(self.b.request("/shoots/1/transition",dict(form,confirm_withdraw=""))[0],400)
        self.assertEqual(self.b.request("/shoots/1/transition",form,csrf=False)[0],403)
        self.assertEqual(self.b.request("/people/1/block",{"confirm":"1"})[0],200)
        self.assertEqual(self.b.request("/shoots/1/transition",form)[0],200)
        page=self.a.request("/shoots/1")[1]
        self.assertIn("Участие отменено получателем",page)
        self.assertIn("Не могу участвовать.",page)
        self.assertIn("Отменена",page)
        self.assertIn("Участник отменил участие",self.a.request("/notifications")[1])
        self.assertNotIn("Test shoot",self.b.request("/calendar")[1])
        self.assertIn("Bob test",self.c.request(search)[1])
        self.assertEqual(self.a.request("/shoots/1/review",{"rating":"5","body":"Test","publish":"1"})[0],403)

    def test_role_dashboard_is_personal_and_actionable(self):
        day=(pilot_today()+timedelta(days=10)).isoformat()
        deadline=(pilot_today()+timedelta(days=5)).isoformat()
        brand=Client(self.base)
        self.assertEqual(brand.register("brand","Brand test","Бренд")[0],200)
        for client,role,name,city in [
            (self.a,"Фотограф","Alice test","Test City"),
            (self.b,"Модель","Bob test","Test City"),
            (self.c,"Визажист","Eve test","Test City"),
            (brand,"Бренд","Brand test","Test City")]:
            self.assertEqual(client.request("/profile",dict(name=name,role=role,city=city,specialties="Fashion",bio="",rate="",tfp=""))[0],200)
        casting=dict(self.terms,title="Model opportunity",city="Test City",date=day,deadline=deadline,role_1="Модель",count_1="1")
        self.assertEqual(brand.request("/castings/new",casting)[0],200)
        self.assertEqual(brand.request("/castings/new",dict(casting,title="Makeup opportunity",role_1="Визажист"))[0],200)
        self.assertEqual(brand.request("/castings/new",dict(casting,title="Distant model opportunity",city="Other City"))[0],200)
        apage=self.a.request("/")[1]
        self.assertIn("Собрать команду",apage)
        self.assertNotIn("Model opportunity",apage)
        bpage=self.b.request("/")[1]
        self.assertIn("Найти съемку",bpage)
        self.assertIn("Model opportunity",bpage)
        self.assertNotIn("Makeup opportunity",bpage)
        self.assertNotIn("Distant model opportunity",bpage)
        cpage=self.c.request("/")[1]
        self.assertIn("Подходящие съемки",cpage)
        self.assertIn("Makeup opportunity",cpage)
        self.assertNotIn("Model opportunity",cpage)
        dpage=brand.request("/")[1]
        self.assertIn("Разместить кастинг",dpage)
        self.assertIn("Мои кастинги",dpage)
        self.assertIn("Model opportunity",dpage)
        self.assertNotIn("Подготовь профиль",bpage)
        self.assertIn("Город и специализация",self.b.request("/profile")[1])
        self.assertNotIn("Подготовь профиль",self.a.request("/people/2")[1])
        self.invite()
        self.assertIn("Входящее предложение",self.b.request("/communication/inbox-panel")[1])
        self.assertNotIn("Входящее предложение",self.c.request("/communication/inbox-panel")[1])
        self.assertEqual(self.b.request("/castings/1/apply",{"role":"Модель","revision":"1","note":"Private applicant note"})[0],200)
        dpage=brand.request("/")[1]
        self.assertIn("Отклики на рассмотрении: 1",brand.request("/communication/inbox-panel")[1])
        self.assertNotIn("Private applicant note",dpage)
        self.assertNotIn("Отклики на рассмотрении: 1",self.c.request("/communication/inbox-panel")[1])
        self.assertNotIn("Model opportunity",self.b.request("/")[1])
        self.assertEqual(self.c.request("/people/4/block",{"confirm":"1"})[0],200)
        self.assertNotIn("Makeup opportunity",self.c.request("/")[1])

    def test_inspiration_requires_explicit_current_consent(self):
        import io
        from PIL import Image
        from server.profiles import normalize_image
        self.assertEqual(self.a.request("/portfolio",{"title":"Opt-in editorial","kind":"editorial","description":"Synthetic only","credits":"Test"})[0],200)
        self.assertNotIn("Opt-in editorial",self.b.request("/inspiration")[1])
        stream=io.BytesIO()
        Image.new("RGB",(32,32),"green").save(stream,"PNG")
        raw,w,h=normalize_image(stream.getvalue())
        with connect(self.db) as db:
            db.execute("INSERT INTO portfolio_images(project_id,image,width,height,caption,created_at) VALUES(?,?,?,?,?,?)",(1,raw,w,h,"Synthetic",0))
        def generation():
            return re.search(r'name="generation" value="([^"]+)"',self.a.request("/portfolio/1")[1])[1]
        form={"action":"publish","confirm":"1","generation":generation()}
        self.assertEqual(self.b.request("/portfolio/1/inspiration",form)[0],404)
        self.assertEqual(self.a.request("/portfolio/1/inspiration",dict(form,confirm=""))[0],400)
        self.assertEqual(self.a.request("/portfolio/1/inspiration",dict(form,generation="old"))[0],409)
        self.assertEqual(self.a.request("/portfolio/1/inspiration",form)[0],200)
        self.assertIn("Opt-in editorial",self.b.request("/inspiration?kind=editorial")[1])
        self.assertNotIn("Opt-in editorial",self.b.request("/inspiration?kind=portfolio")[1])
        self.assertEqual(self.b.request("/people/1/block",{"confirm":"1"})[0],200)
        self.assertNotIn("Opt-in editorial",self.b.request("/inspiration")[1])
        self.assertEqual(self.b.request("/people/1/unblock",{})[0],200)
        self.assertIn("Opt-in editorial",self.b.request("/inspiration")[1])
        self.assertEqual(self.a.request("/portfolio/1/edit",{"title":"Changed editorial","kind":"editorial","description":"","credits":""})[0],200)
        self.assertNotIn("Changed editorial",self.b.request("/inspiration")[1])
        self.assertEqual(self.a.request("/portfolio/1/inspiration",form)[0],409)
        form["generation"]=generation()
        self.assertEqual(self.a.request("/portfolio/1/inspiration",form)[0],200)
        self.assertIn("Changed editorial",self.b.request("/inspiration")[1])
        self.assertEqual(self.a.request("/portfolio/1/inspiration",{"action":"withdraw"})[0],200)
        self.assertNotIn("Changed editorial",self.b.request("/inspiration")[1])
        self.assertEqual(self.a.request("/portfolio/1/edit",{"title":"Private snaps","kind":"snaps","description":"","credits":""})[0],200)
        self.assertEqual(self.a.request("/portfolio/1/inspiration",form)[0],400)
        self.assertNotIn("Private snaps",self.b.request("/inspiration")[1])

    def test_demo_seed_is_separate_and_reproducible(self):
        from datetime import date
        from server.try_pilot import create_demo,DEMO_USERS
        from server.app import password_verify
        demo_path=self.db.parent/"demo.sqlite3"
        pw=create_demo(demo_path)
        with connect(demo_path) as db:
            users=db.execute("SELECT username,password FROM users").fetchall()
            self.assertEqual(len(users),len(DEMO_USERS))
            self.assertTrue(all(password_verify(pw,u["password"]) for u in users))
            self.assertTrue(all(u["username"].startswith("demo_") for u in users))
            self.assertEqual(db.execute("SELECT COUNT(*) FROM shoot_reviews").fetchone()[0],0)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM castings WHERE deadline>?",(pilot_today().isoformat(),)).fetchone()[0],2)
            self.assertFalse(db.execute("PRAGMA foreign_key_check").fetchall())
        with self.assertRaises(FileExistsError):
            create_demo(demo_path)
        with self.assertRaises(FileExistsError):
            create_demo(self.db)
        with connect(self.db) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM users").fetchone()[0],3)
        server=make_server(port=0,db_path=demo_path,closed_registration=True)
        thread=threading.Thread(target=server.serve_forever,daemon=True)
        thread.start()
        try:
            client=Client(f"http://127.0.0.1:{server.server_port}")
            client.request("/")
            self.assertEqual(client.request("/login",{"username":"demo_photo","password":pw})[0],200)
            self.assertIn("Демо · Модель",client.request("/catalog")[1])
            self.assertIn("Демо · Студия",client.request("/locations")[1])
            self.assertIn("Демо · Кастинг",client.request("/castings")[1])
        finally:
            server.shutdown();server.server_close();thread.join()

    def test_locations_private_shortlist_and_reapproval(self):
        place={"title":"Synthetic cyclorama","kind":"studio","city":"Test only","area":"Fictional district","light":"flash","equipment":"Softbox <script>test</script>","description":"Synthetic only","hourly_rate":"3500","min_minutes":"60","publish":"1"}
        self.assertEqual(self.c.request("/locations/new",dict(place,publish=""))[0],400)
        self.assertEqual(self.c.request("/locations/new",dict(place,hourly_rate="-1"))[0],400)
        self.assertEqual(self.c.request("/locations/new",place)[0],200)
        page=self.a.request("/locations?kind=studio&light=flash&max_rate=3500")[1]
        self.assertIn("Synthetic cyclorama",page)
        self.assertIn("3500 ₽/час",page)
        self.assertNotIn("Synthetic cyclorama",self.a.request("/locations?max_rate=3499")[1])
        self.assertNotIn("Synthetic cyclorama",self.a.request("/locations?kind=parking")[1])
        self.assertNotIn("Synthetic cyclorama",self.a.request("/locations?light=daylight")[1])
        self.assertIn("Softbox &lt;script&gt;test&lt;/script&gt;",self.a.request("/locations/1")[1])
        self.assertEqual(self.a.request("/locations/1/edit",dict(place,revision="1"))[0],404)
        self.assertEqual(self.a.request("/locations/1/status",{"status":"archived","revision":"1","confirm":"1"})[0],404)
        self.assertEqual(self.a.request("/locations/1/favorite",{"csrf":"invalid"},csrf=False)[0],403)
        self.assertEqual(self.a.request("/locations/1/favorite",{})[0],200)
        self.assertIn("Synthetic cyclorama",self.a.request("/locations/favorites")[1])
        self.assertNotIn("Synthetic cyclorama",self.b.request("/locations/favorites")[1])
        self.invite()
        self.assertEqual(self.b.request("/shoots/1/transition",{"revision":"1","action":"accept"})[0],200)
        self.assertEqual(self.c.request("/locations/1/shortlist",{"shoot":"1"})[0],404)
        self.assertEqual(self.a.request("/locations/1/shortlist",{"shoot":"1"})[0],200)
        self.assertIn("Synthetic cyclorama",self.a.request("/shoots/1")[1])
        self.assertNotIn("Synthetic cyclorama",self.b.request("/shoots/1")[1])
        self.assertNotIn("Test shoot",self.c.request("/locations/1")[1])
        self.assertEqual(self.b.request("/shoots/1/locations/1/remove",{"confirm":"1"})[0],404)
        self.assertEqual(self.c.request("/shoots/1/edit?location=1")[0],404)
        edit=self.a.request("/shoots/1/edit?location=1")[1]
        self.assertIn("Synthetic cyclorama · Fictional district",edit)
        self.assertIn("Подтверждена",self.b.request("/shoots/1")[1])
        self.assertNotIn("Synthetic cyclorama",self.b.request("/shoots/1")[1])
        self.assertEqual(self.a.request("/shoots/1/edit",dict(self.terms,revision="2",location="Synthetic cyclorama · Fictional district"))[0],200)
        self.assertIn("На согласовании",self.b.request("/shoots/1")[1])
        self.assertIn("Synthetic cyclorama",self.b.request("/shoots/1")[1])
        self.assertEqual(self.b.request("/shoots/1/transition",{"revision":"3","action":"accept"})[0],200)
        self.assertEqual(self.c.request("/locations/1/edit",dict(place,revision="1",title="Renamed synthetic location"))[0],200)
        self.assertEqual(self.c.request("/locations/1/edit",dict(place,revision="1"))[0],409)
        self.assertNotIn("Renamed synthetic location",self.b.request("/shoots/1")[1])
        self.assertEqual(self.c.request("/locations/1/status",{"status":"archived","revision":"2","confirm":"1"})[0],200)
        self.assertEqual(self.a.request("/locations/1")[0],404)
        self.assertNotIn("Renamed synthetic location",self.a.request("/locations/favorites")[1])
        self.assertIn("Сохраненный вариант сейчас недоступен",self.a.request("/shoots/1")[1])
        self.assertEqual(self.a.request("/shoots/1/edit?location=1")[0],404)
        self.assertEqual(self.a.request("/locations/1/favorite",{"remove":"1"})[0],200)
        self.assertEqual(self.a.request("/shoots/1/locations/1/remove",{"confirm":"1"})[0],200)
        self.assertEqual(self.c.request("/locations/1/status",{"status":"active","revision":"3","confirm":"1"})[0],200)
        self.assertEqual(self.a.request("/locations/1")[0],200)
        self.assertEqual(self.a.request("/people/3/block",{"confirm":"1"})[0],200)
        self.assertEqual(self.a.request("/locations/1")[0],404)
        self.assertEqual(self.a.request("/locations/1/shortlist",{"shoot":"1"})[0],404)
        self.assertIn("Renamed synthetic location",self.b.request("/locations")[1])

    def test_mutual_completion_reviews_and_moderation(self):
        from datetime import date,timedelta
        import subprocess,sys,json
        past=(pilot_today()-timedelta(days=2)).isoformat()
        terms=dict(self.terms,date=past,title="Private shoot title",location="PRIVATE STUDIO")
        self.assertEqual(self.a.request("/people/2/invite",terms)[0],200)
        review={"rating":"4","body":"Good collaboration <script>alert(1)</script>","publish":"1"}
        self.assertEqual(self.c.request("/shoots/1/review",review)[0],404)
        self.assertEqual(self.a.request("/shoots/1/review",review)[0],403)
        self.assertEqual(self.b.request("/shoots/1/transition",{"revision":"1","action":"accept"})[0],200)
        self.assertEqual(self.a.request("/shoots/1/transition",{"revision":"2","action":"complete"})[0],200)
        self.assertEqual(self.a.request("/shoots/1/attest",{"decision":"confirmed","confirm":"1"})[0],403)
        self.assertEqual(self.c.request("/shoots/1/attest",{"decision":"confirmed","confirm":"1"})[0],404)
        self.assertEqual(self.b.request("/shoots/1/attest",{"decision":"disputed","confirm":"1"})[0],200)
        self.assertIn("не подтвердил завершение",self.a.request("/shoots/1")[1])
        self.assertEqual(self.a.request("/shoots/1/review",review)[0],403)
        self.assertEqual(self.b.request("/shoots/1/attest",{"decision":"confirmed","confirm":"1"},csrf=False)[0],403)
        self.assertEqual(self.b.request("/shoots/1/attest",{"decision":"confirmed","confirm":"1"})[0],200)
        self.assertEqual(self.b.request("/shoots/1/attest",{"decision":"disputed","confirm":"1"})[0],409)
        self.assertEqual(self.a.request("/shoots/1/review",dict(review,publish=""))[0],400)
        self.assertEqual(self.a.request("/shoots/1/review",dict(review,rating="6"))[0],400)
        self.assertEqual(self.a.request("/shoots/1/review",review)[0],200)
        self.assertEqual(self.a.request("/shoots/1/review",review)[0],409)
        self.assertEqual(self.b.request("/shoots/1/review",{"rating":"5","body":"Reliable team","publish":"1"})[0],200)
        page=self.c.request("/people/2")[1]
        self.assertIn("4.0 / 5",page)
        self.assertIn("Good collaboration &lt;script&gt;alert(1)&lt;/script&gt;",page)
        self.assertNotIn("Private shoot title",page)
        self.assertNotIn("PRIVATE STUDIO",page)
        self.assertNotIn("/shoots/1",page)
        self.assertIn("5.0 / 5",self.c.request("/people/1")[1])
        self.assertEqual(self.c.request("/people/1/block",{"confirm":"1"})[0],200)
        self.assertNotIn("Good collaboration",self.c.request("/people/2")[1])
        self.assertIn("Пока нет подтвержденных отзывов",self.c.request("/people/2")[1])
        self.assertEqual(self.c.request("/reviews/1/report",{"reason":"Спам"})[0],404)
        self.assertEqual(self.c.request("/people/1/unblock",{})[0],200)
        self.assertIn("Good collaboration",self.c.request("/people/2")[1])
        self.assertEqual(self.c.request("/reviews/1/withdraw",{"confirm":"1"})[0],404)
        self.assertEqual(self.a.request("/reviews/1/report",{"reason":"Спам"})[0],404)
        self.assertEqual(self.b.request("/reviews/1/report",{"reason":"Личные данные","detail":"Private report note"})[0],200)
        self.assertEqual(self.b.request("/reviews/1/report",{"reason":"Спам"})[0],409)
        self.assertNotIn("Private report note",self.a.request("/shoots/1")[1])
        self.assertIn("Good collaboration",self.c.request("/people/2")[1])
        command=[sys.executable,"-m","server.moderate","--db",str(self.db)]
        data=json.loads(subprocess.check_output(command+["review-list"],text=True))
        self.assertEqual(data[0]["detail"],"Private report note")
        subprocess.check_call(command+["review-resolve",str(data[0]["id"]),"hide","--reason","Synthetic moderation test"])
        self.assertNotIn("Good collaboration",self.c.request("/people/2")[1])
        self.assertIn("Пока нет подтвержденных отзывов",self.c.request("/people/2")[1])
        self.assertEqual(self.b.request("/reviews/2/withdraw",{"confirm":"1"})[0],200)
        self.assertNotIn("Reliable team",self.c.request("/people/1")[1])
        self.assertEqual(self.b.request("/shoots/1/review",{"rating":"4","body":"Again","publish":"1"})[0],409)

    def test_review_requires_actual_end_and_respects_block(self):
        from datetime import date,timedelta
        future=(pilot_today()+timedelta(days=4)).isoformat()
        self.assertEqual(self.a.request("/people/2/invite",dict(self.terms,date=future))[0],200)
        self.assertEqual(self.b.request("/shoots/1/transition",{"revision":"1","action":"accept"})[0],200)
        self.assertEqual(self.a.request("/shoots/1/transition",{"revision":"2","action":"complete"})[0],200)
        self.assertEqual(self.b.request("/shoots/1/attest",{"decision":"confirmed","confirm":"1"})[0],403)
        past=(pilot_today()-timedelta(days=2)).isoformat()
        self.assertEqual(self.a.request("/people/2/invite",dict(self.terms,date=past))[0],200)
        self.assertEqual(self.b.request("/shoots/2/transition",{"revision":"1","action":"accept"})[0],200)
        self.assertEqual(self.a.request("/shoots/2/transition",{"revision":"2","action":"complete"})[0],200)
        self.assertEqual(self.b.request("/shoots/2/attest",{"decision":"confirmed","confirm":"1"})[0],200)
        self.assertEqual(self.b.request("/people/1/block",{"confirm":"1"})[0],200)
        self.assertEqual(self.a.request("/shoots/2/review",{"rating":"4","body":"Review","publish":"1"})[0],403)
        self.assertEqual(self.b.request("/shoots/2/review",{"rating":"4","body":"Review","publish":"1"})[0],403)

    def test_availability_private_match_and_conflict(self):
        from datetime import date,timedelta
        day=(pilot_today()+timedelta(days=10)).isoformat()
        def search(clock="",duration="60",**kwargs):
            return "/catalog?"+urllib.parse.urlencode(dict(available_date=day,available_time=clock,available_duration=duration,**kwargs))
        self.assertNotIn("Bob test",self.a.request(search())[1])
        self.assertEqual(self.b.request("/availability",{"day":day,"clock":"10:00","duration":"240","kind":"free"})[0],200)
        self.assertEqual(self.b.request("/availability",{"day":day,"clock":"11:00","duration":"60","kind":"busy"})[0],200)
        self.assertEqual(self.b.request("/availability",{"day":day,"clock":"10:00","duration":"240","kind":"free"})[0],409)
        self.assertIn("Bob test",self.a.request(search("10:00"))[1])
        self.assertNotIn("Bob test",self.a.request(search("10:30"))[1])
        self.assertIn("Bob test",self.a.request(search("12:00","120"))[1])
        self.assertIn("Bob test",self.a.request(search(duration="120"))[1])
        self.assertNotIn("Bob test",self.a.request(search(duration="121"))[1])
        self.assertNotIn("Личное занятое время",self.a.request("/people/2")[1])
        self.assertNotIn("10:00",self.c.request("/calendar")[1])
        self.assertEqual(self.c.request("/availability/1/remove",{"confirm":"1"})[0],404)
        self.assertEqual(self.c.request("/availability/1/remove",{"confirm":"1"},csrf=False)[0],403)
        self.assertEqual(self.b.request("/availability/2/remove",{"confirm":"0"})[0],400)
        self.assertEqual(self.a.request("/people/2/invite",dict(self.terms,date=day,time="11:00",duration="30",title="Private event"))[0],200)
        self.assertNotIn("В твоем календаре есть пересечение",self.a.request("/shoots/1")[1])
        self.assertIn("В твоем календаре есть пересечение",self.b.request("/shoots/1")[1])
        self.assertEqual(self.b.request("/shoots/1/transition",{"revision":"1","action":"accept"})[0],409)
        self.assertEqual(self.b.request("/shoots/1/transition",{"revision":"1","action":"accept","conflict_confirm":"1"})[0],200)
        self.assertEqual(self.b.request("/availability/2/remove",{"confirm":"1"})[0],200)
        peer_results=self.c.request(search("11:00","30"))[1]
        self.assertNotIn("Private event",peer_results)
        self.assertNotIn("Bob test",peer_results)
        self.assertIn("Bob test",self.c.request(search("11:30","30"))[1])
        self.assertEqual(self.a.request("/shoots/1/transition",{"revision":"2","action":"cancel","note":"cancelled"})[0],200)
        self.assertIn("Bob test",self.c.request(search("11:00","30"))[1])
        self.assertEqual(self.b.request("/availability/1/remove",{"confirm":"1"})[0],200)
        self.assertNotIn("Bob test",self.a.request(search())[1])
        self.assertEqual(self.a.request("/catalog?available_date=2027-02-31")[0],400)
        self.assertEqual(self.a.request("/catalog?available_time=10%3A30")[0],400)

    def test_availability_merges_windows_across_midnight(self):
        from datetime import date,timedelta
        day=(pilot_today()+timedelta(days=12)).isoformat()
        next_day=(pilot_today()+timedelta(days=13)).isoformat()
        for d,t,length in [(day,"23:00","60"),(next_day,"00:00","120")]:
            self.assertEqual(self.b.request("/availability",{"day":d,"clock":t,"duration":length,"kind":"free"})[0],200)
        query="/catalog?"+urllib.parse.urlencode({"available_date":day,"available_time":"23:30","available_duration":"120"})
        self.assertIn("Bob test",self.a.request(query)[1])
        self.assertEqual(self.b.request("/availability",{"day":next_day,"clock":"00:30","duration":"15","kind":"busy"})[0],200)
        self.assertNotIn("Bob test",self.a.request(query)[1])
        # Exact boundary at the end of a busy interval is free.
        boundary="/catalog?"+urllib.parse.urlencode({"available_date":next_day,"available_time":"00:45","available_duration":"75"})
        self.assertIn("Bob test",self.a.request(boundary)[1])

    def test_explainable_recommendations(self):
        for client,role,name,city,genre,tfp in [
            (self.a,"Фотограф","Alice test","Test City","Fashion studio","1"),
            (self.b,"Модель","Bob test","test city","Fashion portrait","1"),
            (self.c,"Стилист","Eve test","Other city","Runway","")]:
            self.assertEqual(client.request("/profile",dict(name=name,role=role,city=city,specialties=genre,bio="",rate="",tfp=tfp))[0],200)
        response=self.a.request("/catalog?sort=recommended")[1]
        self.assertLess(response.index("Bob test"),response.index("Eve test"))
        for reason in ("Один город","Дополняющая профессия","Оба готовы к TFP","Общие жанры"):
            self.assertIn(reason,response)
        self.assertEqual(self.a.request("/people/2/block",{"confirm":"1"})[0],200)
        self.assertNotIn("Bob test",self.a.request("/catalog?sort=recommended")[1])

    def test_account_recovery_password_and_sessions(self):
        second=Client(self.base)
        second.request("/")
        self.assertEqual(second.request("/login",{"username":"alice","password":"test-password-123"})[0],200)
        self.assertIn("Активные сеансы: 2",self.a.request("/settings/security")[1])
        self.assertEqual(self.a.request("/settings/recovery",{"current_password":"wrong"})[0],401)
        self.assertEqual(self.a.request("/settings/recovery",{"current_password":"test-password-123"},csrf=False)[0],403)
        status,page=self.a.request("/settings/recovery",{"current_password":"test-password-123"})
        self.assertEqual(status,200)
        code=re.search(r'class="recovery-code">([^<]+)',page)[1]
        with connect(self.db) as db:
            self.assertNotIn(code,db.execute("SELECT secret_hash FROM recovery_codes").fetchone()[0])
        self.assertNotIn(code,self.a.request("/settings/security")[1])
        self.assertEqual(self.a.request("/settings/sessions",{"current_password":"test-password-123"})[0],200)
        self.assertEqual(second.request("/profile")[0],401)
        self.assertEqual(self.b.request("/profile")[0],200)
        recovery=Client(self.base)
        recovery.request("/recover")
        form={"username":"alice","code":code,"new_password":"recovered-password-123","repeat_password":"recovered-password-123"}
        self.assertEqual(recovery.request("/recover",dict(form,username="bob"))[0],401)
        self.assertEqual(recovery.request("/recover",form)[0],200)
        self.assertEqual(self.a.request("/profile")[0],401)
        recovery.request("/recover")
        self.assertEqual(recovery.request("/recover",form)[0],401)
        self.assertEqual(recovery.request("/login",{"username":"alice","password":"test-password-123"})[0],401)
        self.assertEqual(recovery.request("/login",{"username":"alice","password":form["new_password"]})[0],200)
        self.assertEqual(recovery.request("/settings/password",{"current_password":form["new_password"],"new_password":"another-password-123","repeat_password":"wrong"})[0],400)
        self.assertEqual(recovery.request("/settings/password",{"current_password":form["new_password"],"new_password":"another-password-123","repeat_password":"another-password-123"})[0],200)
        self.assertEqual(recovery.request("/profile")[0],200)
        self.assertEqual(self.b.request("/profile")[0],200)

    def test_export_and_registration_gate(self):
        import json
        self.invite()
        self.a.request("/shoots/1/message",{"body":"my message"})
        self.b.request("/shoots/1/message",{"body":"other participant private message"})
        self.assertEqual(self.a.request("/settings/export",{"current_password":"invalid"})[0],401)
        status,body=self.a.request("/settings/export",{"current_password":"test-password-123"})
        self.assertEqual(status,200)
        data=json.loads(body)
        self.assertEqual(data["profile"]["username"],"alice")
        self.assertEqual(data["my_shoot_messages"][0]["body"],"my message")
        self.assertNotIn("other participant private message",body)
        self.assertNotIn("Bob test",body)
        self.assertNotIn('"password"',body)
        self.server.registration_open=False
        anonymous=Client(self.base)
        self.assertIn("Регистрация закрыта",anonymous.request("/")[1])
        self.assertEqual(anonymous.register("new","New test","Модель")[0],403)
        self.assertEqual(anonymous.request("/login",{"username":"alice","password":"test-password-123"})[0],200)
        with self.assertRaises(ValueError):
            make_server(bind="0.0.0.0",port=0,db_path=self.db)
        req=urllib.request.Request(self.base+"/",headers={"Host":"example.invalid"})
        with self.assertRaises(urllib.error.HTTPError) as err:
            urllib.request.urlopen(req,timeout=5)
        self.assertEqual(err.exception.code,403)
        err.exception.close()

    def test_backup_restore_no_overwrite(self):
        import sqlite3
        from server.backup import copy_database
        self.invite()
        self.a.request("/settings/recovery",{"current_password":"test-password-123"})
        backup=self.db.parent/"backup.sqlite3"
        restored=self.db.parent/"restored.sqlite3"
        # Keep a WAL writer open: online snapshot must include committed data.
        with connect(self.db) as writer:
            writer.execute("UPDATE users SET city='committed snapshot' WHERE id=1")
            writer.commit()
            writer.execute("UPDATE users SET city='uncommitted value' WHERE id=1")
            copy_database(self.db,backup)
            writer.rollback()
        with connect(backup) as db:
            self.assertEqual(db.execute("SELECT city FROM users WHERE id=1").fetchone()[0],"committed snapshot")
            self.assertEqual(db.execute("SELECT COUNT(*) FROM shoots").fetchone()[0],1)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM sessions").fetchone()[0],0)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM recovery_codes").fetchone()[0],0)
        with connect(self.db) as db:
            self.assertGreater(db.execute("SELECT COUNT(*) FROM sessions").fetchone()[0],0)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM recovery_codes").fetchone()[0],1)
        original=backup.read_bytes()
        with self.assertRaises(FileExistsError):
            copy_database(self.db,backup)
        self.assertEqual(backup.read_bytes(),original)
        copy_database(backup,restored)
        self.assertEqual(restored.stat().st_mode & 0o777,0o600)
        bogus=self.db.parent/"bogus.sqlite3"
        with sqlite3.connect(bogus) as db:
            db.execute("CREATE TABLE unrelated(a)")
        rejected=self.db.parent/"rejected.sqlite3"
        with self.assertRaises(ValueError):
            copy_database(bogus,rejected)
        self.assertFalse(rejected.exists())

    def test_shared_flow(self):
        self.assertEqual(self.b.request("/profile",{"name":"Bob test","role":"Модель","city":"Test only","specialties":"Fashion","bio":"Synthetic","rate":"3000","tfp":"1"})[0],200)
        status, page=self.a.request("/?role="+urllib.parse.quote("Модель")+"&city=Test&tfp=1")
        self.assertEqual(status,200)
        self.assertIn("Bob test",page)
        self.assertNotIn("Eve test",page)
        self.assertEqual(self.a.request("/people/2/favorite",{})[0],200)
        self.assertIn("Bob test",self.a.request("/favorites")[1])
        self.invite()
        self.assertIn("Test shoot",self.b.request("/shoots")[1])
        self.assertNotIn("Test shoot",self.c.request("/shoots")[1])
        self.assertEqual(self.c.request("/shoots/1")[0],404)
        self.assertEqual(self.c.request("/shoots/1/message",{"body":"forged"})[0],404)
        self.assertEqual(self.a.request("/shoots/1/transition",{"revision":"1","action":"accept"})[0],403)
        self.assertEqual(self.a.request("/shoots/1/message",{"body":"forged","csrf":"bad"},csrf=False)[0],403)
        self.assertEqual(self.b.request("/shoots/1/transition",{"revision":"1","action":"accept"})[0],200)
        self.assertIn("Подтверждена",self.a.request("/shoots/1")[1])
        self.assertIn("Test shoot",self.a.request("/calendar")[1])
        self.assertIn("Test shoot",self.b.request("/calendar")[1])
        self.assertEqual(self.b.request("/shoots/1/edit",dict(self.terms,revision="2",time="13:00"))[0],403)
        self.assertEqual(self.a.request("/shoots/1/edit",dict(self.terms,revision="2",time="13:00"))[0],200)
        self.assertNotIn("Test shoot",self.b.request("/calendar")[1])
        self.assertIn("повторное согласование",self.a.request("/shoots/1")[1])
        self.assertEqual(self.b.request("/shoots/1/transition",{"revision":"2","action":"accept"})[0],409)
        self.assertEqual(self.b.request("/shoots/1/transition",{"revision":"3","action":"accept"})[0],200)
        self.assertIn("13:00",self.a.request("/calendar")[1])
        self.assertEqual(self.b.request("/shoots/1/message",{"body":"5 images in 7 days"})[0],200)
        self.assertIn("5 images in 7 days",self.a.request("/shoots/1")[1])
        self.assertEqual(self.a.request("/shoots/1/transition",{"revision":"4","action":"complete"})[0],200)
        self.assertIn("Завершена",self.b.request("/shoots/1")[1])
        old_cookie=next(iter(self.b.jar)).value
        self.b.request("/logout",{})
        self.assertNotEqual(next(iter(self.b.jar)).value,old_cookie)
        self.assertEqual(self.b.request("/shoots/1")[0],401)
        self.assertEqual(self.b.request("/login",{"username":"bob","password":"test-password-123"})[0],200)
        self.assertIn("Завершена",self.b.request("/shoots/1")[1])
        with connect(self.db) as db:
            row=db.execute("SELECT status,revision FROM shoots").fetchone()
            self.assertEqual(tuple(row),("completed",5))
            self.assertNotEqual(db.execute("SELECT password FROM users WHERE username='bob'").fetchone()[0],"test-password-123")

    def test_decline_and_validation(self):
        self.assertEqual(self.a.request("/people/2/invite",dict(self.terms,date="2027-02-31"))[0],400)
        self.assertEqual(self.a.request("/people/2/invite",dict(self.terms,format="paid",amount="0"))[0],400)
        self.assertEqual(self.a.request("/people/2/invite",dict(self.terms,duration="٩٠"))[0],400)
        self.invite()
        self.assertEqual(self.b.request("/shoots/1/transition",{"revision":"1","action":"decline","note":""})[0],400)
        self.assertEqual(self.b.request("/shoots/1/transition",{"revision":"1","action":"decline","note":"Unavailable"})[0],200)
        self.assertIn("Отменена",self.a.request("/shoots/1")[1])
        self.assertNotIn("Test shoot",self.a.request("/calendar")[1])

    def test_owner_profile_view_and_edit_are_separate(self):
        status, page=self.a.request("/profile")
        self.assertEqual(status,200)
        self.assertIn("Alice test",page)
        self.assertIn('href="/profile/edit"',page)
        self.assertIn("Портфолио и снепы",page)
        self.assertNotIn('form class="pilot-form" action="/profile"',page)
        self.assertNotIn("Bob test",page)
        self.assertEqual(Client(self.base).request("/profile/edit")[0],401)
        status, editor=self.a.request("/profile/edit")
        self.assertEqual(status,200)
        self.assertIn('form class="pilot-form" action="/profile"',editor)
        self.assertIn('form class="pilot-form" action="/profile/details"',editor)
        data={"name":"Test <script>x</script>","role":"Фотограф","city":"Test only","specialties":"Editorial","bio":"Synthetic portfolio","rate":"3000","tfp":"1"}
        self.assertEqual(self.a.request("/profile",data,csrf=False)[0],403)
        status,page=self.a.request("/profile",data)
        self.assertEqual(status,200)
        self.assertIn("Test &lt;script&gt;x&lt;/script&gt;",page)
        self.assertNotIn("Test <script>x</script>",page)
        self.assertIn("Synthetic portfolio",page)
        self.assertNotIn("Synthetic portfolio",self.b.request("/profile")[1])
        self.assertNotIn('href="/profile/edit"',self.b.request("/people/1")[1])

    def test_professional_profile_services_and_portfolio(self):
        import io
        from PIL import Image
        status,_=self.b.request("/profile",{"name":"Bob test","role":"Модель","city":"Test only","specialties":"Fashion","bio":"Synthetic","rate":"3000","tfp":"1"})
        self.assertEqual(status,200)
        self.assertEqual(self.b.request("/profile/details",{"detail_height":"260"})[0],400)
        self.assertEqual(self.b.request("/profile/details",{"detail_height":"176","detail_experience":"3","detail_hair":"Black","detail_turnaround":"7"})[0],200)
        self.assertIn("176",self.a.request("/people/2")[1])
        self.assertNotIn("7 дней",self.a.request("/people/2")[1])
        role=urllib.parse.quote("Модель")
        self.assertIn("Bob test",self.a.request("/?role="+role+"&min_height=175&max_rate=3500")[1])
        self.assertNotIn("Bob test",self.a.request("/?role="+role+"&min_height=180")[1])
        self.assertNotIn("Bob test",self.a.request("/?role="+role+"&max_rate=2500")[1])
        self.assertEqual(self.b.request("/services",{"title":"Test shoot","description":"5 images","price":"3000","duration":"90"})[0],200)
        self.assertIn("Test shoot",self.a.request("/people/2")[1])
        self.assertEqual(self.a.request("/services/1/edit",{"title":"forged","description":"","price":"1","duration":"15"})[0],404)
        self.assertEqual(self.b.request("/services/1/edit",{"title":"Updated service","description":"6 images","price":"4000","duration":"90"})[0],200)
        self.assertIn("4000 ₽",self.a.request("/people/2")[1])
        self.assertEqual(self.b.request("/portfolio",{"title":"Synthetic snaps","kind":"snaps","description":"test only","credits":"Synthetic team"})[0],200)
        self.assertEqual(self.a.request("/portfolio/1/edit",{"title":"forged","kind":"portfolio","description":"","credits":""})[0],404)
        self.assertIn("Synthetic snaps",self.a.request("/people/2")[1])
        def upload(client,raw,name="test.png",caption="Synthetic photo",csrf=None):
            boundary="WkadreTestBoundary123"
            token=client.csrf if csrf is None else csrf
            data=(f"--{boundary}\r\nContent-Disposition: form-data; name=\"csrf\"\r\n\r\n{token}\r\n"
                  f"--{boundary}\r\nContent-Disposition: form-data; name=\"caption\"\r\n\r\n{caption}\r\n"
                  f"--{boundary}\r\nContent-Disposition: form-data; name=\"photo\"; filename=\"{name}\"\r\nContent-Type: image/png\r\n\r\n").encode()+raw+f"\r\n--{boundary}--\r\n".encode()
            req=urllib.request.Request(client.base+"/portfolio/1/upload",data,{"Content-Type":"multipart/form-data; boundary="+boundary})
            try:
                response=client.opener.open(req,timeout=5)
            except urllib.error.HTTPError as error:
                response=error
            with response:
                return response.status,response.read().decode()
        buf=io.BytesIO()
        Image.new("RGB",(2000,1100),"red").save(buf,"PNG")
        raw=buf.getvalue()
        self.assertEqual(upload(self.a,raw)[0],404)
        self.assertEqual(upload(self.b,raw,csrf="invalid")[0],403)
        self.assertEqual(upload(self.b,b"<svg onload='alert(1)'/>","malicious.png")[0],400)
        self.assertEqual(upload(self.b,raw,name="../../private.png",caption="<script>test</script>")[0],200)
        page=self.a.request("/portfolio/1")[1]
        self.assertIn("/portfolio/images/1",page)
        self.assertIn("&lt;script&gt;test&lt;/script&gt;",page)
        with self.a.opener.open(self.base+"/portfolio/images/1") as response:
            self.assertEqual(response.headers.get_content_type(),"image/jpeg")
            jpeg=Image.open(io.BytesIO(response.read()))
            self.assertEqual(jpeg.format,"JPEG")
            self.assertLessEqual(max(jpeg.size),1600)
        guest=Client(self.base)
        self.assertEqual(guest.request("/portfolio/images/1")[0],401)
        self.assertEqual(self.a.request("/portfolio/images/1/delete",{"confirm":"1"})[0],404)
        self.assertEqual(self.b.request("/portfolio/images/1/delete",{"confirm":"0"})[0],400)
        self.assertEqual(self.b.request("/portfolio/images/1/delete",{"confirm":"1"})[0],200)
        self.assertEqual(self.a.request("/portfolio/images/1")[0],404)
        self.assertEqual(self.b.request("/portfolio/1/delete",{"confirm":"1"})[0],200)
        self.assertEqual(self.a.request("/portfolio/1")[0],404)
        self.assertEqual(self.b.request("/services/1/delete",{"confirm":"1"})[0],200)
        self.assertNotIn("Updated service",self.a.request("/people/2")[1])

    def test_casting_revision_migrates_existing_application(self):
        import sqlite3
        from server import castings
        db=sqlite3.connect(":memory:")
        try:
            db.execute("CREATE TABLE casting_applications(id INTEGER PRIMARY KEY, note TEXT NOT NULL)")
            db.execute("INSERT INTO casting_applications VALUES(1,'Existing synthetic applicant')")
            castings.migrate(db)
            castings.migrate(db)
            self.assertEqual(db.execute("SELECT id,note,revision FROM casting_applications").fetchone(),(1,"Existing synthetic applicant",1))
        finally:
            db.close()

    def test_private_casting_pipeline_compare_copy_and_stale_review(self):
        day=(pilot_today()+timedelta(days=10)).isoformat()
        deadline=(pilot_today()+timedelta(days=5)).isoformat()
        casting=dict(self.terms,title="Brand campaign",date=day,deadline=deadline,role_1="Модель",count_1="2",role_2="Стилист",count_2="1")
        self.assertEqual(self.a.request("/castings/new",casting)[0],200)
        for client,role in ((self.b,"Модель"),(self.c,"Стилист")):
            self.assertEqual(client.request("/castings/1/apply",{"role":role,"revision":"1","note":"Applicant text"})[0],200)
        review={"revision":"1","app_revision":"1","stage":"shortlist","notes":"Private organizer note <script>test</script>"}
        self.assertEqual(self.b.request("/castings/1/applications/1/review",review)[0],404)
        self.assertEqual(self.a.request("/castings/1/applications/1/review",review,csrf=False)[0],403)
        self.assertEqual(self.a.request("/castings/1/applications/1/review",review)[0],200)
        self.assertEqual(self.a.request("/castings/1/applications/1/review",review)[0],409)
        page=self.a.request("/castings/1")[1]
        self.assertIn("Private organizer note &lt;script&gt;test&lt;/script&gt;",page)
        import json
        owner_export=json.loads(self.a.request("/settings/export",{"current_password":"test-password-123"})[1])
        candidate_export=json.loads(self.b.request("/settings/export",{"current_password":"test-password-123"})[1])
        self.assertEqual(owner_export["my_casting_assessments"][0]["stage"],"shortlist")
        self.assertEqual(candidate_export["my_casting_assessments"],[])
        self.assertNotIn("Private organizer note",json.dumps(candidate_export))
        self.assertIn("Шорт-лист",page)
        self.assertIn("Мест: 2 · Зарезервировано: 0 · Свободно: 2",page)
        self.assertNotIn("Private organizer note",self.b.request("/castings/1")[1])
        self.assertNotIn("Private organizer note",self.c.request("/castings/1")[1])
        self.assertIn("Bob test",self.a.request("/castings/1?candidate_stage=shortlist")[1])
        self.assertNotIn("Eve test",self.a.request("/castings/1?candidate_stage=shortlist")[1])
        self.assertNotIn("Bob test",self.a.request("/castings/1?candidate_role="+urllib.parse.quote("Стилист"))[1])
        comparison="/castings/1/compare?candidate_1=1&candidate_2=2"
        self.assertEqual(self.b.request(comparison)[0],404)
        status,page=self.a.request(comparison)
        self.assertEqual(status,200)
        self.assertIn("Bob test",page)
        self.assertIn("Eve test",page)
        self.assertNotIn("Private organizer note",page)
        self.assertNotIn("Applicant text",page)
        self.assertEqual(self.a.request("/castings/1/compare?candidate_1=1&candidate_2=1")[0],400)
        self.assertEqual(self.a.request("/castings/1/compare?candidate_1=1&candidate_2=999")[0],404)
        self.assertEqual(self.a.request("/castings/1/applications/1/invite",{"revision":"1","app_revision":"1"})[0],409)
        status,page=self.a.request("/castings/1/copy")
        self.assertEqual(status,200)
        self.assertIn("Копия · Brand campaign",page)
        self.assertNotIn(day,page)
        self.assertNotIn(deadline,page)
        self.assertNotIn("Private organizer note",page)
        self.assertEqual(self.b.request("/castings/1/copy")[0],404)
        with connect(self.db) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM castings").fetchone()[0],1)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM shoots").fetchone()[0],0)
        # Withdraw clears the internal assessment; a new application gets a new revision.
        self.assertEqual(self.b.request("/castings/1/withdraw",{"app_revision":"1"})[0],409)
        self.assertEqual(self.b.request("/castings/1/withdraw",{"app_revision":"2"})[0],200)
        self.assertEqual(self.a.request(comparison)[0],404)
        self.assertEqual(self.b.request("/castings/1/apply",{"role":"Модель","revision":"1","app_revision":"3","note":"New application"})[0],200)
        self.assertNotIn("Private organizer note",self.a.request("/castings/1")[1])
        self.assertEqual(self.a.request("/castings/1/applications/1/review",review)[0],409)
        self.assertEqual(self.a.request("/castings/1/applications/1/review",dict(review,app_revision="4",stage="reserve"))[0],200)
        self.assertEqual(self.a.request("/people/3/block",{"confirm":"1"})[0],200)
        self.assertEqual(self.a.request(comparison)[0],404)
        self.assertEqual(self.a.request("/castings/1/applications/2/review",review)[0],403)
        self.assertEqual(self.a.request("/castings/1/applications/1/invite",{"revision":"1","app_revision":"5"})[0],200)
        self.assertIn("На согласовании",self.b.request("/shoots/1")[1])
        self.assertIn("Мест: 2 · Зарезервировано: 1 · Свободно: 1",self.a.request("/castings/1")[1])
        self.assertEqual(self.a.request("/castings/1/applications/1/review",dict(review,app_revision="6"))[0],409)

    def test_casting_application_and_shared_invitation(self):
        from datetime import date, timedelta
        today=pilot_today()
        casting=dict(self.terms,title="Synthetic casting",date=(today+timedelta(days=10)).isoformat(),deadline=(today+timedelta(days=5)).isoformat(),role_1="Модель",count_1="1",role_2="Стилист",count_2="1")
        self.assertEqual(self.a.request("/castings/new",dict(casting,deadline=(today-timedelta(days=1)).isoformat()))[0],400)
        self.assertEqual(self.a.request("/castings/new",dict(casting,role_2="Модель"))[0],400)
        self.assertEqual(self.a.request("/castings/new",casting)[0],200)
        self.assertIn("Synthetic casting",self.b.request("/castings?role="+urllib.parse.quote("Модель"))[1])
        self.assertNotIn("Synthetic casting",self.b.request("/castings?role="+urllib.parse.quote("Видеограф"))[1])
        self.assertEqual(self.a.request("/castings/1/apply",{"role":"Модель","revision":"1","note":"self"})[0],403)
        self.assertEqual(self.b.request("/castings/1/apply",{"role":"Модель","revision":"1","note":"Private casting note"})[0],200)
        self.assertEqual(self.b.request("/castings/1/apply",{"role":"Модель","revision":"1","note":"duplicate"})[0],409)
        self.assertIn("Private casting note",self.a.request("/castings/1")[1])
        self.assertNotIn("Private casting note",self.c.request("/castings/1")[1])
        self.assertEqual(self.c.request("/castings/1/applications/1/invite",{"revision":"1","app_revision":"1"})[0],404)
        self.assertEqual(self.a.request("/castings/1/edit",dict(casting,revision="1",role_1="",count_1=""))[0],409)
        self.assertEqual(self.c.request("/castings/1/apply",{"role":"Модель","revision":"1","note":"Second candidate"})[0],200)
        self.assertEqual(self.a.request("/castings/1/applications/1/invite",{"revision":"1","app_revision":"1"})[0],200)
        self.assertEqual(self.a.request("/castings/1/applications/2/invite",{"revision":"1","app_revision":"1"})[0],409)
        self.assertEqual(self.a.request("/castings/1/edit",dict(casting,revision="1",role_1="",count_1=""))[0],409)
        self.assertIn("На согласовании",self.b.request("/shoots/1")[1])
        self.assertEqual(self.c.request("/shoots/1")[0],404)
        self.assertEqual(self.a.request("/shoots/1/transition",{"revision":"1","action":"accept"})[0],403)
        self.assertEqual(self.b.request("/shoots/1/transition",{"revision":"1","action":"decline","note":"Test refusal"})[0],200)
        # Decline releases one slot; another candidate can be invited.
        self.assertEqual(self.a.request("/castings/1/applications/2/invite",{"revision":"1","app_revision":"1"})[0],200)
        self.assertEqual(self.c.request("/shoots/2/transition",{"revision":"1","action":"accept"})[0],200)
        self.assertIn("Подтверждена",self.a.request("/calendar")[1])
        self.assertIn("Synthetic casting",self.c.request("/castings/applications")[1])
        self.assertIn("Подтверждена",self.c.request("/castings/applications")[1])
        self.assertNotIn("Second candidate",self.b.request("/castings/1")[1])
        self.assertEqual(self.a.request("/castings/1/state",{"revision":"1","state":"closed"})[0],200)
        self.assertNotIn("Synthetic casting",self.b.request("/castings")[1])
        self.assertEqual(self.a.request("/castings/1/state",{"revision":"1","state":"open"})[0],409)
        self.assertEqual(self.a.request("/castings/1/state",{"revision":"2","state":"open"})[0],200)
        self.assertIn("Synthetic casting",self.b.request("/castings")[1])
        self.assertEqual(self.a.request("/castings/1/edit",dict(casting,revision="3",title="Updated casting"))[0],200)
        # Edits to the casting do not silently change a confirmed agreement.
        self.assertIn("Synthetic casting",self.c.request("/shoots/2")[1])
        self.assertIn("Updated casting",self.b.request("/castings/1")[1])
        with connect(self.db) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM shoots").fetchone()[0],2)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM casting_applications WHERE shoot_id IS NOT NULL").fetchone()[0],2)

    def test_casting_withdraw_reapply_and_stale(self):
        from datetime import date, timedelta
        today=pilot_today()
        data=dict(self.terms,title="Second casting",date=(today+timedelta(days=10)).isoformat(),deadline=(today+timedelta(days=3)).isoformat(),role_1="Модель",count_1="1")
        self.assertEqual(self.a.request("/castings/new",data)[0],200)
        self.assertEqual(self.a.request("/castings/1/edit",dict(data,revision="1",title="Revised casting"))[0],200)
        self.assertEqual(self.b.request("/castings/1/apply",{"role":"Модель","revision":"1","note":"Stale"})[0],409)
        self.assertEqual(self.b.request("/castings/1/apply",{"role":"Модель","revision":"2","note":"Fresh"})[0],200)
        self.assertEqual(self.b.request("/castings/1/withdraw",{"app_revision":"1"})[0],200)
        self.assertEqual(self.b.request("/castings/1/apply",{"role":"Модель","revision":"2","app_revision":"2","note":"Second try"})[0],200)
        self.assertEqual(self.a.request("/castings/1/applications/1/reject",{"app_revision":"3"})[0],200)
        self.assertIn("Отклонен",self.b.request("/castings/1")[1])
        self.assertEqual(self.b.request("/castings/1/apply",{"role":"Модель","revision":"2"})[0],409)

    def test_concurrent_casting_invites_reserve_only_one_slot(self):
        from datetime import date, timedelta
        from concurrent.futures import ThreadPoolExecutor
        today=pilot_today()
        casting=dict(self.terms,title="Limited casting",date=(today+timedelta(days=10)).isoformat(),deadline=(today+timedelta(days=5)).isoformat(),role_1="Модель",count_1="1")
        self.assertEqual(self.a.request("/castings/new",casting)[0],200)
        for client in (self.b,self.c):
            self.assertEqual(client.request("/castings/1/apply",{"role":"Модель","revision":"1","note":"Test"})[0],200)
        second_owner=Client(self.base)
        second_owner.request("/")
        self.assertEqual(second_owner.request("/login",{"username":"alice","password":"test-password-123"})[0],200)
        barrier=threading.Barrier(2)
        def invite(client,application):
            barrier.wait(timeout=5)
            return client.request(f"/castings/1/applications/{application}/invite",{"revision":"1","app_revision":"1"})[0]
        with ThreadPoolExecutor(max_workers=2) as pool:
            jobs=[pool.submit(invite,self.a,1),pool.submit(invite,second_owner,2)]
            self.assertEqual(sorted(job.result() for job in jobs),[200,409])
        with connect(self.db) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM shoots").fetchone()[0],1)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM casting_applications WHERE status='invited'").fetchone()[0],1)

    def test_direct_dialog_and_notifications(self):
        # Three separate sessions; only the two actual participants may read a dialog.
        self.assertIn("Новое сообщение",self.a.request("/people/2/dialog")[1])
        self.assertEqual(self.a.request("/people/2/dialog",{"body":"<script>test</script> Hello Bob"})[0],200)
        page=self.b.request("/dialogs/1")[1]
        self.assertIn("&lt;script&gt;test&lt;/script&gt;",page)
        self.assertNotIn("<script>test</script>",page)
        self.assertEqual(self.c.request("/dialogs/1")[0],404)
        self.assertEqual(self.c.request("/dialogs/1/message",{"body":"not allowed"})[0],404)
        self.assertEqual(self.c.request("/dialogs/1/read",{})[0],404)
        self.assertIn("Новое сообщение",self.b.request("/notifications")[1])
        self.assertIn('aria-label="Уведомления: 1"',self.b.request("/dialogs")[1])
        self.assertNotIn("Новое сообщение",self.c.request("/notifications")[1])
        self.assertEqual(self.c.request("/notifications/1/read",{})[0],404)
        self.assertEqual(self.b.request("/dialogs/1/read",{})[0],200)
        self.assertIn('aria-label="Уведомления: 0"',self.b.request("/dialogs")[1])
        self.assertEqual(self.b.request("/people/1/dialog",{"body":"Reply Alice"})[0],200)
        self.assertIn("Reply Alice",self.a.request("/dialogs/1")[1])
        self.assertEqual(self.a.request("/notifications/read-all",{})[0],200)
        with connect(self.db) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM dialogs").fetchone()[0],1)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM dialog_messages").fetchone()[0],2)

    def test_dialog_receipts_are_distinct_from_notifications(self):
        self.assertEqual(self.a.request("/people/2/dialog",{"body":"First"} )[0],200)
        self.assertEqual(self.a.request("/dialogs/1/message",{"body":"Second"} )[0],200)
        state=self.b.request("/communication/inbox-state")[1]
        self.assertEqual(json.loads(state)["messages"],2)
        sender_page=self.a.request("/dialogs/1")[1]
        self.assertIn('aria-label="Отправлено"',sender_page)
        self.assertNotIn('aria-label="Прочитано"',sender_page)
        self.assertIn('aria-label="Сообщения: 2 непрочитанных"',self.b.request("/dialogs")[1])
        self.assertEqual(self.b.request("/notifications/read-all",{})[0],200)
        self.assertEqual(json.loads(self.b.request("/communication/inbox-state")[1])["messages"],2)
        self.assertEqual(self.b.request("/dialogs/1/read",{"through":"1"})[0],200)
        self.assertEqual(json.loads(self.b.request("/communication/inbox-state")[1])["messages"],1)
        sender_page=self.a.request("/dialogs/1")[1]
        self.assertIn('aria-label="Прочитано"',sender_page)
        self.assertIn('aria-label="Отправлено"',sender_page)
        self.assertEqual(self.b.request("/dialogs/1/read",{"through":"999"})[0],400)
        self.assertEqual(self.c.request("/dialogs/1/read",{"through":"1"})[0],404)
        self.assertEqual(self.b.request("/dialogs/1/read",{})[0],200)
        self.assertEqual(json.loads(self.b.request("/communication/inbox-state")[1])["messages"],0)
        self.assertIn('class="pilot-messenger pilot-messenger-active"',self.a.request("/dialogs/1")[1])
        self.assertIn('data-chat-search',self.b.request("/dialogs")[1])

    def test_block_report_and_existing_shoot(self):
        self.invite()
        self.assertIn("Новое предложение съемки",self.b.request("/notifications")[1])
        self.assertEqual(self.a.request("/people/2/dialog",{"body":"Prior dialogue"})[0],200)
        self.assertEqual(self.b.request("/people/1/report",{"reason":"Спам","description":"Synthetic report"})[0],200)
        self.assertEqual(self.b.request("/people/1/report",{"reason":"Спам","description":"Duplicate"})[0],409)
        self.assertEqual(self.b.request("/people/1/block",{"confirm":"0"})[0],400)
        self.assertEqual(self.b.request("/people/1/block",{"confirm":"1"})[0],200)
        self.assertNotIn("Alice test",self.b.request("/catalog")[1])
        self.assertNotIn("Bob test",self.a.request("/catalog")[1])
        self.assertEqual(self.a.request("/people/2")[0],404)
        self.assertEqual(self.a.request("/people/2/invite",self.terms)[0],404)
        self.assertEqual(self.a.request("/people/2/dialog",{"body":"new forbidden message"})[0],403)
        self.assertEqual(self.b.request("/dialogs/1/message",{"body":"blocked both ways"})[0],403)
        self.assertIn("Prior dialogue",self.b.request("/dialogs/1")[1])
        self.assertEqual(self.a.request("/shoots/1/message",{"body":"blocked shoot discussion"})[0],403)
        self.assertEqual(self.a.request("/shoots/1/edit",dict(self.terms,revision="1",time="13:00"))[0],403)
        self.assertEqual(self.b.request("/shoots/1/transition",{"revision":"1","action":"accept"})[0],403)
        # Decline or cancellation remains possible for safety.
        self.assertEqual(self.b.request("/shoots/1/transition",{"revision":"1","action":"decline","note":"Declined"})[0],200)
        self.assertIn("Отменена",self.a.request("/shoots/1")[1])
        self.assertNotIn("Synthetic report",self.a.request("/notifications")[1])
        self.assertEqual(self.a.request("/reports")[0],404)
        with connect(self.db) as db:
            self.assertEqual(db.execute("SELECT status FROM reports").fetchone()[0],"open")
        self.assertEqual(self.a.request("/people/2/unblock",{})[0],200)
        self.assertEqual(self.a.request("/people/2")[0],404)  # Only the blocker can lift it.
        self.assertEqual(self.b.request("/people/1/unblock",{})[0],200)
        self.assertEqual(self.a.request("/people/2")[0],200)
        self.assertEqual(self.a.request("/dialogs/1/message",{"body":"Unblocked"})[0],200)
        import subprocess,sys
        result=subprocess.run([sys.executable,"-m","server.moderate","--db",str(self.db),"list"],capture_output=True,text=True,check=True)
        self.assertIn("Synthetic report",result.stdout)
        subprocess.run([sys.executable,"-m","server.moderate","--db",str(self.db),"resolve","1","reviewed","--reason","Synthetic review"],capture_output=True,text=True,check=True)
        with connect(self.db) as db:
            self.assertEqual(db.execute("SELECT status FROM reports").fetchone()[0],"reviewed")

    def test_block_hides_casual_profile_castings_and_portfolio(self):
        import io
        from datetime import date,timedelta
        from PIL import Image
        today=pilot_today()
        casting=dict(self.terms,title="Blocked casting",date=(today+timedelta(days=10)).isoformat(),deadline=(today+timedelta(days=5)).isoformat(),role_1="Модель",count_1="1")
        self.assertEqual(self.a.request("/castings/new",casting)[0],200)
        self.assertEqual(self.b.request("/castings/1/apply",{"role":"Модель","revision":"1","note":"Existing application"})[0],200)
        self.assertIn("Новый отклик",self.a.request("/notifications")[1])
        self.assertEqual(self.a.request("/portfolio",{"title":"Test series","kind":"portfolio","description":"","credits":""})[0],200)
        img=io.BytesIO()
        Image.new("RGB",(20,20),"blue").save(img,"JPEG")
        with connect(self.db) as db:
            db.execute("INSERT INTO portfolio_images(project_id,image,width,height,caption,created_at) VALUES (1,?,20,20,'Synthetic',0)",(img.getvalue(),))
        self.assertEqual(self.b.request("/people/1/block",{"confirm":"1"})[0],200)
        self.assertEqual(self.b.request("/castings/1")[0],404)
        self.assertNotIn("Blocked casting",self.b.request("/castings")[1])
        self.assertEqual(self.a.request("/castings/1/applications/1/invite",{"revision":"1","app_revision":"1"})[0],403)
        self.assertEqual(self.b.request("/portfolio/1")[0],404)
        self.assertEqual(self.b.request("/portfolio/images/1")[0],404)
        self.assertEqual(self.c.request("/portfolio/1")[0],200)

    def test_team_project_member_consent_and_linked_shoot(self):
        self.invite()  # A creates a private shoot contract with B.
        self.assertEqual(self.b.request("/teams/new",{"title":"Unauthorized link","brief":"","shoot":"1"})[0],409)
        self.assertEqual(self.a.request("/teams/new",{"title":"Synthetic team","brief":"Private creative brief","shoot":"1"})[0],200)
        self.assertIn("Связанная договоренность",self.a.request("/teams/1")[1])
        self.assertEqual(self.a.request("/teams/new",{"title":"Duplicate project","brief":"","shoot":"1"})[0],409)
        self.assertEqual(self.b.request("/teams/1")[0],404)  # Linked shoot alone doesn't confer access.
        self.assertEqual(self.c.request("/teams/1")[0],404)
        self.assertEqual(self.a.request("/teams/1/invite",{"person":"2","role":"Модель"})[0],200)
        page=self.b.request("/teams/1")[1]
        self.assertIn("Принять приглашение",page)
        self.assertNotIn("Private creative brief",page)
        self.assertEqual(self.b.request("/teams/1/message",{"body":"pending member"} )[0],403)
        self.assertIn("Приглашение в творческую команду",self.b.request("/notifications")[1])
        self.assertEqual(self.b.request("/teams/1/respond",{"decision":"accept"})[0],200)
        self.assertIn("Private creative brief",self.b.request("/teams/1")[1])
        self.assertEqual(self.b.request("/teams/1/respond",{"decision":"accept"})[0],409)
        self.assertEqual(self.a.request("/teams/1/invite",{"person":"3","role":"Стилист"})[0],200)
        self.assertEqual(self.c.request("/teams/1/respond",{"decision":"accept"})[0],200)
        self.assertNotIn("Связанная договоренность",self.c.request("/teams/1")[1])
        self.assertEqual(self.c.request("/shoots/1")[0],404)
        self.assertEqual(self.a.request("/teams/1/tasks",{"title":"Prepare garment","notes":"Synthetic task","assignee":"3","deadline":(pilot_today()+timedelta(days=5)).isoformat()})[0],200)
        self.assertEqual(self.b.request("/teams/1/tasks/1/toggle",{"revision":"1"})[0],404)
        self.assertEqual(self.c.request("/teams/1/tasks/1/toggle",{"revision":"1"})[0],200)
        self.assertIn("Готово",self.a.request("/teams/1")[1])
        self.assertEqual(self.c.request("/teams/1/tasks/1/toggle",{"revision":"1"})[0],409)
        self.assertEqual(self.b.request("/teams/1/tasks",{"title":"Assign others","notes":"","assignee":"3","deadline":""})[0],403)
        self.assertEqual(self.a.request("/teams/1/tasks",{"title":"Second task","notes":"","assignee":"3","deadline":""})[0],200)
        self.assertEqual(self.c.request("/teams/1/tasks/2/edit",{"revision":"1","title":"Unauthorized edit","notes":"","assignee":"3","deadline":""})[0],403)
        self.assertEqual(self.a.request("/teams/1/tasks/2/edit",{"revision":"1","title":"Reassigned task","notes":"","assignee":"2","deadline":""})[0],200)
        self.assertIn("Reassigned task",self.b.request("/teams/1")[1])
        self.assertEqual(self.c.request("/teams/1/tasks/2/toggle",{"revision":"2"})[0],404)
        self.assertEqual(self.b.request("/teams/1/tasks/2/toggle",{"revision":"2"})[0],200)
        self.assertEqual(self.b.request("/teams/1/references",{"title":"Bad","url":"javascript:alert(1)"})[0],400)
        self.assertEqual(self.b.request("/teams/1/references",{"title":"Internal","url":"https://127.0.0.1/"})[0],400)
        self.assertEqual(self.b.request("/teams/1/references",{"title":"Synthetic reference","url":"https://example.com/ref"})[0],200)
        self.assertIn("https://example.com/ref",self.c.request("/teams/1")[1])
        self.assertEqual(self.c.request("/teams/1/references/1/delete",{"confirm":"1"})[0],404)
        self.assertEqual(self.b.request("/teams/1/message",{"body":"Group test message <script>no</script>"})[0],200)
        self.assertIn("Group test message &lt;script&gt;no&lt;/script&gt;",self.c.request("/teams/1")[1])
        outsider=Client(self.base)
        self.assertEqual(outsider.register("dave","Dave test","Фотограф")[0],200)
        self.assertEqual(outsider.request("/teams/1")[0],404)
        self.assertEqual(outsider.request("/teams/1/message",{"body":"no"})[0],404)
        self.assertEqual(self.a.request("/teams/1/state",{"revision":"1","state":"archived"})[0],200)
        self.assertEqual(self.b.request("/teams/1/message",{"body":"archived"})[0],403)
        self.assertIn("Private creative brief",self.b.request("/teams/1")[1])
        self.assertEqual(self.a.request("/teams/1/state",{"revision":"2","state":"active"})[0],200)
        self.assertEqual(self.a.request("/teams/1/edit",{"revision":"3","title":"Updated team","brief":"Updated brief"})[0],200)
        self.assertIn("Updated brief",self.c.request("/teams/1")[1])
        self.assertEqual(self.a.request("/teams/1/members/3/remove",{"confirm":"1"})[0],200)
        self.assertEqual(self.c.request("/teams/1")[0],404)
        self.assertEqual(self.b.request("/teams/1/leave",{"confirm":"1"})[0],200)
        self.assertEqual(self.b.request("/teams/1")[0],404)

    def test_team_block_conflict_prevents_new_actions(self):
        self.assertEqual(self.a.request("/teams/new",{"title":"Test block team","brief":"Hidden brief","shoot":""})[0],200)
        self.assertEqual(self.a.request("/teams/1/invite",{"person":"2","role":"Модель"})[0],200)
        self.assertEqual(self.b.request("/teams/1/respond",{"decision":"accept"})[0],200)
        self.assertEqual(self.a.request("/teams/1/invite",{"person":"3","role":"Стилист"})[0],200)
        self.assertEqual(self.b.request("/people/3/block",{"confirm":"1"})[0],200)
        self.assertEqual(self.c.request("/teams/1/respond",{"decision":"accept"})[0],403)
        self.assertEqual(self.b.request("/people/3/unblock",{})[0],200)
        self.assertEqual(self.c.request("/teams/1/respond",{"decision":"accept"})[0],200)
        self.assertEqual(self.b.request("/people/3/block",{"confirm":"1"})[0],200)
        self.assertNotIn("Hidden brief",self.c.request("/teams/1")[1])
        self.assertEqual(self.c.request("/teams/1/message",{"body":"forbidden"})[0],403)
        self.assertEqual(self.b.request("/teams/1/tasks",{"title":"forbidden","assignee":"2"})[0],403)
        self.assertEqual(self.c.request("/teams/1/leave",{"confirm":"1"})[0],200)
        self.assertIn("Hidden brief",self.b.request("/teams/1")[1])
        self.assertEqual(self.a.request("/teams/1/invite",{"person":"3","role":"Стилист"})[0],409)

    def test_settings_is_discoverable_and_private(self):
        for client in (self.a,self.b):
            status,home=client.request("/")
            self.assertEqual(status,200)
            self.assertIn('href="/settings"',home)
            nav=home.split('aria-label="Главное меню">',1)[1].split('</nav>',1)[0]
            self.assertNotIn('href="/"',nav)
            self.assertNotIn('href="/settings"',nav)
            self.assertNotIn('href="/profile"',nav)
            self.assertIn('class="pilot-more',nav)
            self.assertIn('href="/favorites"',nav)
            self.assertIn('class="pilot-account-menu"',home)
            self.assertIn('data-sidebar-toggle',home)
            status,page=client.request("/settings")
            self.assertEqual(status,200)
            self.assertIn('aria-current="page"',page)
            for route in ("/settings/appearance","/settings/security","/blocks","/plans","/notifications","/profile","/app-install"):
                self.assertIn(route,page)
            self.assertIn('href="/settings"',client.request("/profile")[1])
        self.assertNotIn('name="palette"',self.a.request("/profile")[1])

    def test_appearance_is_validated_and_account_specific(self):
        self.assertIn('data-palette="sage" data-theme="light"',self.a.request("/")[1])
        self.assertEqual(self.a.request("/settings/appearance",{"palette":"<script>bad</script>","theme":"dark"})[0],400)
        self.assertEqual(self.a.request("/settings/appearance",{"palette":"sand","theme":"dark"})[0],200)
        self.assertIn('data-palette="sand" data-theme="dark"',self.a.request("/")[1])
        self.assertIn('data-palette="sage" data-theme="light"',self.b.request("/")[1])
        self.a.request("/logout",{})
        self.a.request("/login",{"username":"alice","password":"test-password-123"})
        self.assertIn('data-palette="sand" data-theme="dark"',self.a.request("/")[1])
        self.assertIn("Твои люди.",self.a.request("/")[1])
        self.assertIn("Найди свою команду",self.a.request("/catalog")[1])

    def test_demo_and_private_files(self):
        self.assertIn("app.js",self.a.request("/demo/")[1])
        self.assertEqual(self.a.request("/demo/app.js")[0],200)
        self.assertEqual(self.a.request("/server/app.py")[0],404)
        self.assertEqual(self.a.request("/demo/../server/app.py")[0],404)
        self.assertEqual(self.a.request("/demo/.pilot-data/wkadre.sqlite3")[0],404)

if __name__=="__main__":
    unittest.main()
