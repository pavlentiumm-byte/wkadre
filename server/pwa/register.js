/* Registration has no account information, storage, or background sync. */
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
