/* Exercise the authentic local messaging UI, including real read receipts and phone layouts. */
const assert=require('node:assert/strict');
const {chromium}=require('playwright');
const {spawn}=require('node:child_process');
const fs=require('node:fs'),os=require('node:os'),path=require('node:path');
const dir=fs.mkdtempSync(path.join(os.tmpdir(),'wkadre-messenger-'));
const server=spawn('python3',['-c',[
'import os','from server.showcase import create_showcase','from server.app import make_server',
'p=os.environ["WKADRE_DB"]','pw=create_showcase(p)','s=make_server(port=0,db_path=p,closed_registration=True)',
'print(str(s.server_port)+" "+pw,flush=True)','s.serve_forever()'
].join('\n')],{env:{...process.env,WKADRE_DB:path.join(dir,'showcase.sqlite3')},stdio:['ignore','pipe','inherit']});
async function main(){
 const connection=await new Promise((resolve,reject)=>{
  let state='';const timer=setTimeout(()=>reject(new Error('Showcase start failed')),10000);
  server.stdout.on('data',data=>{state+=data;const m=state.match(/^(\d+) ([\w-]+)\n/);if(m){clearTimeout(timer);resolve({base:'http://127.0.0.1:'+m[1],password:m[2]});}});
  server.once('exit',()=>{clearTimeout(timer);reject(new Error('Showcase exited'))});
 });
 const browser=await chromium.launch({executablePath:process.env.CHROMIUM_PATH||undefined,headless:true,args:['--no-sandbox']});
 try{
  async function login(role,width){
   const context=await browser.newContext({viewport:{width,height:800}});
   const p=await context.newPage();await p.goto(connection.base);
   const form=p.locator('form[action="/login"]');await form.locator('[name=username]').fill('demo_'+role);
   await form.locator('[name=password]').fill(connection.password);await form.getByRole('button',{name:'Войти',exact:true}).click();
   await p.waitForURL(connection.base+'/');return p;
  }
  const photo=await login('photo',1280),model=await login('model',390);
  await photo.bringToFront();await photo.goto(connection.base+'/dialogs');
  assert.equal(await photo.locator('.pilot-dialog-row').count(),3);
  assert.equal(await photo.locator('.pilot-dialog-placeholder').isVisible(),true);
  await photo.locator('[data-chat-search]').fill('Модель');
  assert.equal(await photo.locator('.pilot-dialog-row:visible').count(),1);
  await photo.locator('[data-chat-search]').fill('');
  await photo.locator('[data-unread-filter]').click();assert.ok(await photo.locator('.pilot-dialog-row:visible').count()>=1);
  await photo.locator('[data-unread-filter]').click();
  await photo.locator('.pilot-dialog-row[href="/dialogs/1"]').click();
  await photo.locator('textarea[name=body]').fill('Новая тестовая реплика '+'длиннаястрока'.repeat(35));
  await photo.locator('.pilot-thread-composer button').click();
  await photo.waitForURL(connection.base+'/dialogs/1');
  assert.ok(await photo.locator('.pilot-message-receipt[aria-label="Отправлено"]').count());
  await model.bringToFront();await model.goto(connection.base+'/dialogs');
  assert.ok(await model.locator('.pilot-main-nav>a[href="/dialogs"] .pilot-unread-count').count());
  await model.locator('.pilot-dialog-row[href="/dialogs/1"]').click();
  assert.equal(await model.locator('.pilot-messenger-active>.pilot-dialog-list').isVisible(),false);
  assert.equal(await model.locator('.pilot-dialog-back').isVisible(),true);
  assert.ok(await model.locator('.pilot-thread-log').innerText().then(s=>s.includes('Новая тестовая реплика')));
  await model.waitForFunction(()=>!document.querySelector('[data-chat-read] form'),{},{timeout:20000});
  assert.ok(await model.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1));
  await model.locator('.pilot-dialog-back').click();await model.waitForURL(connection.base+'/dialogs');
  await photo.bringToFront();await photo.reload();
  await photo.waitForFunction(()=>document.querySelector('.pilot-own-message:last-child .pilot-message-receipt')?.getAttribute('aria-label')==='Прочитано');
  for(const width of [320,375,430,560,561,768,801,1024,1440]){
   await photo.setViewportSize({width,height:800});
   assert.ok(await photo.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),'width '+width);
   assert.ok(await photo.evaluate(()=>[...document.querySelectorAll('.pilot-main-nav>a>.pilot-nav-label')].every(e=>{if(!e.getClientRects().length)return true;const r=document.createRange();r.selectNodeContents(e);return r.getClientRects().length===1;})),'nav wraps width '+width);
  }
  console.log('PASS: list, filter, two accounts, send, automatic read receipt, return back, long unbroken text and nine viewport widths');
 }finally{await browser.close();}
}
main().catch(e=>{console.error(e);process.exitCode=1;}).finally(()=>{server.kill();fs.rmSync(dir,{recursive:true,force:true});});
