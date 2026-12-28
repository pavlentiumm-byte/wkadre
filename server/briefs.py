"""Reusable, non-submitting brief templates and grouped form controls."""
from server.common import FIELDS, LABELS, FORMATS, PRICE_UNITS, esc, field, select, normalize_terms

TEMPLATES = {
    "tfp": ("TFP / творческая съемка", {"title":"Творческая TFP-съемка","format":"tfp","concept":"Согласовать настроение, образы, свет и референсы заранее.","organizer_deliverable":"Отобранные и обработанные кадры в согласованном количестве.","recipient_deliverable":"Участие в съемке по согласованному образу."}),
    "commercial": ("Коммерческая съемка", {"title":"Коммерческая съемка","format":"paid","price_unit":"shoot","concept":"Уточнить задачу клиента, аудиторию и результат.","usage":"До съемки согласовать площадки, период использования и разрешение на публикацию."}),
    "fashion": ("Fashion / editorial", {"title":"Fashion editorial","format":"discuss","concept":"Серия кадров с единой стилистикой: образы, свет, крупность и настроение.","requirements":"Согласовать мудборд, количество образов, стилиста и визажиста."}),
    "catalog": ("E-commerce / каталог", {"title":"Каталожная съемка","format":"paid","price_unit":"shift","concept":"Согласовать количество товаров, ракурсы и требования к карточкам.","organizer_deliverable":"Кадры на каждый артикул; формат и число согласовать.","usage":"Уточнить площадки размещения каталога."}),
    "beauty": ("Beauty / макияж", {"title":"Beauty-съемка","format":"discuss","concept":"Крупные планы, текстуры, макияж и свет.","requirements":"Согласовать подготовку кожи, образ, визажиста и референсы."}),
}

def template_values(key):
    if key and key not in TEMPLATES:
        from server.common import Problem
        raise Problem(400,"Неизвестный шаблон.")
    return dict(TEMPLATES[key][1]) if key else {}

def template_picker(path,key):
    return '<section class="pilot-template-picker"><h2>Начать с шаблона</h2><p>Это только черновик. Даты, место и сумма не подставляются; проверь все перед отправкой.</p>'+f'<form class="pilot-filters" method="get" action="{esc(path)}">'+select("template","Тип съемки",[("","Пустой бриф")]+[(k,v[0]) for k,v in TEMPLATES.items()],key)+'<button class="pilot-secondary" type="submit">Выбрать шаблон</button></form></section>'

def safe_copy_values(terms):
    """Previous private terms may contain personal data in any free-text field.
    Only bounded, generic categorical fields are copied automatically."""
    t=normalize_terms(terms)
    return {k:t[k] for k in ("format","currency","duration","price_unit")}

def section(title,contents):
    return f'<fieldset class="pilot-brief-section"><legend>{esc(title)}</legend>{contents}</fieldset>'

def brief_fields(t,casting=False,deadline=""):
    def f(k,kind="text",required=False):
        return field(k,LABELS[k],t.get(k,""),kind,required,FIELDS[k])
    out=section("1. Идея и задача",f("title",required=True)+f("concept","textarea",True))
    schedule=f("date","date",True)+f("time","time",True)+f("city",required=True)+f("location",required=True)+f("duration",required=True)
    if casting:
        schedule+=field("deadline","Срок подачи заявок (МСК)",deadline,"date",True)
    else:
        schedule+=f("role",required=True)
    out+=section("2. Место, время и участие (МСК)",schedule)
    out+=section("3. Формат и бюджет",select("format","Формат",list(FORMATS.items()),t.get("format","discuss"))+field("amount","Бюджет на участника (для оплаты)" if casting else "Бюджет (для оплаты)",t.get("amount",""),limit=20)+select("currency","Валюта",[(c,c) for c in ("RUB","USD","EUR")],t.get("currency","RUB"))+select("price_unit",LABELS["price_unit"],list(PRICE_UNITS.items()),t.get("price_unit","")))
    out+=section("4. Результат и передача",'<p class="pilot-muted">Что передает организатор и что передает участник. Для открытого кастинга это информация для всех кандидатов.</p>'+f("organizer_deliverable","textarea")+f("recipient_deliverable","textarea")+f("delivery_date","date")+f("usage","textarea")+'<p class="pilot-muted">Условия публикации - текст для согласования, не договор и не автоматическое разрешение на использование.</p>')
    out+=section("5. Подготовка и комментарии",f("requirements","textarea")+f("comment","textarea"))
    return out

def display_value(k,v):
    return FORMATS.get(v,v) if k=="format" else PRICE_UNITS.get(v,v) if k=="price_unit" else v

def terms_description(terms):
    return "".join(f'<dt>{esc(LABELS[k])}</dt><dd>{esc(display_value(k,v))}</dd>' for k,v in terms.items() if k in LABELS and k!="title" and v)
