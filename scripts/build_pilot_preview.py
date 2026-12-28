"""Generate read-only synthetic preview from the live pilot and a previous preview route list.
Developer-only: python -m pip install lxml; run from the repository root.
Usage: python -m scripts.build_pilot_preview PREVIOUS.html OUTPUT.html --version SHA [--web]
Does not access user accounts, make network requests, or deploy.
"""
import argparse
import base64
import hashlib
import json
import re
import tempfile
import threading
import urllib.parse
from pathlib import Path
from lxml import html as lx
from server.showcase import create_showcase
from server.app import make_server
from tests.test_pilot import Client

ROOT=Path(__file__).resolve().parents[1]
LABELS={"/settings/history":"История обновлений","/settings?preview_lang=en":"Settings (English, partial)","/settings/history?preview_lang=en":"Update history (English)","/settings":"Настройки","/blocks":"Заблокированные аккаунты","/teams":"Команды","/locations":"Локации","/inspiration":"Вдохновение","/favorites":"Избранное","/collections":"Подборки","/saved-searches":"Сохраненные поиски","/catalog":"Каталог","/castings":"Кастинги"}
COMMON=("/settings","/settings/history","/blocks","/teams","/locations","/inspiration","/favorites","/collections","/saved-searches")
EN=("/settings?preview_lang=en","/settings/history?preview_lang=en")
def enc(v): return urllib.parse.quote(v,safe="~!*'()")
def canonical(path):
    u=urllib.parse.urlsplit(path)
    return u.path+("?" + urllib.parse.urlencode(sorted(urllib.parse.parse_qsl(u.query,keep_blank_values=True))) if u.query else "")
def href_for(role,route,frag=""):
    return "#"+role+"|"+enc(route)+("|"+enc(frag) if frag else "")

def render(client,role,route,allowed,images,english=False):
    actual=route.split("?preview_lang=",1)[0]
    status,source=client.request(actual)
    assert status==200,(role,route,status)
    dom=lx.fromstring(source)
    title=dom.xpath('//title/text()')[0].removesuffix(' - ВКадре')
    body=dom.xpath('//body')[0]
    for warning in body.xpath('.//*[@class="pilot-warning"]'):
        warning.text="Тестовый просмотр · Вымышленные данные · Изменения не сохраняются"

    available={canonical(r):r for r in allowed}
    for e in body.xpath('.//script|.//iframe|.//object|.//embed|.//link|.//meta|.//style|.//base'):
        e.drop_tree()
    for e in body.iter():
        for k in list(e.attrib):
            if k.lower().startswith('on') or k in ('srcset','formaction','form','ping','target','download'):
                e.attrib.pop(k,None)
    for e in body.xpath('.//a[@href]'):
        u=urllib.parse.urlsplit(urllib.parse.urljoin(client.base+actual,e.get('href')))
        target=u.path+('?' + u.query if u.query else '')
        if english and target in ("/settings","/settings/history"):
            target+="?preview_lang=en"
        # Exact editorial allowlist. No embeds, fetches or affiliate links.
        from server.editorial import PUBLIC_LINKS
        if e.get('href') in PUBLIC_LINKS:
            e.set('rel','noopener noreferrer');e.set('target','_blank');continue
        if u.scheme+'://'+u.netloc==client.base and canonical(target) in available:
            e.set('href',href_for(role,available[canonical(target)],u.fragment))
        else:
            e.attrib.pop('href');e.set('aria-disabled','true');e.set('title','Эта ссылка недоступна в демоверсии')
    for img in body.xpath('.//img'):
        src=img.attrib.pop('src','');u=urllib.parse.urlsplit(urllib.parse.urljoin(client.base,src))
        if u.scheme+'://'+u.netloc!=client.base or not u.path.startswith(('/demo/assets/demo/','/portfolio/images/')):
            img.drop_tree();continue
        with client.opener.open(u.geturl(),timeout=5) as res:
            mime=res.headers.get_content_type()
            assert mime in ('image/jpeg','image/webp','image/png'),mime
            data=res.read()
        key=hashlib.sha256(data).hexdigest()[:20]
        images[key]='data:'+mime+';base64,'+base64.b64encode(data).decode()
        img.set('data-preview-image',key)
    for f in body.xpath('.//form'):
        action=f.get('action')
        local="appearance" if actual=="/settings" and action=="/settings/appearance" else "language" if actual=="/settings" and action=="/settings/language" else "readonly"
        for inp in f.xpath('.//input[@type="hidden"]'):inp.drop_tree()
        for field in f.xpath('.//input|.//select|.//textarea|.//button'):
            if field.tag=='input' and field.get('type')=='password':
                field.set('type','text');field.attrib.pop('name',None);field.attrib.pop('value',None);field.set('placeholder','Недоступно в превью')
            if local=="readonly":field.set('disabled','disabled')
            elif field.tag=='button':
                field.set('type','button');field.text='Apply in demo' if english else 'Применить в демо'
        cls=f.get('class','');f.attrib.clear();f.tag='div';f.set('class',cls);f.set('role','group');f.set('data-preview-form',local)
        if local!="readonly":
            note=lx.Element('p',{'class':'pilot-muted'});note.text='Preview only. No account data is stored.' if english else 'Только демонстрация. Изменения в аккаунте не сохраняются.';f.addnext(note)
    for field in body.xpath('.//input|.//select|.//textarea|.//button'):
        if 'data-sidebar-toggle' in field.attrib:
            field.attrib.pop('hidden',None);field.attrib.pop('disabled',None)
        elif 'data-chat-search' in field.attrib or 'data-unread-filter' in field.attrib:field.attrib.pop('disabled',None)
        elif not field.xpath('ancestor::*[@data-preview-form="appearance" or @data-preview-form="language"]'):field.set('disabled','disabled')
    markup=''.join(lx.tostring(x,encoding='unicode',method='html') for x in body)
    assert '<form' not in markup and 'name="csrf"' not in markup and 'type="password"' not in markup
    return {'title':title,'html':markup}

