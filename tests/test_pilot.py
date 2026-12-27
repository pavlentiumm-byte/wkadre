"""Network integration tests for the pilot with separate cookie jars and a temporary SQLite database."""
import http.cookiejar
import re
import tempfile
import threading
import unittest
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from server.app import make_server, connect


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
        self.terms={"title":"Test shoot", "concept":"<script>alert(1)</script>", "date":"2027-01-15",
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
        self.invite()
        self.assertEqual(self.b.request("/shoots/1/transition",{"revision":"1","action":"decline","note":""})[0],400)
        self.assertEqual(self.b.request("/shoots/1/transition",{"revision":"1","action":"decline","note":"Unavailable"})[0],200)
        self.assertIn("Отменена",self.a.request("/shoots/1")[1])
        self.assertNotIn("Test shoot",self.a.request("/calendar")[1])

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

    def test_demo_and_private_files(self):
        self.assertIn("app.js",self.a.request("/demo/")[1])
        self.assertEqual(self.a.request("/demo/app.js")[0],200)
        self.assertEqual(self.a.request("/server/app.py")[0],404)
        self.assertEqual(self.a.request("/demo/../server/app.py")[0],404)
        self.assertEqual(self.a.request("/demo/.pilot-data/wkadre.sqlite3")[0],404)

if __name__=="__main__":
    unittest.main()
