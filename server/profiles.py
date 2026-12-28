"""Role-specific professional profiles, services and private pilot portfolios."""
from __future__ import annotations
import io
import json
import re
import warnings
from email import policy
from email.parser import BytesParser

MAX_UPLOAD = 8 * 1024 * 1024
MAX_PIXELS = 20_000_000
MAX_IMAGE_BYTES = 1_500_000
MAX_USER_BYTES = 15 * 1024 * 1024

SCHEMA = """
CREATE TABLE IF NOT EXISTS professional_details (
 user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
 role TEXT NOT NULL, fields TEXT NOT NULL, PRIMARY KEY(user_id,role)
);
CREATE TABLE IF NOT EXISTS services (
 id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
 title TEXT NOT NULL, description TEXT NOT NULL, price INTEGER, duration INTEGER, created_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS service_owner ON services(user_id);
CREATE TABLE IF NOT EXISTS portfolio_projects (
 id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
 title TEXT NOT NULL, description TEXT NOT NULL, credits TEXT NOT NULL, project_kind TEXT NOT NULL, created_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS portfolio_owner ON portfolio_projects(user_id);
CREATE TABLE IF NOT EXISTS portfolio_images (
 id INTEGER PRIMARY KEY, project_id INTEGER NOT NULL REFERENCES portfolio_projects(id) ON DELETE CASCADE,
 image BLOB NOT NULL, width INTEGER NOT NULL, height INTEGER NOT NULL, caption TEXT NOT NULL, created_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS portfolio_project ON portfolio_images(project_id);
CREATE TABLE IF NOT EXISTS profile_covers(
 user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
 image_id INTEGER REFERENCES portfolio_images(id) ON DELETE SET NULL
);
"""

def migrate(db):
    """Preserve existing professional data; allow separate fields per role."""
    columns=db.execute("PRAGMA table_info(professional_details)").fetchall()
    if next((c["pk"] for c in columns if c["name"]=="role"),0):
        return
    db.execute("BEGIN IMMEDIATE")
    db.execute("ALTER TABLE professional_details RENAME TO professional_details_legacy")
    db.execute("""CREATE TABLE professional_details (
        user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        role TEXT NOT NULL, fields TEXT NOT NULL, PRIMARY KEY(user_id,role))""")
    db.execute("INSERT INTO professional_details SELECT user_id,role,fields FROM professional_details_legacy")
    db.execute("DROP TABLE professional_details_legacy")
    db.commit()

# Each field: (label, max length, optional inclusive numeric bounds).
COMMON = {"experience": ("Опыт, лет", 2, (0, 60)), "travel": ("Выезд и командировки", 100, None)}
ROLE_FIELDS = {
 "Модель": {"height": ("Рост, см", 3, (100, 230)), "bust": ("Обхват груди, см", 3, (40, 200)),
            "waist": ("Обхват талии, см", 3, (35, 200)), "hips": ("Обхват бедер, см", 3, (40, 200)),
            "clothing": ("Размер одежды", 30, None), "hair": ("Цвет волос", 80, None),
            "eyes": ("Цвет глаз", 80, None), "agency": ("Агентство", 100, None)},
 "Фотограф": {"genres": ("Жанры съемки", 200, None), "turnaround": ("Срок обработки, дней", 3, (1, 180)),
              "equipment": ("Оборудование и условия", 200, None)},
 "Визажист": {"techniques": ("Специализация", 200, None), "hair_services": ("Работа с волосами", 100, None)},
 "Стилист": {"direction": ("Направления стилизации", 200, None), "wardrobe": ("Подбор и аренда одежды", 100, None)},
 "Видеограф": {"video_genres": ("Типы съемки", 200, None), "editing": ("Монтаж и постпродакшен", 200, None),
               "turnaround": ("Срок монтажа, дней", 3, (1, 180))},
 "Агентство": {"agency_type": ("Направление деятельности", 200, None), "casting": ("Типы кастингов", 200, None)},
 "Бренд": {"industry": ("Отрасль", 150, None), "cooperation": ("Типы сотрудничества", 200, None)},
 "Другое": {"direction": ("Направление работы", 200, None)},
}
PROJECT_KINDS = {"portfolio": "Портфолио", "snaps": "Снепы", "commercial": "Коммерческий проект", "editorial": "Editorial"}

def profile_cover(db,uid):
    chosen=db.execute("SELECT image_id FROM profile_covers WHERE user_id=?",(uid,)).fetchone()
    if chosen:
        if chosen["image_id"] is None:
            return None
        return db.execute("""SELECT i.id FROM portfolio_images i JOIN portfolio_projects p ON p.id=i.project_id
          WHERE i.id=? AND p.user_id=? AND p.project_kind!='snaps'""",(chosen["image_id"],uid)).fetchone()
    return db.execute("""SELECT i.id FROM portfolio_images i JOIN portfolio_projects p ON p.id=i.project_id
        WHERE p.user_id=? AND p.project_kind!='snaps' ORDER BY i.id LIMIT 1""",(uid,)).fetchone()