PREVIEW_CSS="""
#preview-controls{margin-left:215px;padding:8px 38px;max-width:1600px;background:var(--surface);border-bottom:1px solid var(--line);position:relative;z-index:5}
#preview-controls .pv-bar{display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap}
.pv-badge{font-size:11px;letter-spacing:.04em;font-weight:650;color:var(--muted)}
.pv-status{font-size:11px;color:var(--muted);margin:0;line-height:1.35}
#pv-settings>summary{cursor:pointer;min-height:44px;display:inline-flex;align-items:center;gap:7px;list-style:none;padding:8px 12px;border:1px solid var(--line);border-radius:11px;font-size:12px;color:var(--ink);font-weight:550}
#pv-settings>summary::-webkit-details-marker{display:none}
#pv-settings>summary::after{content:"▾";font-size:11px}
#pv-settings[open]>summary::after{content:"▴"}
#pv-settings>summary:focus-visible{outline:2px solid var(--focus);outline-offset:3px}
.pv-controls{display:grid;grid-template-columns:minmax(110px,1fr) minmax(170px,2fr) minmax(110px,1fr) auto;gap:10px;align-items:end;margin-top:12px}
.pv-controls label{font-size:11px;font-weight:600;color:var(--muted);min-width:0;display:grid;gap:4px}
.pv-controls select{max-width:100%;width:100%;min-height:44px}
.pv-controls button{white-space:nowrap;min-height:44px}
.pv-count{font-size:10px;color:var(--muted);display:block;margin:10px 0}
.pv-back{font-size:12px;display:inline-flex;min-height:44px;align-items:center}
#preview-controls[hidden]{display:none}
body>main [disabled]{opacity:.64;cursor:not-allowed}
body a[aria-disabled=true]{opacity:.52;cursor:default;text-decoration:none}
@media(min-width:801px){:root[data-sidebar=collapsed] #preview-controls{margin-left:75px}}
@media(max-width:1100px){#preview-controls{margin-left:185px;padding-left:25px;padding-right:25px}}
@media(max-width:800px){#preview-controls{margin-left:75px;padding-left:22px;padding-right:22px}.pv-controls{grid-template-columns:repeat(2,minmax(0,1fr))}}
@media(max-width:560px){#preview-controls{margin:0;padding:7px 14px;max-width:100%}.pv-status{font-size:10px}.pv-controls{grid-template-columns:repeat(2,minmax(0,1fr));gap:7px}.pv-controls label:nth-child(2){grid-column:1/-1;grid-row:2}.pv-controls label:nth-child(3){grid-column:2;grid-row:1}.pv-controls button{grid-column:1/-1;grid-row:3}}
"""
JS="""(()=>{
'use strict';
const data=JSON.parse(document.getElementById('pv-data').textContent);
const roleSelect=document.getElementById('pv-role'),pageSelect=document.getElementById('pv-page');
const palette=document.getElementById('pv-palette'),theme=document.getElementById('pv-theme');
const details=document.getElementById('pv-settings'),counter=document.getElementById('pv-counter');
if(!new URLSearchParams(location.search).has('qa'))document.getElementById('preview-controls').hidden=true;
const title=document.getElementById('pv-settings-label');
let shown=[],activeRole='photo',activePage='/',collapsed=false;
const language={};
const total=Object.values(data.roles).reduce((n,r)=>n+Object.keys(r.pages).length,0);
const url=(role,route,anchor='')=>'#'+role+'|'+encodeURIComponent(route)+(anchor?'|'+encodeURIComponent(anchor):'');
const add=(el,v,l)=>{const o=document.createElement('option');o.value=v;o.textContent=l;el.append(o)};
for(const [r,v] of Object.entries(data.roles))add(roleSelect,r,v.label);
function decode(){
 try{const [r,p,a]=location.hash.slice(1).split('|');
  if(Object.hasOwn(data.roles,r)){
   let route=decodeURIComponent(p||'%2F');
   if(route.includes('?preview_lang=en'))language[r]='en';
   if((route==='/settings'||route==='/settings/history')&&language[r]==='en')route+='?preview_lang=en';
   if(Object.hasOwn(data.roles[r].pages,route))return [r,route,decodeURIComponent(a||'')];
   return [r,'/',''];
  }
 }catch(_err){}
 return ['photo','/',''];
}
function refreshTheme(){
 theme.textContent=document.documentElement.dataset.theme==='dark'?'Светлая тема':'Темная тема';
 const f=document.querySelector('[data-preview-form="appearance"]');
 if(f){f.querySelector('[name=palette]').value=document.documentElement.dataset.palette;f.querySelector('[name=theme]').value=document.documentElement.dataset.theme}
}
function setSidebar(){
 document.documentElement.dataset.sidebar=collapsed?'collapsed':'expanded';
 const t=document.querySelector('[data-sidebar-toggle]');
 if(t){t.setAttribute('aria-pressed',String(collapsed));t.setAttribute('aria-label',collapsed?'Развернуть меню':'Свернуть меню');t.title=t.getAttribute('aria-label')}
}
function render(){
 const [role,route,anchor]=decode();
 if(shown.length&&role===activeRole&&route===activePage){if(anchor)document.getElementById(anchor)?.scrollIntoView();return;}
 activeRole=role;activePage=route;roleSelect.value=role;pageSelect.replaceChildren();
 const pages=data.roles[role].pages;
 for(const [path,p] of Object.entries(pages))add(pageSelect,path,p.label);
 pageSelect.value=route;counter.textContent=total+' экранов · сборка '+data.version;
 title.textContent='Тестовый профиль: '+data.roles[role].label;
 for(const el of shown)el.remove();shown=[];
 const template=document.createElement('template');template.innerHTML=pages[route].html;
 for(const img of template.content.querySelectorAll('img[data-preview-image]')){const src=data.images[img.dataset.previewImage];if(src)img.src=src}
 for(const el of [...template.content.children]){shown.push(el);document.body.append(el)}
 document.title=pages[route].title+' · ВКадре';
 const toggle=document.querySelector('[data-sidebar-toggle]');
 if(toggle)toggle.addEventListener('click',()=>{collapsed=!collapsed;setSidebar()});setSidebar();
 const form=document.querySelector('[data-preview-form="appearance"]');
 if(form)form.querySelector('button').addEventListener('click',()=>{const p=form.querySelector('[name=palette]').value,t=form.querySelector('[name=theme]').value;document.documentElement.dataset.palette=p;document.documentElement.dataset.theme=t;palette.value=p;refreshTheme()});
 const lng=document.querySelector('[data-preview-form="language"]');
 if(lng)lng.querySelector('button').addEventListener('click',()=>{const v=lng.querySelector('[name=language]:checked')?.value||lng.querySelector('select[name=language]')?.value||'ru';language[role]=v;location.hash=url(role,v==='en'?'/settings?preview_lang=en':'/settings')});
 const date=new Intl.DateTimeFormat('sv-SE',{timeZone:'Europe/Moscow',year:'numeric',month:'2-digit',day:'2-digit'}).format(new Date());
 for(const item of document.querySelectorAll('[data-editorial-until]'))if(item.dataset.editorialUntil<date)item.remove();
 const editorial=document.querySelector('.pilot-editorial-list');
 if(editorial&&!editorial.children.length){const empty=document.createElement('p');empty.className='pilot-home-empty';empty.textContent='Новых проверенных материалов пока нет.';editorial.append(empty)}
 const chatTools=document.querySelector('[data-chat-tools]');
 if(chatTools){
   chatTools.hidden=false;
   const q=chatTools.querySelector('[data-chat-search]'),b=chatTools.querySelector('[data-unread-filter]');
   const filter=()=>{let n=0;const rows=[...document.querySelectorAll('.pilot-dialog-row')];for(const row of rows){row.hidden=!(row.querySelector('strong').textContent.toLowerCase().includes(q.value.trim().toLowerCase())&&(b.getAttribute('aria-pressed')!=='true'||row.classList.contains('pilot-dialog-unread')));if(!row.hidden)n++}document.querySelector('[data-no-dialogs]').hidden=n>0||rows.length===0};
   q.addEventListener('input',filter);b.addEventListener('click',()=>{b.setAttribute('aria-pressed',String(b.getAttribute('aria-pressed')!=='true'));filter()});
 }
 const chatLog=document.querySelector('[data-chat-log]');if(chatLog)chatLog.scrollTop=chatLog.scrollHeight;
 refreshTheme();
 requestAnimationFrame(()=>{if(anchor)document.getElementById(anchor)?.scrollIntoView();else window.scrollTo(0,0)});
}
roleSelect.addEventListener('change',()=>{const r=roleSelect.value;location.hash=url(r,Object.hasOwn(data.roles[r].pages,activePage)?activePage:'/');details.open=false});
pageSelect.addEventListener('change',()=>{const p=pageSelect.value;if(p==='/settings'||p==='/settings/history')language[activeRole]='ru';location.hash=url(activeRole,p);details.open=false});
palette.addEventListener('change',()=>{document.documentElement.dataset.palette=palette.value;refreshTheme()});
theme.addEventListener('click',()=>{document.documentElement.dataset.theme=document.documentElement.dataset.theme==='dark'?'light':'dark';refreshTheme()});
document.addEventListener('pointerdown',e=>{for(const menu of document.querySelectorAll('.pilot-account-menu[open],.pilot-more[open]'))if(!menu.contains(e.target))menu.open=false});
document.addEventListener('keydown',e=>{if(e.key==='Escape')for(const menu of document.querySelectorAll('.pilot-account-menu[open],.pilot-more[open]')){menu.open=false;menu.querySelector('summary')?.focus()}});
document.addEventListener('submit',e=>e.preventDefault(),true);
window.addEventListener('hashchange',render);render();
})();"""

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("previous",type=Path);parser.add_argument("output",type=Path)
    parser.add_argument("--version",required=True);parser.add_argument("--web",action="store_true")
    args=parser.parse_args()
    prior=json.loads(re.search(r'<script id="pv-data" type="application/json">(.*?)</script>',args.previous.read_text(),re.S).group(1))
    result={"version":args.version,"roles":{},"images":{}}
    with tempfile.TemporaryDirectory() as d:
        db=Path(d)/'showcase.sqlite3'
        pw=create_showcase(db);server=make_server(port=0,db_path=db,closed_registration=True)
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        base=f'http://127.0.0.1:{server.server_port}'
        try:
            for role,old in prior['roles'].items():
                client=Client(base);client.request('/')
                assert client.request('/login',{'username':'demo_'+role,'password':pw})[0]==200
                # Preserve actual old routes; include new navigation and history and primary role CTAs.
                old_routes=[p for p in old['pages'] if p not in EN]
                routes=list(dict.fromkeys([*old_routes,*COMMON]))
                status,home=client.request('/');assert status==200
                anchors=lx.fromstring(home).xpath('//main//a[@href]')
                known={canonical(r) for r in routes}
                status,inbox=client.request('/dialogs');assert status==200
                anchors+=lx.fromstring(inbox).xpath('//a[starts-with(@href,"/dialogs/")]')
                for a in anchors:
                    h=a.get('href')
                    if h.startswith(('/catalog?','/castings?','/dialogs/')) and canonical(h) not in known:
                        routes.append(h);known.add(canonical(h))
                allowed=routes+list(EN);pages={}
                for route in routes:
                    data=render(client,role,route,allowed,result['images'])
                    pages[route]={'label':old['pages'].get(route,{}).get('label',LABELS.get(route,data['title'])),**data}
                assert client.request('/settings/language',{'language':'en'})[0]==200
                for route in EN:
                    data=render(client,role,route,allowed,result['images'],True)
                    pages[route]={'label':LABELS[route],**data}
                result['roles'][role]={'label':old['label'],'pages':pages}
                print(role,len(pages))
        finally:
            server.shutdown();server.server_close();thread.join()
    css="\n".join((ROOT/p).read_text() for p in ("styles.css","server/pilot.css","server/pilot-design.css","server/pilot-polish.css"))+PREVIEW_CSS
    for asset in ("pilot-contours.svg","pilot-chat-contours.svg"):
        encoded=base64.b64encode((ROOT/"server"/asset).read_bytes()).decode()
        css=css.replace("/"+asset,"data:image/svg+xml;base64,"+encoded)
    data=json.dumps(result,ensure_ascii=False,separators=(',',':')).replace('<','\\u003c')
    back=''
    html='''<!doctype html><html lang="ru" data-palette="sage" data-theme="light"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<meta name="robots" content="noindex,nofollow"><meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data:; font-src data:; connect-src 'none'; form-action 'none'; base-uri 'none'; object-src 'none'; frame-src 'none'">
<title>ВКадре</title><style>'''+css+'''</style></head><body>
<div id="preview-controls" role="region" aria-label="Управление демоверсией">
<div class="pv-bar"><span class="pv-badge">ВКАДРЕ / ПРОВЕРКА ИНТЕРФЕЙСА</span><p class="pv-status">Вымышленные данные. Без регистрации и сохранения.</p></div>
<details id="pv-settings"><summary><span id="pv-settings-label">Режим просмотра</span></summary>
<div class="pv-controls"><label>Роль<select id="pv-role" aria-label="Роль"></select></label><label>Экран<select id="pv-page" aria-label="Экран"></select></label><label>Палитра<select id="pv-palette" aria-label="Палитра"><option value="sage">Шалфей</option><option value="sand">Песок</option><option value="slate">Сланец</option></select></label><button id="pv-theme" class="pilot-secondary" type="button">Темная тема</button></div><p class="pv-count" id="pv-counter"></p>'''+back+'''</details>
</div><noscript>Для навигации по демонстрации нужен JavaScript.</noscript>
<script id="pv-data" type="application/json">'''+data+'</script><script>'+JS+'</script></body></html>'
    args.output.write_text(html)
    print("screens",sum(len(v['pages']) for v in result['roles'].values()),"images",len(result['images']))
if __name__=="__main__":main()
