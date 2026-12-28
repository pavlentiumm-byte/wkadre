"""Private owner-only estimate; values are manual records, never transactions."""
import re
from server import profiles
from server.common import Problem, esc, field, select

SCHEMA="""
CREATE TABLE IF NOT EXISTS project_budget_items(
 id INTEGER PRIMARY KEY,
 team_id INTEGER NOT NULL REFERENCES teams(id) ON DELETE CASCADE,
 category TEXT NOT NULL, title TEXT NOT NULL,
 quantity100 INTEGER NOT NULL CHECK(quantity100 BETWEEN 1 AND 100000),
 unit TEXT NOT NULL,
 price_cents INTEGER NOT NULL CHECK(price_cents BETWEEN 0 AND 1000000000),
 actual_cents INTEGER CHECK(actual_cents BETWEEN 0 AND 1000000000000),
 revision INTEGER NOT NULL DEFAULT 1
);
CREATE INDEX IF NOT EXISTS budget_team ON project_budget_items(team_id,id);
"""
CATEGORIES={"studio":"Студия / локация","model":"Модель","photo_video":"Фото / видео","makeup":"Визажист","styling":"Стилист","props":"Реквизит","transport":"Транспорт","other":"Прочее"}
UNITS={"item":"Штука","hour":"Час","shift":"Смена","service":"Услуга","trip":"Поездка","package":"Пакет"}
MAX_ITEMS=50

def hundredths(value,label,low,high,optional=False):
    """Parse 0-2 decimal places without floating-point or locale assumptions."""
    value=value.strip().replace(",",".")
    if optional and not value:
        return None
    if not re.fullmatch(r"[0-9]{1,11}(?:\.[0-9]{1,2})?",value):
        raise Problem(400,f"{label}: укажи число с точностью до двух знаков.")
    whole,_,fraction=value.partition(".")
    n=int(whole)*100+int(fraction.ljust(2,"0") or "0")
    if not low<=n<=high:
        raise Problem(400,f"{label}: значение вне допустимого диапазона.")
    return n

def planned(row):
    # Round the line to a kopeck half-up, then add lines using integers.
    return (row["quantity100"]*row["price_cents"]+50)//100

def decimal_value(n):
    if n is None:
        return ""
    return f"{n//100}.{n%100:02d}"

def money(n):
    sign="−" if n<0 else ""
    n=abs(n)
    return sign+f"{n//100:,}".replace(","," ")+f",{n%100:02d} ₽"

def validated(f):
    category=f.get("category","")
    unit=f.get("unit","")
    if category not in CATEGORIES or unit not in UNITS:
        raise Problem(400,"Выбери категорию и единицу.")
    title=profiles.valid_text(f.get("title",""),"Статья сметы",100,True)
    qty=hundredths(f.get("quantity",""),"Количество",1,100000)
    price=hundredths(f.get("price",""),"Плановая цена",0,1000000000)
    actual=hundredths(f.get("actual",""),"Внесенная фактическая сумма",0,1000000000000,True)
    return category,title,qty,unit,price,actual

def totals(rows):
    plan=sum(planned(r) for r in rows)
    known=[r for r in rows if r["actual_cents"] is not None]
    actual=sum(r["actual_cents"] for r in known)
    matched_plan=sum(planned(r) for r in known)
    return plan,actual,matched_plan,len(known)