def fields_for(role):
    return COMMON | ROLE_FIELDS.get(role, {})

def validate_details(role, form):
    result = {}
    for key, (label, limit, bounds) in fields_for(role).items():
        value = form.get("detail_"+key,"").strip()
        if not value:
            continue
        if len(value)>limit or (bounds and (not re.fullmatch(r"[0-9]+",value) or not bounds[0]<=int(value)<=bounds[1])):
            raise ValueError(f"{label}: проверь значение.")
        result[key]=value
    return result

def get_details(db, user_id, role):
    row=db.execute("SELECT fields,role FROM professional_details WHERE user_id=? AND role=?",(user_id,role)).fetchone()
    if not row or row["role"]!=role:
        return {}
    values=json.loads(row["fields"])
    return {k:v for k,v in values.items() if k in fields_for(role)}

def optional_int(value, label, low, high):
    if not value:
        return None
    if not re.fullmatch(r"[0-9]{1,9}",value) or not low<=int(value)<=high:
        raise ValueError(f"{label}: проверь значение.")
    return int(value)

def valid_text(value, label, limit, required=False):
    value=value.strip()
    if len(value)>limit or (required and not value):
        raise ValueError(f"{label}: проверь значение.")
    return value

def parse_upload(content_type, body):
    """Bounded multipart parser; never trust filename or content type."""
    if "\r" in content_type or "\n" in content_type or len(content_type)>500:
        raise ValueError("Некорректное вложение.")
    raw=b'Content-Type: '+content_type.encode('ascii')+b'\r\nMIME-Version: 1.0\r\n\r\n'+body
    message=BytesParser(policy=policy.default).parsebytes(raw)
    if not message.is_multipart() or message.defects:
        raise ValueError("Некорректное вложение.")
    fields, file = {}, None
    parts=list(message.iter_parts())
    if not 1<=len(parts)<=6:
        raise ValueError("Некорректное вложение.")
    for part in parts:
        name=part.get_param("name",header="Content-Disposition")
        data=part.get_payload(decode=True)
        if part.is_multipart() or not isinstance(data,bytes) or part.get_content_disposition()!="form-data":
            raise ValueError("Некорректное вложение.")
        if name=="photo" and part.get_filename():
            if file is not None or len(data)>MAX_UPLOAD:
                raise ValueError("Загрузи один файл до 8 МБ.")
            file=data
        elif name in ("csrf","caption") and name not in fields and len(data)<=8192:
            fields[name]=data.decode("utf-8")
        else:
            raise ValueError("Некорректное поле формы.")
    if file is None:
        raise ValueError("Выбери фотографию.")
    return fields,file

def normalize_image(raw):
    """Decode and downsample into a fresh JPEG, eliminating metadata and untrusted payloads."""
    if not raw or len(raw)>MAX_UPLOAD:
        raise ValueError("Файл должен быть не больше 8 МБ.")
    try:
        from PIL import Image, ImageOps, UnidentifiedImageError
    except ImportError:
        raise ValueError("Загрузка фото недоступна: установи зависимости из server/requirements.txt.") from None
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error",Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(raw)) as im:
                if im.format not in ("JPEG","PNG","WEBP") or im.width * im.height > MAX_PIXELS or getattr(im,"n_frames",1)!=1:
                    raise ValueError("Поддерживаются только статические JPEG, PNG и WebP до 20 мегапикселей.")
                im.load()
                rotated=ImageOps.exif_transpose(im)
                rotated.thumbnail((1600,1600),Image.Resampling.LANCZOS)
                if rotated.mode in ("RGBA","LA") or "transparency" in rotated.info:
                    rgba=rotated.convert("RGBA")
                    rgb=Image.new("RGB",rgba.size,"white")
                    rgb.paste(rgba,mask=rgba.getchannel("A"))
                else:
                    rgb=rotated.convert("RGB")
                # New JPEG strips source EXIF, ICC, comments and appended data.
                output=io.BytesIO()
                rgb.save(output,"JPEG",quality=83,optimize=True)
                encoded=output.getvalue()
                if len(encoded)>MAX_IMAGE_BYTES:
                    raise ValueError("Фото после обработки слишком большое.")
                return encoded,rgb.width,rgb.height
    except (UnidentifiedImageError,OSError,Image.DecompressionBombError,Image.DecompressionBombWarning) as exc:
        raise ValueError("Не удалось прочитать изображение. Проверь формат файла.") from exc
