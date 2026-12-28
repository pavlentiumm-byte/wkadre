/* Real local server: opening a bell never navigates; read actions are owner-scoped. */
const assert=require('node:assert/strict');
const {chromium}=require('playwright');
const {spawn}=require('node:child_process');
const fs=require('node:fs'),os=require('node:os'),path=require('node:path');
const dir=fs.mkdtempSync(path.join(os.tmpdir(),'wkadre-notices-'));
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
  const p=await browser.newPage({viewport:{width:1366,height:850}});
  await p.goto(connection.base);
  const login=p.locator('form[action="/login"]');await login.locator('[name=username]').fill('demo_photo');await login.locator('[name=password]').fill(connection.password);await login.getByRole('button',{name:'Войти',exact:true}).click();
  await p.waitForURL(connection.base+'/');
  const bell=p.locator('.pilot-notification-menu>summary'),popup=p.locator('[data-notification-panel]');
  const state=async()=>await (await p.request.get(connection.base+'/communication/inbox-state')).json();
  const prior=await state();assert.ok(prior.notifications>0);
  for(const [w,h] of [[1366,850],[844,390],[390,844],[320,640]]){
   await p.setViewportSize({width:w,height:h});
   await bell.click();await popup.locator('.pilot-notice-header').waitFor();
   assert.equal(new URL(p.url()).pathname,'/');
   assert.equal((await state()).notifications,prior.notifications);
   const rect=await popup.boundingBox();assert.ok(rect.x>=0&&rect.x+rect.width<=w+1&&rect.y+rect.height<=h+1,'popup bounds');
   await p.keyboard.press('Escape');assert.equal(await popup.isVisible(),false);
  }
  await bell.click();
  const one=popup.locator('form[action$="/read"]').first();
  await one.locator('button').click();await p.waitForFunction((n)=>Number(document.querySelector('.pilot-notification-count')?.textContent||0)<n,prior.notifications, {timeout:10000});
  const after=await state();assert.equal(after.notifications,prior.notifications-1);assert.equal(new URL(p.url()).pathname,'/');
  await popup.locator('form[action="/notifications/read-all"] button').click();
  await p.waitForFunction(()=>document.querySelector('.pilot-notification-link')?.getAttribute('aria-label')==='Уведомления: 0',{}, {timeout:10000});
  const final=await state();assert.equal(final.notifications,0);assert.equal(final.messages,prior.messages);
  assert.equal(new URL(p.url()).pathname,'/');
  await p.keyboard.press('Escape');await bell.click();await popup.locator('.pilot-notice-header').waitFor();
  assert.equal(await popup.locator('.pilot-notice-new').count(),0);
  console.log('PASS: bell repeatedly opens without routing, four sizes, one/all mark, count update, unread messages independent, history preserved');
 }finally{await browser.close();}
}
main().catch(e=>{console.error(e);process.exitCode=1;}).finally(()=>{server.kill();fs.rmSync(dir,{recursive:true,force:true});});
