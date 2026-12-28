"""QA regressions for repeat submissions and professional fields."""
import json
import re
import time
from datetime import timedelta
import unittest
from server import profiles
from server.app import connect, init_db
from server.pilot_clock import pilot_today
import test_pilot

class QARegressionTests(unittest.TestCase):
    def setUp(self):
        self.fixture=test_pilot.PilotTests()
        self.fixture.setUp()
        self.a,self.b=self.fixture.a,self.fixture.b
        self.db=self.fixture.db
    def tearDown(self):
        self.fixture.tearDown()
    def test_role_roundtrip_and_public_current_role_only(self):
        self.assertEqual(self.b.request('/profile/details',{'detail_height':'176','detail_hair':'Synthetic brown'})[0],200)
        profile=dict(name='Bob test',role='Фотограф',city='',specialties='',bio='',rate='')
        self.assertEqual(self.b.request('/profile',profile)[0],200)
        self.assertNotIn('Synthetic brown',self.a.request('/people/2')[1])
        self.assertEqual(self.b.request('/profile/details',{'details_role':'Модель','detail_height':'175'})[0],409)
        self.assertEqual(self.b.request('/profile/details',{'details_role':'Фотограф','detail_equipment':'Synthetic gear'})[0],200)
        self.assertIn('Synthetic gear',self.a.request('/people/2')[1])
        self.assertEqual(self.b.request('/profile',dict(profile,role='Модель'))[0],200)
        self.assertIn('value="176"',self.b.request('/profile/edit')[1]);self.assertNotIn('Synthetic gear',self.a.request('/people/2')[1])
        with connect(self.db) as db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM professional_details WHERE user_id=2').fetchone()[0],2)
        status,body=self.b.request('/settings/export',{'current_password':'test-password-123'})
        self.assertEqual(status,200)
        records=json.loads(body)['professional_details']
        self.assertEqual({r['role'] for r in records},{'Модель','Фотограф'})
    def test_legacy_profile_migration(self):
        with connect(self.db) as db:
            db.execute('DROP TABLE professional_details')
            db.execute('CREATE TABLE professional_details (user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,role TEXT NOT NULL,fields TEXT NOT NULL)')
            db.execute('INSERT INTO professional_details VALUES (?,?,?)',(2,'Модель','{"height":"176"}'))
        init_db(self.db);init_db(self.db)
        with connect(self.db) as db:
            self.assertEqual(profiles.get_details(db,2,'Модель'),{'height':'176'})
            db.execute('INSERT INTO professional_details VALUES (?,?,?)',(2,'Фотограф','{"equipment":"Synthetic"}'))
            self.assertEqual(db.execute('SELECT COUNT(*) FROM professional_details WHERE user_id=2').fetchone()[0],2)
            self.assertEqual(db.execute('PRAGMA foreign_key_check').fetchall(),[])
    def test_repeat_invite_is_idempotent_in_pending_only(self):
        t=self.fixture.terms
        self.assertEqual(self.a.request('/people/2/invite',t)[0],200)
        self.assertEqual(self.a.request('/people/2/invite',t)[0],200)
        self.assertEqual(self.a.request('/people/2/invite',dict(t,time='13:00'))[0],200)
        with connect(self.db) as db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM shoots').fetchone()[0],2)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM notifications WHERE category='shoot_invite'").fetchone()[0],2)
        self.assertEqual(self.b.request('/shoots/1/transition',{'revision':'1','action':'accept'})[0],200)
        self.assertEqual(self.a.request('/people/2/invite',t)[0],200)
        with connect(self.db) as db:self.assertEqual(db.execute('SELECT COUNT(*) FROM shoots').fetchone()[0],3)
    def test_favorite_add_remove_and_retries(self):
        for data in ({},{'action':'add'}):self.assertEqual(self.a.request('/people/2/favorite',data)[0],200)
        self.assertIn('Bob test',self.a.request('/favorites')[1])
        for _ in range(2):self.assertEqual(self.a.request('/people/2/favorite',{'action':'remove'})[0],200)
        self.assertNotIn('Bob test',self.a.request('/favorites')[1])
        self.assertEqual(self.a.request('/people/2/favorite',{'action':'toggle'})[0],400)


    def test_long_dialog_pages_and_bounded_receipts(self):
        self.assertEqual(self.a.request("/people/2/dialog",{"body":"QA uniquely old"})[0],200)
        with connect(self.db) as db:
            db.executemany("INSERT INTO dialog_messages(dialog_id,sender,body,created_at) VALUES (1,1,?,?)",[(f"QA {i:03d}",int(time.time())) for i in range(101)])
        status,page=self.b.request("/dialogs/1")
        self.assertEqual(status,200)
        self.assertNotIn("QA uniquely old",page)
        old=re.search(r'href="(/dialogs/1\?before=[0-9]+)"',page).group(1)
        lo=re.search(r'name="from_id" value="([0-9]+)"',page).group(1)
        hi=re.search(r'name="through" value="([0-9]+)"',page).group(1)
        self.assertEqual(self.b.request("/dialogs/1/read",{"from_id":lo,"through":hi})[0],200)
        self.assertEqual(json.loads(self.b.request("/communication/inbox-state")[1])["messages"],2)
        status,earlier=self.b.request(old);self.assertEqual(status,200);self.assertIn("QA uniquely old",earlier)
        self.assertEqual(self.fixture.c.request(old)[0],404)
        self.assertEqual(self.b.request("/dialogs/1?before=-1")[0],400)
        lo=re.search(r'name="from_id" value="([0-9]+)"',earlier).group(1)
        hi=re.search(r'name="through" value="([0-9]+)"',earlier).group(1)
        back=re.search(r'name="return_before" value="([0-9]+)"',earlier).group(1)
        self.assertEqual(self.b.request("/dialogs/1/read",{"from_id":lo,"through":hi,"return_before":back})[0],200)
        self.assertEqual(json.loads(self.b.request("/communication/inbox-state")[1])["messages"],0)

    def test_notification_panel_and_calendar_privacy(self):
        self.fixture.invite()
        self.assertNotIn("Входящее предложение",self.b.request("/")[1])
        self.assertIn("Входящее предложение",self.b.request("/communication/inbox-panel")[1])
        self.assertNotIn("Test shoot",self.fixture.c.request("/communication/inbox-panel")[1])
        self.assertIn('pilot-workspace-switch',self.b.request("/calendar")[1])
        self.assertNotIn("Test shoot",self.b.request("/calendar")[1])
        self.assertEqual(self.b.request("/shoots/1/transition",{"revision":"1","action":"accept"})[0],200)
        month=self.fixture.terms["date"][:7]
        status,body=self.b.request("/calendar?month="+month)
        self.assertEqual(status,200)
        self.assertIn("pilot-cal-table",body);self.assertIn("Test shoot",body)
        self.assertNotIn("Test shoot",self.fixture.c.request("/calendar?month="+month)[1])


    def test_expired_castings_do_not_consume_active_capacity(self):
        day=(pilot_today()+timedelta(days=20)).isoformat()
        deadline=(pilot_today()+timedelta(days=10)).isoformat()
        form=dict(self.fixture.terms,date=day,deadline=deadline,role_1="Модель",count_1="1")
        self.assertEqual(self.a.request("/castings/new",form)[0],200)
        with connect(self.db) as db:
            db.execute("UPDATE castings SET deadline=? WHERE id=1",((pilot_today()-timedelta(days=1)).isoformat(),))
            row=db.execute("SELECT terms,deadline,created_at,updated_at FROM castings WHERE id=1").fetchone()
            for _ in range(19):
                db.execute("INSERT INTO castings(owner,terms,deadline,status,revision,created_at,updated_at) VALUES (1,?,?,'open',1,?,?)",tuple(row))
        self.assertEqual(self.a.request("/castings/new",dict(form,title="New after expiring"))[0],200)
