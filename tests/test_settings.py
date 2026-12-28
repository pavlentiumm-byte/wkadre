"""HTTP settings regression with independent synthetic accounts."""
import tempfile
import threading
import unittest
import urllib.parse
from pathlib import Path
from server.app import make_server, connect
from tests.test_pilot import Client
from server.settings_views import NETWORKS,LEGACY_NOTES

class SettingsTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.path=Path(self.tmp.name)/"settings.sqlite3"
        self.server=make_server(port=0,db_path=self.path)
        self.thread=threading.Thread(target=self.server.serve_forever,daemon=True); self.thread.start()
        self.base=f"http://127.0.0.1:{self.server.server_port}"
        self.a,self.b=Client(self.base),Client(self.base)
        self.assertEqual(self.a.register("alice","Alice demo","Фотограф")[0],200)
        self.assertEqual(self.b.register("bob","Bob demo","Модель")[0],200)
    def tearDown(self):
        self.server.shutdown(); self.server.server_close(); self.thread.join(); self.tmp.cleanup()
    def test_isolation_and_history(self):
        status,body=self.a.request("/settings")
        self.assertEqual(status,200)
        self.assertIn("Язык настроек",body)
        self.assertIn("История обновлений",body)
        status,body=self.a.request("/settings/language",{"language":"en"})
        self.assertEqual(status,200)
        self.assertIn("Other screens remain in Russian",body)
        self.assertIn("Social media",body)
        self.assertNotIn("Other screens remain in Russian",self.b.request("/settings")[1])
        status,body=self.a.request("/settings/history")
        self.assertEqual(status,200)
        self.assertIn("Server pilot milestones",body)
        self.assertEqual(body.count("<time datetime="),len(LEGACY_NOTES))
        self.assertIn("Home: from discovery to a shoot",body)
        self.assertEqual(self.a.request("/settings/language",{"language":"xx"})[0],400)
        self.assertEqual(self.a.request("/settings/language",{"language":"ru"},csrf=False)[0],403)
        self.assertIn("Язык настроек",self.a.request("/settings/language",{"language":"ru"})[1])
    def test_social_links_and_support(self):
        form={k:"" for k in NETWORKS}
        form.update(confirm="1",vk="https://vk.com/synthetic",wfolio="https://synthetic.example.com")
        self.assertEqual(self.a.request("/settings/socials",form)[0],200)
        body=self.b.request("/people/1")[1]
        self.assertIn('href="https://vk.com/synthetic"',body)
        self.assertIn('rel="noopener noreferrer"',body)
        for bad in ("javascript:alert(1)","https://evil.example/", "https://vk.com@evil.example/s", "https://vk.com:443/s", "https://vk.com/"):
            self.assertEqual(self.a.request("/settings/socials",dict(form,vk=bad))[0],400)
        self.assertEqual(self.a.request("/settings/socials",dict(form,wfolio="https://127.0.0.1"))[0],400)
        self.assertEqual(self.a.request("/settings/socials",dict(form,confirm=""))[0],400)
        self.assertIn("https://vk.com/synthetic",self.b.request("/people/1")[1])
        self.assertEqual(self.a.request("/settings/socials",dict(form,vk=""))[0],200)
        self.assertNotIn("https://vk.com/synthetic",self.b.request("/people/1")[1])
        self.a.request("/settings")
        data=urllib.parse.urlencode({"message":"Synthetic bug <html>","csrf":self.a.csrf}).encode()
        with self.a.opener.open(self.base+"/settings/support",data,timeout=5) as r:
            self.assertEqual(r.headers.get_content_type(),"text/plain")
            self.assertIn('attachment; filename="vkadre-support.txt"',r.headers["Content-Disposition"])
            self.assertIn("Synthetic bug <html>",r.read().decode())
        self.assertEqual(self.a.request("/settings/support",{"message":" "})[0],400)