class BudgetViews:
    def budget_owner(self,tid):
        t=self.team(tid)
        if t["owner"]!=self.user["id"] or t["member_status"]!="accepted":
            raise Problem(404,"Смета не найдена.")
        return t

    def budget_fields(self,r=None):
        d=dict(r) if r else {}
        return (select("category","Категория",list(CATEGORIES.items()),d.get("category","other"))
                +field("title","Статья сметы (без личных данных)",d.get("title",""),required=True,limit=100)
                +field("quantity","Количество",decimal_value(d.get("quantity100",100)),required=True,limit=14)
                +select("unit","Единица",list(UNITS.items()),d.get("unit","service"))
                +field("price","Плановая цена за единицу, ₽",decimal_value(d.get("price_cents")),required=True,limit=14)
                +field("actual","Внесенная фактическая сумма за всю строку, ₽ (необязательно)",decimal_value(d.get("actual_cents")),limit=14))

    def budget_get(self,path):
        m=re.fullmatch(r"/teams/([0-9]{1,18})/budget(?:/([0-9]{1,18})/edit)?",path)
        if not m:
            return False
        tid=int(m[1])
        t=self.budget_owner(tid)
        if m[2]:
            self.team_write_access(t)
            r=self.db.execute("SELECT * FROM project_budget_items WHERE team_id=? AND id=?",(tid,int(m[2]))).fetchone()
            if not r:
                raise Problem(404,"Статья не найдена.")
            self.page("Редактировать статью сметы",'<section class="pilot-panel"><p>Только организатор. Никаких реальных платежей.</p>'+self.form(path,f'<input type="hidden" name="revision" value="{r["revision"]}">'+self.budget_fields(r),"Сохранить статью")+'</section>')
            return True
        from server import teams
        writable=t["status"]=="active" and not teams.has_conflict(self.db,tid,self.user["id"])
        rows=self.db.execute("SELECT * FROM project_budget_items WHERE team_id=? ORDER BY id",(tid,)).fetchall()
        plan,actual,matched_plan,known=totals(rows)
        diff=(f'<p>Отклонение по внесенным строкам: {esc(money(actual-matched_plan))}.</p>' if known else '<p>Фактические суммы не внесены.</p>')
        body=f'<p><a class="pilot-secondary" href="/teams/{tid}">К проекту</a> <span class="tag">Только организатор</span></p><section class="pilot-panel"><h2>{esc(t["title"])}</h2><p>Это личная смета и вручную внесенные суммы, не платежи и не общие условия команды. Цены участников не подтягиваются из их договоренностей. До {MAX_ITEMS} строк. Все суммы в рублях, строки округляются до копеек.</p><div class="pilot-summary-grid"><article class="pilot-summary-card"><h3>Плановая сумма</h3><p class="pilot-budget-total">{esc(money(plan))}</p></article><article class="pilot-summary-card"><h3>Фактически внесено</h3><p class="pilot-budget-total">{esc(money(actual)) if known else "Не указано"}</p><p>{known} из {len(rows)} строк</p></article></div>{diff}</section>'
        if not writable:
            body+='<p>Редактирование недоступно: проект в архиве или общие действия приостановлены.</p>'
        body+='<section class="pilot-panel"><h2>Статьи сметы</h2>'
        for r in rows:
            body+=f'<article class="pilot-service"><span class="tag">{esc(CATEGORIES[r["category"]])}</span><h3>{esc(r["title"])}</h3><p>{esc(decimal_value(r["quantity100"]))} · {esc(UNITS[r["unit"]])} × {esc(money(r["price_cents"]))}</p><p>План: {esc(money(planned(r)))} · Внесено: {esc(money(r["actual_cents"])) if r["actual_cents"] is not None else "Не указано"}</p>'
            if writable:
                body+=f'<a class="pilot-secondary" href="/teams/{tid}/budget/{r["id"]}/edit">Изменить статью</a>'+self.form(f'/teams/{tid}/budget/{r["id"]}/delete',f'<input type="hidden" name="revision" value="{r["revision"]}"><label><input type="checkbox" name="confirm" value="1" required> Удалить статью</label>',"Удалить статью")
            body+='</article>'
        if not rows:
            body+='<p>Пока нет статей сметы.</p>'
        body+='</section>'
        if writable:
            body+='<section class="pilot-panel"><h2>Новая статья</h2>'+self.form(f"/teams/{tid}/budget",self.budget_fields(),"Добавить статью")+'</section>'
        self.page("Личная смета проекта",body)
        return True

    def budget_post(self,path,f):
        m=re.fullmatch(r"/teams/([0-9]{1,18})/budget(?:/([0-9]{1,18})/(edit|delete))?",path)
        if not m:
            return False
        self.db.execute("BEGIN IMMEDIATE")
        tid=int(m[1])
        t=self.budget_owner(tid)
        self.team_write_access(t)
        if m[2]:
            iid=int(m[2])
            r=self.db.execute("SELECT * FROM project_budget_items WHERE team_id=? AND id=?",(tid,iid)).fetchone()
            if not r:
                raise Problem(404,"Статья не найдена.")
            if f.get("revision")!=str(r["revision"]):
                raise Problem(409,"Статья изменена. Обнови страницу.")
            if m[3]=="delete":
                if f.get("confirm")!="1":
                    raise Problem(400,"Подтверди удаление.")
                self.db.execute("DELETE FROM project_budget_items WHERE id=? AND team_id=?",(iid,tid))
            else:
                self.db.execute("""UPDATE project_budget_items SET category=?,title=?,quantity100=?,unit=?,price_cents=?,actual_cents=?,revision=revision+1
                    WHERE id=? AND team_id=?""",(*validated(f),iid,tid))
        else:
            if self.db.execute("SELECT COUNT(*) FROM project_budget_items WHERE team_id=?",(tid,)).fetchone()[0]>=MAX_ITEMS:
                raise Problem(400,"Достигнут лимит статей.")
            self.db.execute("""INSERT INTO project_budget_items(team_id,category,title,quantity100,unit,price_cents,actual_cents)
                VALUES(?,?,?,?,?,?,?)""",(tid,*validated(f)))
        self.db.commit()
        self.redirect(f"/teams/{tid}/budget")
        return True
