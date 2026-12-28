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
    const disclosures=[...document.querySelectorAll('.pilot-account-menu,.pilot-more')];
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
