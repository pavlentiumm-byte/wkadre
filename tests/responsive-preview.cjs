/* Run against the generated static preview, across viewport widths and all roles/routes.
   CHROMIUM_PATH=/path/to/chromium node tests/responsive-preview.cjs /path/to/preview.html */
const assert=require('node:assert/strict');
const {chromium}=require('playwright');
const {pathToFileURL}=require('node:url');
const path=require('node:path');
(async()=>{
 const browser=await chromium.launch({executablePath:process.env.CHROMIUM_PATH||undefined,headless:true,args:['--no-sandbox']});
 try{
  const p=await browser.newPage({viewport:{width:1440,height:850}});
  const failures=[];const errors=[];
  p.on('pageerror',e=>errors.push(e.message));
  await p.goto(pathToFileURL(path.resolve(process.argv[2])).href);
  const routes=await p.evaluate(()=>Object.entries(JSON.parse(document.getElementById('pv-data').textContent).roles).flatMap(([role,r])=>Object.keys(r.pages).map(route=>({role,route}))));
  let count=0;
  for(const width of [320,375,390,430,560,561,768,800,801,1024,1440]){
   await p.setViewportSize({width,height:800});
   await p.goto(pathToFileURL(path.resolve(process.argv[2])).href);
   console.log("checking",width);
   for(const {role,route} of routes){
    await p.evaluate(({role,route})=>location.hash='#'+role+'|'+encodeURIComponent(route),{role,route});
    try{await p.waitForFunction(({role,route})=>document.querySelector('#pv-role').value===role&&document.querySelector('#pv-page').value===route,{role,route},{timeout:2500});}
    catch(e){console.log('Route problem',width,role,route,await p.evaluate(()=>[location.hash,document.querySelector('#pv-role')?.value,document.querySelector('#pv-page')?.value]),errors);throw e;}
    const result=await p.evaluate(()=>{
     const bad=[];
     if(document.documentElement.scrollWidth>innerWidth+1)bad.push('document overflow '+document.documentElement.scrollWidth);
     for(const label of document.querySelectorAll('.pilot-main-nav>a>.pilot-nav-label')){
      if(!label.getClientRects().length)continue;
      const range=document.createRange();range.selectNodeContents(label);const rects=[...range.getClientRects()];
      if(rects.length!==1)bad.push('wrapped label '+label.textContent);
      const bounds=label.closest('a').getBoundingClientRect();
      if(rects.some(r=>r.left<bounds.left-1||r.right>bounds.right+1))bad.push('label outside '+label.textContent);
     }
     for(const e of document.querySelectorAll('main input:not([type=hidden]),main select,main textarea,main .pilot-message,main .primary,main .pilot-secondary,main .pilot-panel,main .pilot-dialog-row')){
      if(!e.getClientRects().length)continue;
      const r=e.getBoundingClientRect();if(r.width&& (r.left < -1 || r.right>innerWidth+1))bad.push(e.tagName+' '+String(e.className).slice(0,40)+' '+Math.round(r.right));
     }
     if(innerWidth<=560&&document.querySelector('.pilot-messenger-active>.pilot-dialog-list')?.getClientRects().length)bad.push('mobile chat list not hidden');
     if(innerWidth<=560&&document.querySelector('.pilot-messenger-list>.pilot-dialog-placeholder')?.getClientRects().length)bad.push('mobile chat placeholder not hidden');
     return [...new Set(bad)];
    });
    if(result.length)failures.push({width,role,route,result});
    count++;
   }
  }
  console.log('Checked',count,'rendered pages,',routes.length,'routes across 11 viewport widths');
  if(failures.length)console.log(JSON.stringify(failures.slice(0,40),null,2));
  if(errors.length)console.log('Page errors:',[...new Set(errors)].slice(0,20));
  assert.equal(failures.length,0,'layout failures');assert.equal(errors.length,0,'page errors');
 }finally{await browser.close();}
})().catch(err=>{console.error(err);process.exitCode=1;});
