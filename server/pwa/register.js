/* PWA registration and non-personal sidebar display preference; no background sync. */
(() => {
  if ("serviceWorker" in navigator && window.isSecureContext) {
    navigator.serviceWorker.register("/pwa-worker.js",{scope:"/",updateViaCache:"none"}).catch(()=>{});
  }
  let installEvent=null;
  const showInstall=()=>{
    const button=document.getElementById("pilot-install");
    if(button)button.hidden=!installEvent;
  };
  window.addEventListener("beforeinstallprompt",event=>{
    if(!document.getElementById("pilot-install"))return;
    event.preventDefault();
    installEvent=event;
    showInstall();
  });
  document.addEventListener("DOMContentLoaded",()=>{
    const toggle=document.querySelector('[data-sidebar-toggle]');
    if(toggle){
      let collapsed=false;
      try{collapsed=localStorage.getItem('wkadre.sidebar.collapsed')==='1';}catch(_error){}
      const apply=()=>{
        document.documentElement.dataset.sidebar=collapsed?'collapsed':'expanded';
        toggle.setAttribute('aria-pressed',String(collapsed));
        toggle.setAttribute('aria-label',collapsed?'Развернуть меню':'Свернуть меню');
        toggle.title=toggle.getAttribute('aria-label');
      };
      apply();toggle.hidden=false;
      toggle.addEventListener('click',()=>{
        collapsed=!collapsed;apply();
        try{localStorage.setItem('wkadre.sidebar.collapsed',collapsed?'1':'0');}catch(_error){}
      });
    }
    const disclosures=[...document.querySelectorAll('.pilot-account-menu,.pilot-more,.pilot-notification-menu,.pilot-dialog-more')];
    for(const menu of disclosures)menu.addEventListener('toggle',()=>{
      if(menu.open)for(const other of disclosures)if(other!==menu)other.open=false;
    });
    document.addEventListener('pointerdown',event=>{
      for(const menu of disclosures)if(menu.open&&!menu.contains(event.target))menu.open=false;
    });
    document.addEventListener('keydown',event=>{
      if(event.key==='Escape')for(const menu of disclosures)if(menu.open){menu.open=false;menu.querySelector('summary')?.focus();}
    });
    const button=document.getElementById("pilot-install");
    if(button)button.addEventListener("click",async()=>{
      if(!installEvent)return;
      const event=installEvent;
      installEvent=null;
      showInstall();
      try{await event.prompt();}catch(_error){/* Manual instructions remain available. */}
    });
    showInstall();
  });
  window.addEventListener("appinstalled",()=>{installEvent=null;showInstall();});
})();

