/* Run on Linux or macOS with Playwright and Chromium installed. Uses isolated synthetic accounts. */
const assert = require('node:assert/strict');
const { chromium } = require('playwright');
const { spawn } = require('node:child_process');
const os = require('node:os');
const fs = require('node:fs');
const path = require('node:path');
const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'wkadre-pilot-'));
const server = spawn('python3', ['-m', 'server.app', '--port', '0'], {
  env: {...process.env, WKADRE_DB: path.join(dir,'test.sqlite3')}, stdio: ['ignore','pipe','inherit'],
});
const serverUrl = new Promise((resolve,reject) => {
  const timer = setTimeout(()=>reject(new Error('Server did not start')),10000);
  server.stdout.on('data',data=>{
    const found = String(data).match(/http:\/\/127\.0\.0\.1:(\d+)\//);
    if(found){clearTimeout(timer);resolve(found[0]);}
  });
  server.once('exit',code=>{clearTimeout(timer);reject(new Error('Server exited: '+code))});
});
async function run(){
 const base=await serverUrl;
 const browser=await chromium.launch({executablePath:process.env.CHROMIUM_PATH||undefined,headless:true,args:['--no-sandbox']});
 try{
  const makePage=async(viewport)=>{const context=await browser.newContext({viewport}); const p=await context.newPage();return p};
  const a=await makePage({width:1280,height:850}), b=await makePage({width:390,height:844}), c=await makePage({width:320,height:760});
  async function register(p,username,name,role){
   await p.goto(base);
   const form=p.locator('form[action="/register"]');
   await form.locator('[name=username]').fill(username);
   await form.locator('[name=name]').fill(name);
   await form.locator('[name=role]').selectOption(role);
   await form.locator('[name=password]').fill('synthetic!pass789');
   await form.getByRole('button',{name:'Создать аккаунт'}).click();
   await p.waitForURL('**/profile');
  }
  await register(a,'testalice','Test Alice','Фотограф');
  await register(b,'testbob','Test Bob','Модель');
  await register(c,'outsider','Outsider','Стилист');
  await b.locator('[name=city]').fill('Санкт-Петербург');
  await b.locator('[name=specialties]').fill('Fashion, портрет');
  await b.locator('[name=rate]').fill('3000');
  await b.locator('[name=tfp]').check();
  await b.locator('form[action="/profile"]').getByRole('button',{name:'Сохранить',exact:true}).click();
  const details=b.locator('form[action="/profile/details"]');
  await details.locator('[name=detail_height]').fill('176');
  await details.getByRole('button',{name:'Сохранить',exact:true}).click();
  await a.goto(base);
  await a.locator('[name=role]').selectOption('Модель');
  await a.getByRole('button',{name:'Найти'}).click();
  await a.getByRole('link',{name:'Test Bob',exact:true}).click();
  assert.match(await a.locator('main').innerText(),/3000 ₽\/час/);
  await a.getByRole('button',{name:'В избранное'}).click();
  await a.goto(new URL('/favorites',base).href);
  assert.match(await a.locator('main').innerText(),/Test Bob/);
  await a.getByRole('link',{name:'Test Bob',exact:true}).click();
  await a.getByRole('link',{name:'Предложить съемку'}).click();
  const values={title:'Synthetic fashion shoot',concept:'<script>window.injected=true</script> synthetic only',date:'2027-01-15',time:'12:00',city:'Test city',location:'Synthetic Studio',role:'Модель',duration:'90',requirements:'5 photos'};
  for(const [name,value] of Object.entries(values))await a.locator('[name='+name+']').fill(value);
  await a.locator('[name=format]').selectOption('tfp');
  await a.getByRole('button',{name:'Отправить предложение'}).click();
  await a.waitForURL('**/shoots/1');
  const shoot=a.url();
  assert.match(await a.locator('main').innerText(),/На согласовании/);
  assert.equal(await a.getByRole('button',{name:'Принять',exact:true}).count(),0);
  assert.equal(await a.evaluate(()=>window.injected),undefined);
  // Organizer cannot accept on behalf of recipient even by forging a POST.
  const aCsrf=await a.locator('[name=csrf]').first().inputValue();
  const direct=await a.request.post(shoot+'/transition',{form:{csrf:aCsrf,revision:'1',action:'accept'}});
  assert.equal(direct.status(),403);
  const cRead=await c.goto(shoot);
  assert.equal(cRead.status(),404);
  const cCsrf=await c.locator('[name=csrf]').first().inputValue();
  const outsiderWrite=await c.request.post(shoot+'/message',{form:{csrf:cCsrf,body:'forged outsider'}});
  assert.equal(outsiderWrite.status(),404);
  const csrfFailure=await a.request.post(shoot+'/message',{form:{csrf:'invalid',body:'forged consent'}});
  assert.equal(csrfFailure.status(),403);
  await b.goto(new URL('/shoots',base).href);
  await b.getByRole('link',{name:'Synthetic fashion shoot'}).click();
  assert.match(await b.locator('main').innerText(),/Synthetic Studio/);
  await b.getByRole('button',{name:'Принять',exact:true}).click();
  await b.waitForURL('**/shoots/1');
  await a.reload();
  assert.match(await a.locator('main').innerText(),/Подтверждена/);
  await a.goto(new URL('/calendar',base).href);
  assert.match(await a.locator('main').innerText(),/Synthetic fashion shoot/);
  await b.goto(new URL('/calendar',base).href);
  assert.match(await b.locator('main').innerText(),/Synthetic fashion shoot/);
  await a.goto(shoot);await a.getByRole('link',{name:'Изменить условия'}).click();
  await a.locator('[name=time]').fill('13:00');
  await a.getByRole('button',{name:'Сохранить условия'}).click();
  assert.match(await a.locator('main').innerText(),/На согласовании/);
  await b.goto(new URL('/calendar',base).href);
  assert.doesNotMatch(await b.locator('main').innerText(),/Synthetic fashion shoot/);
  await b.goto(shoot);
  const bCsrf=await b.locator('[name=csrf]').first().inputValue();
  const stale=await b.request.post(shoot+'/transition',{form:{csrf:bCsrf,revision:'1',action:'accept'}});
  assert.equal(stale.status(),409);
  await b.getByRole('button',{name:'Принять',exact:true}).click();
  await b.locator('[name=body]').fill('5 photos in 7 days');
  await b.getByRole('button',{name:'Отправить сообщение'}).click();
  await a.goto(shoot);
  assert.match(await a.locator('main').innerText(),/5 photos in 7 days/);
  await a.getByRole('button',{name:'Завершить съемку'}).click();
  await b.reload();
  assert.match(await b.locator('main').innerText(),/Завершена/);
  // Log out and back in from an independent browser context and confirm persisted state.
  await b.getByRole('button',{name:'Выйти'}).click();
  const unauth=await b.goto(shoot);assert.equal(unauth.status(),401);
  await b.goto(new URL('/login',base).href);
  const login=b.locator('form[action="/login"]');
  await login.locator('[name=username]').fill('testbob');
  await login.locator('[name=password]').fill('synthetic!pass789');
  await login.getByRole('button',{name:'Войти'}).click();
  await b.goto(shoot);
  assert.match(await b.locator('main').innerText(),/Завершена/);
  assert.match(await b.locator('main').innerText(),/5 photos in 7 days/);
  assert.ok(await b.evaluate(()=>document.documentElement.scrollWidth<=window.innerWidth),'mobile layout overflow');
  // Original static demo remains accessible and loads its JS.
  await c.goto(new URL('/demo/',base).href);
  await c.locator('#content').waitFor();
  await c.waitForFunction(()=>document.querySelector('#content').children.length>0);
  console.log('PASS: three isolated sessions, profile/filter/favorite, invitation, permissions, CSRF, revision, calendar, chat, persistence, mobile, unchanged demo');
 } finally {await browser.close();}
}
run().catch(e=>{console.error(e);process.exitCode=1;}).finally(()=>{server.kill();fs.rmSync(dir,{recursive:true,force:true});});
