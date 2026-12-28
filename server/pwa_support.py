"""Fixed allowlist and integrity policy for the installable pilot."""
import base64
import hashlib
from pathlib import Path

ROOT=Path(__file__).parent/"pwa"
ASSETS={
    "/manifest.webmanifest":("manifest.webmanifest","application/manifest+json; charset=utf-8"),
    "/pwa-register.js":("register.js","text/javascript; charset=utf-8"),
    "/pwa-worker.js":("worker.js","text/javascript; charset=utf-8"),
    **{"/pwa/"+name:(name,"image/png") for name in ("icon-192.png","icon-512.png","maskable-512.png","apple-touch-icon.png")},
}
REGISTER_HASH="sha256-"+base64.b64encode(hashlib.sha256((ROOT/"register.js").read_bytes()).digest()).decode("ascii")

def head():
    return f'''<meta name="theme-color" content="#3d5447"><meta name="apple-mobile-web-app-capable" content="yes">
<meta name="apple-mobile-web-app-title" content="ВКадре"><meta name="apple-mobile-web-app-status-bar-style" content="default">
<link rel="manifest" href="/manifest.webmanifest"><link rel="icon" type="image/png" sizes="192x192" href="/pwa/icon-192.png">
<link rel="apple-touch-icon" sizes="180x180" href="/pwa/apple-touch-icon.png">
<script src="/pwa-register.js" integrity="{REGISTER_HASH}" defer></script>'''

def install_page():
    return '''<section class="pilot-panel pilot-install-panel"><h2>ВКадре как приложение</h2>
<p>Открывай ВКадре с домашнего экрана, как обычное приложение. Это веб-версия, а не публикация в App Store или Google Play.</p>
<button type="button" class="primary" id="pilot-install" hidden>Установить ВКадре</button>
<h3>iPhone / iPad</h3><p>В Safari открой адрес работающего ВКадре, нажми «Поделиться», затем «На экран Домой». Названия пунктов могут различаться в зависимости от версии iOS.</p>
<h3>Android</h3><p>В Chrome открой адрес работающего ВКадре, выбери меню браузера и «Установить приложение» или «Добавить на главный экран».</p>
<h3>Компьютер</h3><p>В поддерживаемых Chrome или Edge используй значок установки в адресной строке или меню браузера.</p>
<p class="pilot-muted">Сейчас пилот доступен только на компьютере, где запущен локальный сервер. Для установки с телефона нужен будущий защищенный HTTPS-адрес. Без соединения доступен лишь нейтральный экран ошибки: съемки, профили, сообщения и пароли не кэшируются приложением. Уведомления push и офлайн-редактирование не подключены.</p>
<a class="pilot-secondary" href="/">Вернуться на главную</a></section>'''
