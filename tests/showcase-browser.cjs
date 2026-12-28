/* Verify actual showcase pages for four distinct accounts and responsive widths. */
const assert=require('node:assert/strict');
const {chromium}=require('playwright');
const {spawn}=require('node:child_process');
const fs=require('node:fs');
const os=require('node:os');
const path=require('node:path');
const dir=fs.mkdtempSync(path.join(os.tmpdir(),'wkadre-showcase-'));
const server=spawn('python3',['-c',[
  'import os',
  'from server.showcase import create_showcase',
  'from server.app import make_server',
  'p=os.environ["WKADRE_DB"]',
  'pw=create_showcase(p)',
  's=make_server(port=0,db_path=p,closed_registration=True)',
  'print(str(s.server_port)+" "+pw,flush=True)',
  's.serve_forever()'
].join('\n')],{env:{...process.env,WKADRE_DB:path.join(dir,'showcase.sqlite3')},stdio:['ignore','pipe','inherit']});
async function main(){
 const connection=await new Promise((resolve,reject)=>{
  let state='';
  const timer=setTimeout(()=>reject(new Error('Showcase start failed')),10000);
  server.stdout.on('data',data=>{
    state+=data;
    const match=state.match(/^(\d+) ([\w-]+)\n/);
    if(match){clearTimeout(timer);resolve({base:'http://127.0.0.1:'+match[1],password:match[2]});}
  });
  server.once('exit',()=>{clearTimeout(timer);reject(new Error('Showcase exited'))});
 });
 const browser=await chromium.launch({executablePath:process.env.CHROMIUM_PATH||undefined,headless:true,args:['--no-sandbox']});
 try{
  const pages={};
  for(const role of ['photo','model','makeup','brand']){
   const context=await browser.newContext({viewport:{width:1280,height:850}});
   const p=await context.newPage();pages[role]=p;
   await p.goto(connection.base);
   const form=p.locator('form[action="/login"]');
   await form.locator('[name=username]').fill('demo_'+role);
   await form.locator('[name=password]').fill(connection.password);
   await form.getByRole('button',{name:'Войти',exact:true}).click();
   await p.waitForURL(connection.base+'/');
   assert.match(await p.locator('main').innerText(),/Твои люди/);
   const routes=['/','/catalog','/castings','/shoots','/calendar','/teams','/portfolio','/profile','/settings','/settings/security','/blocks','/plans','/app-install'];
   for(const width of [320,390,1280]){
    await p.setViewportSize({width,height:850});
    for(const route of routes){
     const result=await p.goto(connection.base+route);
     assert.equal(result.status(),200,role+' '+route);
     assert.ok(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),role+' '+route+' '+width+'px');
    }
   }
  }
  const {photo,model,makeup,brand}=pages;
  async function check(p,route,regex,width=390){
   await p.setViewportSize({width,height:850});
   const result=await p.goto(connection.base+route);
   assert.equal(result.status(),200,route);
   assert.match(await p.locator('main').innerText(),regex);
   assert.ok(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),route+' width '+width);
  }
  await check(photo,'/teams/1/budget',/Демо · Реквизит/);
  await check(brand,'/teams/2/budget',/Демо · Фото/);
  for(const p of [model,makeup])assert.equal((await p.goto(connection.base+'/teams/1/budget')).status(),404);
  await check(model,'/shoots/3/deliverables',/Условный комплект из 8 кадров/);
  assert.equal((await makeup.goto(connection.base+'/shoots/3/deliverables')).status(),404);
  await check(brand,'/castings/2',/Работа с откликами/);
  assert.match(await brand.locator('textarea[name=notes]').first().inputValue(),/Демо · Приватная заметка/);
  await model.goto(connection.base+'/castings/2');
  assert.equal(await model.locator('textarea[name=notes]').count(),0);
  await check(photo,'/collections/1',/Демо · Модель/);
  assert.equal((await model.goto(connection.base+'/collections/1')).status(),404);
  await check(photo,'/inspiration',/Демо/);
  await check(makeup,'/teams/1',/Демо · Согласовать палитру/);
  assert.doesNotMatch(await makeup.locator('main').innerText(),/Демо · Реквизит/);
  await check(photo,'/dialogs/1',/Демо · Привет/);
  console.log('PASS: full showcase, 4 roles, 156 responsive page checks, privacy, collections, budget, materials, candidate pipeline and visual portfolio');
 }finally{await browser.close();}
}
main().catch(e=>{console.error(e.message);process.exitCode=1;}).finally(()=>{server.kill();fs.rmSync(dir,{recursive:true,force:true});});