/* A server-confirmed inbox, not fake client-side unread flags. No private local storage. */
(() => {
  const countText=n=>n>99?'99+':String(n);
  function paintBadge(link,selector,n,label,cls){
    if(!link)return;
    link.setAttribute('aria-label',label);
    if(selector==='.pilot-unread-count'){link.title=label;link.classList.toggle('pilot-nav-unread',n>0);}
    let badge=link.querySelector(selector);
    if(n>0){
      if(!badge){badge=document.createElement('span');badge.className=cls;badge.setAttribute('aria-hidden','true');link.append(badge);}
      badge.textContent=countText(n);
    }else badge?.remove();
  }
  function filterDialogs(){
    const q=(document.querySelector('[data-chat-search]')?.value||'').trim().toLocaleLowerCase('ru');
    const only=document.querySelector('[data-unread-filter]')?.getAttribute('aria-pressed')==='true';
    let count=0;
    const rows=[...document.querySelectorAll('.pilot-dialog-row')];
    for(const row of rows){
      const name=row.querySelector('.pilot-dialog-copy strong')?.textContent.toLocaleLowerCase('ru')||'';
      row.hidden=!(name.includes(q)&&(!only||row.classList.contains('pilot-dialog-unread')));
      if(!row.hidden)count++;
    }
    const empty=document.querySelector('[data-no-dialogs]');
    if(empty)empty.hidden=count>0||rows.length===0;
  }
  document.addEventListener('DOMContentLoaded',()=>{
    const messages=document.querySelector('.pilot-main-nav>a[href="/dialogs"]');
    if(!messages)return;
    const tools=document.querySelector('[data-chat-tools]');
    if(tools){tools.hidden=false;tools.querySelector('[data-chat-search]').addEventListener('input',filterDialogs);
      const toggle=tools.querySelector('[data-unread-filter]');
      toggle.addEventListener('click',()=>{toggle.setAttribute('aria-pressed',String(toggle.getAttribute('aria-pressed')!=='true'));filterDialogs();});
    }
    const log=document.querySelector('[data-chat-log]');
    if(log)log.scrollTop=log.scrollHeight;
    let busy=false;
    const focused=()=>document.visibilityState==='visible'&&document.hasFocus();
    const nearBottom=()=>!log||log.scrollHeight-log.scrollTop-log.clientHeight<45;
    const refresh=async()=>{
      if(busy||!focused())return;
      busy=true;
      try{
        const list=document.querySelector('[data-dialog-rows]');
        if(list){
          const res=await fetch(location.pathname+location.search,{cache:'no-store',credentials:'same-origin'});
          if(res.ok&&!res.redirected&&focused()){
            const page=new DOMParser().parseFromString(await res.text(),'text/html');
            const bottom=nearBottom();
            const nextList=page.querySelector('[data-dialog-rows]');
            if(nextList&&nextList.innerHTML!==list.innerHTML){list.replaceChildren(...nextList.childNodes);filterDialogs();}
            const nextLog=page.querySelector('[data-chat-log]');
            const read=document.querySelector('[data-chat-read]'),nextRead=page.querySelector('[data-chat-read]');
            if(log&&nextLog&&log.innerHTML!==nextLog.innerHTML){
              const prior=log.scrollTop;log.replaceChildren(...nextLog.childNodes);log.scrollTop=bottom?log.scrollHeight:prior;
            }
            if(read&&nextRead&&read.innerHTML!==nextRead.innerHTML)read.replaceChildren(...nextRead.childNodes);
            // The through-id prevents marking messages that arrive between rendering and the POST.
            const mark=read?.querySelector('form');
            if(mark&&nearBottom()&&focused()){
              const result=await fetch(mark.action,{method:'POST',credentials:'same-origin',body:new URLSearchParams(new FormData(mark)),cache:'no-store'});
              if(result.ok){
                const updated=new DOMParser().parseFromString(await result.text(),'text/html');
                const latest=updated.querySelector('[data-chat-read]');
                if(latest)read.replaceChildren(...latest.childNodes);
                const refreshed=updated.querySelector('[data-dialog-rows]');
                if(refreshed){list.replaceChildren(...refreshed.childNodes);filterDialogs();}
              }
            }
          }
        }
        const res=await fetch('/communication/inbox-state',{cache:'no-store',credentials:'same-origin'});
        if(!res.ok||!res.headers.get('content-type')?.includes('application/json'))return;
        const state=await res.json();
        if(!Number.isInteger(state.messages)||!Number.isInteger(state.notifications))return;
        paintBadge(messages,'.pilot-unread-count',state.messages,state.messages?'Сообщения: '+state.messages+' непрочитанных':'Сообщения','pilot-unread-count');
        paintBadge(document.querySelector('.pilot-notification-link'),'.pilot-notification-count',state.notifications,'Уведомления: '+state.notifications,'pilot-notification-count');
      }catch(_err){/* Keep last server-confirmed state and the unsent composer. */}finally{busy=false;}
    };
    void refresh();
    window.addEventListener('focus',refresh);
    document.addEventListener('visibilitychange',refresh);
    log?.addEventListener('scroll',()=>{if(nearBottom()&&document.querySelector('[data-chat-read] form'))void refresh();},{passive:true});
    setInterval(refresh,12000);
  });
})();

(() => {
  document.addEventListener('DOMContentLoaded',()=>{
    const menu=document.querySelector('.pilot-notification-menu'), panel=menu?.querySelector('[data-notification-panel]');
    if(!menu||!panel)return;
    const summary=menu.querySelector('summary');
    let refreshing=false,submitting=false;
    const refresh=async()=>{
      if(refreshing||submitting||!menu.open||document.visibilityState!=='visible')return;
      refreshing=true;
      try{
        const res=await fetch('/communication/inbox-panel',{credentials:'same-origin',cache:'no-store'});
        if(!res.ok||res.redirected)return;
        const fragment=new DOMParser().parseFromString(await res.text(),'text/html').body;
        if(!fragment.querySelector('.pilot-notice-header'))return;
        if(menu.open&&!submitting&&panel.innerHTML!==fragment.innerHTML){const old=panel.scrollTop;const focus=panel.contains(document.activeElement);panel.replaceChildren(...fragment.childNodes);panel.scrollTop=old;if(focus)summary.focus({preventScroll:true});}
      }catch(_err){/* retain last server-confirmed panel */}finally{refreshing=false;}
    };
    menu.addEventListener('toggle',()=>{if(menu.open)void refresh();});
    panel.addEventListener('submit',async e=>{
      const form=e.target;
      if(!(form instanceof HTMLFormElement)||!form.action.startsWith(location.origin+'/notifications/'))return;
      e.preventDefault();
      if(submitting)return;submitting=true;
      const button=form.querySelector('button');if(button)button.disabled=true;
      try{
        const res=await fetch(form.action,{method:'POST',credentials:'same-origin',body:new URLSearchParams(new FormData(form)),cache:'no-store'});
        if(!res.ok)throw Error('not confirmed');
        const state=await fetch('/communication/inbox-state',{credentials:'same-origin',cache:'no-store'});
        if(state.ok&&state.headers.get('content-type')?.includes('application/json')){
          const {notifications:n}=await state.json();
          if(Number.isInteger(n)){summary.setAttribute('aria-label','Уведомления: '+n);const badge=summary.querySelector('.pilot-notification-count');
            if(n<=0)badge?.remove();else if(badge)badge.textContent=n>99?'99+':String(n);
          }
        }
      }catch(_err){if(button)button.disabled=false;const note=document.createElement('p');note.className='pilot-notice-empty';note.textContent='Не удалось подтвердить действие. Попробуй еще раз.';form.append(note);}
      finally{submitting=false;void refresh();}
    });
    setInterval(refresh,20000);
  });
})();
