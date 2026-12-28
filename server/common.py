"""Common domain validation and escaped form builders."""
import html
import re
from datetime import date

ROLES = ("Модель", "Фотограф", "Визажист", "Стилист", "Видеограф", "Агентство", "Бренд", "Другое")
FORMATS = {"tfp": "TFP", "paid": "Оплата", "discuss": "Обсуждается"}
STATES = {"pending": "На согласовании", "confirmed": "Подтверждена", "cancelled": "Отменена", "completed": "Завершена"}
FIELDS = {"title": 100, "concept": 2000, "date": 10, "time": 5, "city": 100, "location": 250,
          "role": 100, "amount": 20, "currency": 3, "format": 12, "duration": 4,
          "requirements": 2000, "comment": 2000}
FIELDS.update({"price_unit":12,"organizer_deliverable":1000,"recipient_deliverable":1000,
               "delivery_date":10,"usage":1000})
PRICE_UNITS={"":"Не указано","shoot":"За съемку","hour":"За час","shift":"За смену","package":"За пакет"}
LABELS = {"title": "Название", "concept": "Идея", "date": "Дата (МСК)", "time": "Время (МСК)", "city": "Город",
          "location": "Место", "role": "Роль участника", "format": "Формат", "amount": "Бюджет",
          "currency": "Валюта", "duration": "Длительность, мин.", "requirements": "Требования",
          "comment": "Комментарий", "price_unit":"Единица оплаты",
          "organizer_deliverable":"Что передает организатор", "recipient_deliverable":"Что передает участник",
          "delivery_date":"Срок передачи результата (МСК)", "usage":"Условия использования / публикации"}

def esc(value):
    return html.escape(str(value if value is not None else ""), quote=True)

def normalize_terms(terms):
    """Read old JSON without inventing new agreed terms."""
    return {k:terms.get(k,"") for k in FIELDS}

def validate_terms(form):
    terms = {}
    for field, limit in FIELDS.items():
        value = form.get(field, "").strip()
        if len(value) > limit:
            raise ValueError(f"{LABELS[field]}: слишком длинное значение.")
        terms[field] = value
    for field in ("title", "concept", "date", "time", "city", "location", "role"):
        if not terms[field]:
            raise ValueError(f"Заполни поле «{LABELS[field]}».")
    try:
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", terms["date"]) or not 1900 <= date.fromisoformat(terms["date"]).year <= 2100:
            raise ValueError()
    except ValueError:
        raise ValueError("Укажи корректную дату.") from None
    if not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", terms["time"]):
        raise ValueError("Укажи корректное время.")
    if not re.fullmatch(r"[0-9]{1,4}",terms["duration"]) or not 15 <= int(terms["duration"]) <= 1440:
        raise ValueError("Длительность должна быть от 15 до 1440 минут.")
    if terms["format"] not in FORMATS or terms["currency"] not in ("RUB", "USD", "EUR"):
        raise ValueError("Укажи формат сотрудничества и валюту.")
    if terms["price_unit"] not in PRICE_UNITS:
        raise ValueError("Укажи допустимую единицу оплаты.")
    if terms["delivery_date"]:
        try:
            if not re.fullmatch(r"\d{4}-\d{2}-\d{2}",terms["delivery_date"]):
                raise ValueError()
            due=date.fromisoformat(terms["delivery_date"])
            if not date.fromisoformat(terms["date"]) <= due <= date(2100,12,31):
                raise ValueError()
        except ValueError:
            raise ValueError("Срок передачи должен быть не раньше даты съемки.") from None
    if terms["format"] == "paid":
        if not re.fullmatch(r"\d{1,9}(\.\d{1,2})?", terms["amount"]) or float(terms["amount"]) <= 0:
            raise ValueError("Введи положительную сумму.")
    else:
        terms["amount"] = ""
        terms["price_unit"] = ""
    return terms


class Problem(Exception):
    def __init__(self, status, message):
        self.status, self.message = status, message

def require_user(user):
    if user is None:
        raise Problem(401, "Сначала войди в аккаунт.")

def field(name, label, value="", kind="text", required=False, limit=None):
    req = " required" if required else ""
    maximum = f' maxlength="{limit}"' if limit else ""
    if kind == "textarea":
        control = f'<textarea name="{esc(name)}"{req}{maximum}>{esc(value)}</textarea>'
    else:
        control = f'<input name="{esc(name)}" type="{esc(kind)}" value="{esc(value)}"{req}{maximum}>'
    return f'<label class="form-label">{esc(label)}{control}</label>'

def select(name, label, options, value=""):
    return '<label class="form-label">'+esc(label)+f'<select name="{esc(name)}">'+"".join(
        f'<option value="{esc(k)}"'+(" selected" if str(k)==str(value) else "")+f'>{esc(v)}</option>' for k,v in options
    )+'</select></label>'

