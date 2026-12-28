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
  await a.goto(new URL('/catalog',base).href);
  await a.locator('[name=role]').selectOption('Модель');
  await a.getByRole('button',{name:'Найти'}).click();
  // Explicit saved filter and private candidate collection reuse the actual catalog.
  await a.locator('.pilot-save-search summary').click();
  await a.locator('form[action="/saved-searches"] [name=title]').fill('Model search test');
  await a.getByRole('button',{name:'Сохранить поиск',exact:true}).click();
  await a.waitForURL('**/saved-searches');
  await a.getByRole('link',{name:'Открыть поиск',exact:true}).click();
  await a.waitForURL('**/catalog?*');
  assert.equal(await a.locator('[name=role]').inputValue(),'Модель');
  await a.locator('.pilot-person').filter({has:a.getByRole('link',{name:'Test Bob',exact:true})}).getByRole('link',{name:'В подборку'}).click();
  await a.locator('form[action="/people/2/collection"] [name=title]').fill('Synthetic collection');
  await a.getByRole('button',{name:'Создать и добавить'}).click();
  await a.waitForURL('**/collections/1');
  assert.match(await a.locator('main').innerText(),/Test Bob/);
  const privateCollection=await b.goto(a.url());
  assert.equal(privateCollection.status(),404);
  await a.goto(new URL('/saved-searches/1',base).href);
  await a.getByRole('link',{name:'Test Bob',exact:true}).click();
  assert.match(await a.locator('main').innerText(),/3000 ₽\/час/);
  await a.getByRole('button',{name:'В избранное'}).click();
  await a.goto(new URL('/favorites',base).href);
  assert.match(await a.locator('main').innerText(),/Test Bob/);
  await a.getByRole('link',{name:'Test Bob',exact:true}).click();
  await a.getByRole('link',{name:'Предложить съемку'}).click();
  const values={title:'Synthetic fashion shoot',concept:'<script>window.injected=true</script> synthetic only',date:new Date(Date.now()+20*86400000).toISOString().slice(0,10),time:'12:00',city:'Test city',location:'Synthetic Studio',role:'Модель',duration:'90',requirements:'5 photos'};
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
  // Paid services, image uploads and the public-in-pilot profile.
  await b.goto(new URL('/services',base).href);
  const service=b.locator('form[action="/services"]');
  await service.locator('[name=title]').fill('Studio portrait service');
  await service.locator('[name=price]').fill('3500');
  await service.locator('[name=duration]').fill('60');
  await service.getByRole('button',{name:'Добавить',exact:true}).click();
  await b.goto(new URL('/portfolio',base).href);
  const newSeries=b.locator('form[action="/portfolio"]');
  await newSeries.locator('[name=title]').fill('Synthetic editorial series');
  await newSeries.locator('[name=kind]').selectOption('editorial');
  await newSeries.getByRole('button',{name:'Создать серию'}).click();
  await b.waitForURL('**/portfolio/1');
  const generated=path.join(dir,'synthetic.png');
  const imageFixture=require('node:child_process').spawnSync('python3',['-c','from PIL import Image,ImageDraw; im=Image.new("RGB",(640,800),"#d8d1c5"); d=ImageDraw.Draw(im); d.ellipse((140,75,500,435),fill="#68635c"); d.rectangle((100,450,540,799),fill="#252525"); im.save(__import__("sys").argv[1])',generated]);
  assert.equal(imageFixture.status,0);
  await b.locator('input[name=photo]').setInputFiles(generated);
  await b.locator('form[action="/portfolio/1/upload"] [name=caption]').fill('Geometric test frame');
  await b.getByRole('button',{name:'Загрузить'}).click();
  await b.getByRole('button',{name:'Сделать обложкой'}).click();
  await b.waitForURL('**/portfolio');
  assert.match(await b.locator('main').innerText(),/Выбрано конкретное фото/);
  await a.goto(new URL('/people/2',base).href);
  assert.match(await a.locator('main').innerText(),/Studio portrait service/);
  assert.match(await a.locator('main').innerText(),/Synthetic editorial series/);
  await a.locator('img[src="/portfolio/images/1"]').first().waitFor({state:'visible'});
  assert.ok(await a.locator('img[src="/portfolio/images/1"]').first().evaluate(img=>img.complete&&img.naturalWidth>0));
  const shotDir=process.env.WKADRE_TEST_SHOTS;
  if(shotDir){fs.mkdirSync(shotDir,{recursive:true});await a.screenshot({path:path.join(shotDir,'desktop-profile.png'),fullPage:true});}
  // Casting -> applicant -> actual invitation, not a simulated accept.
  await a.goto(new URL('/castings/new',base).href);
  await a.locator('[name=template]').selectOption('catalog');
  await a.getByRole('button',{name:'Выбрать шаблон'}).click();
  assert.equal(await a.locator('[name=title]').inputValue(),'Каталожная съемка');
  assert.equal(await a.locator('[name=date]').inputValue(),'');
  assert.equal(await a.locator('[name=price_unit]').inputValue(),'shift');
  await a.locator('[name=template]').selectOption('');
  await a.getByRole('button',{name:'Выбрать шаблон'}).click();
  assert.equal(await a.locator('[name=title]').inputValue(),'');

  const future=new Date(Date.now()+10*86400000).toISOString().slice(0,10);
  const deadline=new Date(Date.now()+5*86400000).toISOString().slice(0,10);
  const castValues={title:'Synthetic casting',concept:'Studio editorial',date:future,time:'12:00',city:'Test city',location:'Synthetic Studio',duration:'60',deadline,count_1:'1'};
  for(const [name,value] of Object.entries(castValues))await a.locator('[name='+name+']').fill(value);
  await a.locator('[name=role_1]').selectOption('Модель');
  await a.getByRole('button',{name:'Опубликовать кастинг'}).click();
  await a.waitForURL('**/castings/1');
  const castingUrl=a.url();
  await b.goto(castingUrl);
  await b.locator('[name=note]').fill('Synthetic applicant note');
  await b.getByRole('button',{name:'Отправить отклик'}).click();
  await c.goto(castingUrl);
  assert.doesNotMatch(await c.locator('main').innerText(),/Synthetic applicant note/);
  await c.locator('[name=role]').selectOption('Модель');
  await c.locator('[name=note]').fill('Another synthetic candidate');
  await c.getByRole('button',{name:'Отправить отклик'}).click();
  await a.reload();
  const assessment=a.locator('form[action="/castings/1/applications/1/review"]');
  await assessment.locator('[name=stage]').selectOption('shortlist');
  await assessment.locator('[name=notes]').fill('Private synthetic shortlist note');
  await assessment.getByRole('button',{name:'Сохранить пометку'}).click();
  await b.reload();
  assert.doesNotMatch(await b.locator('main').innerText(),/Private synthetic shortlist note/);
  await a.getByRole('link',{name:'Сравнить кандидатов'}).click();
  await a.locator('[name=candidate_1]').selectOption('1');
  await a.locator('[name=candidate_2]').selectOption('2');
  await a.getByRole('button',{name:'Сравнить'}).click();
  assert.match(await a.locator('.pilot-compare-grid').innerText(),/Test Bob/);
  assert.match(await a.locator('.pilot-compare-grid').innerText(),/Outsider/);
  assert.doesNotMatch(await a.locator('.pilot-compare-grid').innerText(),/Private synthetic shortlist note/);
  await a.getByRole('link',{name:'Вернуться к откликам'}).click();
  await a.getByRole('link',{name:'Создать копию кастинга'}).click();
  assert.match(await a.locator('[name=title]').inputValue(),/Копия/);
  assert.equal(await a.locator('[name=date]').inputValue(),'');
  await a.goto(castingUrl);
  await a.locator('form[action="/castings/1/applications/1/invite"]').getByRole('button',{name:'Предложить съемку',exact:true}).click();
  await a.waitForURL('**/shoots/2');
  await b.goto(a.url());
  await b.getByRole('button',{name:'Принять',exact:true}).click();
  assert.match(await b.locator('main').innerText(),/Подтверждена/);
  // Private team with independent consent and linked shoot. Outsider cannot read private contract.
  await a.goto(new URL('/teams/new',base).href);
  await a.locator('[name=title]').fill('Synthetic team workspace');
  await a.locator('[name=brief]').fill('Shared creative brief');
  await a.locator('[name=shoot]').selectOption('2');
  await a.getByRole('button',{name:'Создать проект'}).click();
  await a.waitForURL('**/teams/1');
  const teamUrl=a.url();
  assert.equal((await b.goto(teamUrl)).status(),404);
  const invite=a.locator('form[action="/teams/1/invite"]');
  await invite.locator('[name=person]').selectOption('2');
  await invite.locator('[name=role]').selectOption('Модель');
  await invite.getByRole('button',{name:'Пригласить',exact:true}).click();
  await b.goto(teamUrl);
  assert.doesNotMatch(await b.locator('main').innerText(),/Shared creative brief/);
  await b.getByRole('button',{name:'Принять приглашение'}).click();
  assert.match(await b.locator('main').innerText(),/Shared creative brief/);
  await a.reload();
  const task=a.locator('form[action="/teams/1/tasks"]');
  await task.locator('[name=title]').fill('Bring prop');
  await task.locator('[name=assignee]').selectOption('2');
  await task.getByRole('button',{name:'Добавить задачу'}).click();
  await b.reload();
  await b.getByRole('button',{name:'Выполнено',exact:true}).click();
  await a.reload();
  assert.match(await a.locator('main').innerText(),/Готово/);
  const ref=b.locator('form[action="/teams/1/references"]');
  await ref.locator('[name=title]').fill('Reference example');
  await ref.locator('[name=url]').fill('https://example.com/ref');
  await ref.getByRole('button',{name:'Добавить референс'}).click();
  await a.reload();
  assert.equal(await a.getByRole('link',{name:'Reference example',exact:true}).getAttribute('href'),'https://example.com/ref');
  await b.locator('form[action="/teams/1/message"] [name=body]').fill('Prop confirmed');
  await b.getByRole('button',{name:'Отправить сообщение'}).click();
  await a.reload();
  assert.match(await a.locator('main').innerText(),/Prop confirmed/);
  assert.equal((await c.goto(teamUrl)).status(),404);
  if(shotDir){await a.screenshot({path:path.join(shotDir,'desktop-team.png'),fullPage:true});await b.screenshot({path:path.join(shotDir,'mobile-team.png'),fullPage:true});}
  for(const p of [a,b,c]) {
    for(const route of ['/','/catalog','/castings','/teams','/dialogs','/notifications','/profile']) {
      const result=await p.goto(new URL(route,base).href);
      assert.equal(result.status(),200);
      assert.equal(await p.getByRole('heading',{level:1}).count(),1,`single H1 on ${route}`);
      assert.ok(await p.evaluate(()=>document.documentElement.scrollWidth<=window.innerWidth),`horizontal page overflow on ${route} at ${p.viewportSize().width}`);
    }
  }
  if(shotDir){
    await a.goto(base);await a.screenshot({path:path.join(shotDir,'desktop-home.png'),fullPage:true});
    await b.goto(base);await b.screenshot({path:path.join(shotDir,'mobile-home.png'),fullPage:true});
    await b.goto(new URL('/catalog',base).href);await b.screenshot({path:path.join(shotDir,'mobile-catalog.png'),fullPage:true});
  }
  for(const palette of ['sage','sand','slate']) for(const theme of ['light','dark']){
    await b.goto(new URL('/profile',base).href);
    const appearance=b.locator('form[action="/settings/appearance"]');
    await appearance.locator('[name=palette]').selectOption(palette);
    await appearance.locator('[name=theme]').selectOption(theme);
    await appearance.getByRole('button',{name:'Сохранить оформление'}).click();
    await b.goto(base);
    assert.equal(await b.locator('html').getAttribute('data-palette'),palette);
    assert.equal(await b.locator('html').getAttribute('data-theme'),theme);
    assert.ok(await b.evaluate(()=>document.documentElement.scrollWidth<=window.innerWidth));
    if(shotDir&&palette==='sage'&&theme==='dark')await b.screenshot({path:path.join(shotDir,'mobile-home-dark.png'),fullPage:true});
  }
  // Appearance is account-specific; another session does not inherit it.
  await a.goto(base);assert.equal(await a.locator('html').getAttribute('data-theme'),'light');
  await a.keyboard.press('Tab');
  assert.equal(await a.evaluate(()=>document.activeElement?.getAttribute('href')),'#main-content');
  await a.keyboard.press('Enter');
  assert.equal(await a.evaluate(()=>document.activeElement?.id),'main-content');
  const coverImages=await a.locator('.pilot-hero-images img').evaluateAll(images=>images.every(im=>im.complete&&im.naturalWidth>0));
  assert.ok(coverImages,'original hero illustrations load');
  // Security forms work on a small mobile display, recovery code is single-use.
  await b.goto(new URL('/settings/security',base).href);
  assert.ok(await b.evaluate(()=>document.documentElement.scrollWidth<=window.innerWidth));
  const recovery=b.locator('form[action="/settings/recovery"]');
  await recovery.locator('[name=current_password]').fill('synthetic!pass789');
  await recovery.getByRole('button',{name:'Создать новый код'}).click();
  const code=await b.locator('.recovery-code').innerText();
  assert.match(code,/^[A-Za-z0-9_-]{43}$/);
  assert.ok(await b.evaluate(()=>document.documentElement.scrollWidth<=window.innerWidth));
  await b.getByRole('button',{name:'Выйти',exact:true}).click();
  await b.getByRole('link',{name:'Забыл пароль?'}).click();
  await b.locator('[name=username]').fill('testbob');
  await b.locator('[name=code]').fill(code);
  await b.locator('[name=new_password]').fill('new-synthetic!pass789');
  await b.locator('[name=repeat_password]').fill('new-synthetic!pass789');
  await b.getByRole('button',{name:'Восстановить пароль'}).click();
  assert.match(await b.locator('main').innerText(),/Код использован/);
  await b.goto(new URL('/login',base).href);
  const recoveryLogin=b.locator('form[action="/login"]');
  await recoveryLogin.locator('[name=username]').fill('testbob');
  await recoveryLogin.locator('[name=password]').fill('new-synthetic!pass789');
  await recoveryLogin.getByRole('button',{name:'Войти'}).click();
  await b.waitForURL(base);
  await b.goto(new URL('/profile',base).href); assert.equal(await b.locator('form[action="/profile"] [name=name]').inputValue(),'Test Bob');
  // Availability search uses explicitly offered hours, not other users' private calendars.
  const offerDay=new Date(Date.now()+14*86400000).toISOString().slice(0,10);
  await b.goto(new URL('/calendar#availability',base).href);
  const slot=b.locator('form[action="/availability"]');
  await slot.locator('[name=day]').fill(offerDay);
  await slot.locator('[name=clock]').fill('10:00');
  await slot.locator('[name=duration]').fill('180');
  await slot.getByRole('button',{name:'Добавить интервал'}).click();
  assert.match(await b.locator('#availability').innerText(),/В поиске доступности/);
  await c.goto(new URL('/calendar',base).href);
  assert.doesNotMatch(await c.locator('#availability').innerText(),/В поиске доступности/);
  assert.ok(await c.evaluate(()=>document.documentElement.scrollWidth<=window.innerWidth),'320px calendar width');
  await a.goto(new URL('/catalog',base).href);
  await a.locator('[name=available_date]').fill(offerDay);
  await a.locator('[name=available_time]').fill('10:30');
  await a.locator('[name=available_duration]').fill('60');
  await a.locator('[name=sort]').selectOption('recommended');
  await a.getByRole('button',{name:'Найти'}).click();
  assert.equal(await a.getByRole('link',{name:'Test Bob',exact:true}).count(),1);
  assert.equal(await a.getByRole('link',{name:'Outsider',exact:true}).count(),0);
  assert.match(await a.locator('main').innerText(),/Есть свободное время по запросу/);
  await a.locator('[name=available_time]').fill('16:00');
  await a.getByRole('button',{name:'Найти'}).click();
  assert.equal(await a.getByRole('link',{name:'Test Bob',exact:true}).count(),0);
  // A review is only published after both direct participants confirm a past shoot.
  const pastDay=new Date(Date.now()-3*86400000).toISOString().slice(0,10);
  await a.goto(new URL('/people/2/invite',base).href);
  for(const [name,value] of Object.entries({...values,title:'Private review test shoot',date:pastDay,location:'Private review location'})) await a.locator('[name='+name+']').fill(value);
  await a.locator('[name=format]').selectOption('tfp');
  await a.getByRole('button',{name:'Отправить предложение'}).click();
  await a.waitForURL('**/shoots/3');
  const reviewShoot=a.url();
  await b.goto(reviewShoot);
  await b.getByRole('button',{name:'Принять',exact:true}).click();
  await a.reload();
  await a.getByRole('button',{name:'Завершить съемку',exact:true}).click();
  assert.equal(await a.getByRole('button',{name:'Опубликовать отзыв'}).count(),0);
  // The actual handoff is independent of reviews and follows the completed shoot.
  await a.getByRole('link',{name:'Открыть передачу результатов'}).click();
  const handoff=a.url();
  const form=a.locator('form[action="/shoots/3/deliverables"]').filter({has:a.getByRole('button',{name:'Передать результат',exact:true})});
  await form.locator('[name=note]').fill('Synthetic handoff - gallery only');
  await form.locator('[name=url]').fill('https://example.com/synthetic-album');
  await form.locator('[name=confirm]').check();
  await form.getByRole('button',{name:'Передать результат',exact:true}).click();
  assert.match(await a.locator('main').innerText(),/Передано, ждет отметки получения/);
  const externalPrivate=await c.goto(handoff);
  assert.equal(externalPrivate.status(),404);
  await b.goto(handoff);
  assert.match(await b.locator('main').innerText(),/Synthetic handoff - gallery only/);
  const receipt=b.locator('form[action="/shoots/3/deliverables"]').filter({has:b.getByRole('button',{name:'Отметить получение',exact:true})});
  await receipt.locator('[name=confirm]').check();
  await receipt.getByRole('button',{name:'Отметить получение',exact:true}).click();
  assert.match(await b.locator('main').innerText(),/Получение отмечено/);
  await a.goto(reviewShoot);
  await b.goto(reviewShoot);
  await b.reload();
  const confirmCompletion=b.locator('form[action="/shoots/3/attest"]').first();
  await confirmCompletion.locator('[name=confirm]').check();
  await confirmCompletion.getByRole('button',{name:'Подтвердить завершение'}).click();
  await a.reload();
  const reviewForm=a.locator('form[action="/shoots/3/review"]');
  await reviewForm.locator('[name=rating]').selectOption('4');
  await reviewForm.locator('[name=body]').fill('Synthetic collaboration review');
  await reviewForm.locator('[name=publish]').check();
  await reviewForm.getByRole('button',{name:'Опубликовать отзыв'}).click();
  await c.goto(new URL('/people/2',base).href);
  assert.match(await c.locator('main').innerText(),/Synthetic collaboration review/);
  assert.match(await c.locator('main').innerText(),/4.0 \/ 5/);
  assert.doesNotMatch(await c.locator('main').innerText(),/Private review location|Private review test shoot/);
  assert.equal((await c.goto(reviewShoot)).status(),404);
  // User-created synthetic location, private shortlist, and shared proposal through normal approval.
  await c.goto(new URL('/locations/new',base).href);
  await c.locator('[name=title]').fill('Synthetic daylight studio');
  await c.locator('[name=city]').fill('Test city');
  await c.locator('[name=area]').fill('Fictional district');
  await c.locator('[name=light]').selectOption('daylight');
  await c.locator('[name=equipment]').fill('Synthetic reflector');
  await c.locator('[name=description]').fill('Synthetic location for browser test');
  await c.locator('[name=hourly_rate]').fill('1200');
  await c.locator('[name=publish]').check();
  await c.getByRole('button',{name:'Опубликовать локацию'}).click();
  await c.waitForURL('**/locations/1');
  const studio=c.url();
  await a.goto(new URL('/locations',base).href);
  await a.locator('[name=light]').selectOption('daylight');
  await a.locator('[name=max_rate]').fill('1200');
  await a.getByRole('button',{name:'Найти локации'}).click();
  await a.getByRole('link',{name:'Synthetic daylight studio',exact:true}).click();
  await a.getByRole('button',{name:'В избранное',exact:true}).click();
  const shortlist=a.locator('form[action="/locations/1/shortlist"]');
  await shortlist.locator('[name=shoot]').selectOption('2');
  await shortlist.getByRole('button',{name:'Сохранить вариант'}).click();
  assert.match(await a.locator('#location-options').innerText(),/Synthetic daylight studio/);
  const sharedShoot=a.url().split('#')[0];
  await b.goto(sharedShoot);
  assert.doesNotMatch(await b.locator('#location-options').innerText(),/Synthetic daylight studio/);
  await a.getByRole('link',{name:'Предложить это место в условиях'}).click();
  assert.match(await a.locator('[name=location]').inputValue(),/Synthetic daylight studio/);
  await a.getByRole('button',{name:'Сохранить условия'}).click();
  await b.reload();
  assert.match(await b.locator('main').innerText(),/Synthetic daylight studio/);
  assert.match(await b.locator('main').innerText(),/На согласовании/);
  await b.getByRole('button',{name:'Принять',exact:true}).click();
  assert.match(await b.locator('main').innerText(),/Подтверждена/);
  for(const p of [a,b,c]) {
    await p.goto(new URL('/locations',base).href);
    assert.ok(await p.evaluate(()=>document.documentElement.scrollWidth<=window.innerWidth),'location catalog width');
    await p.goto(studio);
    assert.ok(await p.evaluate(()=>document.documentElement.scrollWidth<=window.innerWidth),'location detail width');
  }
  // The inspiration feed is explicit opt-in, independent from ordinary profile visibility.
  await a.goto(new URL('/inspiration',base).href);
  assert.doesNotMatch(await a.locator('main').innerText(),/Synthetic editorial series/);
  await b.goto(new URL('/portfolio/1',base).href);
  const feedForm=b.locator('form[action="/portfolio/1/inspiration"]');
  await feedForm.locator('[name=confirm]').check();
  await feedForm.getByRole('button',{name:'Показать в ленте'}).click();
  await a.reload();
  assert.match(await a.locator('main').innerText(),/Synthetic editorial series/);
  await a.locator('img[src="/portfolio/images/1"]').first().waitFor({state:'visible'});
  await b.locator('form[action="/portfolio/1/inspiration"]').getByRole('button',{name:'Убрать из ленты'}).click();
  await a.reload();
  assert.doesNotMatch(await a.locator('main').innerText(),/Synthetic editorial series/);
  // Additional viewport breakpoints, navigation and primary routes.
  for(const width of [561,768,1024]){
    await c.setViewportSize({width,height:720});
    for(const route of ['/','/catalog','/castings','/locations','/inspiration','/calendar','/profile','/settings/security']){
      const response=await c.goto(new URL(route,base).href);
      assert.equal(response.status(),200);
      assert.equal(await c.getByRole('heading',{level:1}).count(),1);
      assert.ok(await c.evaluate(()=>document.documentElement.scrollWidth<=window.innerWidth),`overflow on ${route} at ${width}`);
    }
  }
  // Role-specific homepage and private profile checklist in four independent sessions.
  const brand=await makePage({width:768,height:840});
  await register(brand,'testbrand','Test Brand','Бренд');
  for(const [page,label] of [[a,'Собрать команду'],[b,'Найти съемку'],[c,'Подходящие съемки'],[brand,'Разместить кастинг']]){
    if(page===c){await c.goto(new URL('/profile',base).href);const pf=c.locator('form[action="/profile"]');await pf.locator('[name=role]').selectOption('Визажист');await pf.getByRole('button',{name:'Сохранить',exact:true}).click();}
    await page.goto(base);
    assert.equal(await page.locator('.pilot-hero').getByRole('link',{name:label,exact:true}).count(),1);
    assert.match(await page.locator('main').innerText(),/Требует внимания/);
    assert.match(await page.locator('main').innerText(),/Подготовь профиль/);
    assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=window.innerWidth),'role dashboard width');
  }
  // Recipient can explicitly withdraw a confirmed agreement, even without private reasons.
  await a.goto(new URL('/people/2/invite',base).href);
  for(const [name,value] of Object.entries({...values,title:'Synthetic cancellation test',date:new Date(Date.now()+31*86400000).toISOString().slice(0,10)}))await a.locator('[name='+name+']').fill(value);
  await a.locator('[name=format]').selectOption('tfp');
  await a.getByRole('button',{name:'Отправить предложение'}).click();
  await a.waitForURL('**/shoots/4');
  const cancelShoot=a.url();
  await b.goto(cancelShoot);
  await b.getByRole('button',{name:'Принять',exact:true}).click();
  await b.locator('[name=confirm_withdraw]').check();
  await b.getByRole('button',{name:'Отменить мое участие'}).click();
  assert.match(await b.locator('main').innerText(),/Отменена/);
  await a.reload();
  assert.match(await a.locator('main').innerText(),/Участие отменено получателем/);
  // Original static demo remains accessible and loads its JS.
  await c.goto(new URL('/demo/',base).href);
  await c.locator('#content').waitFor();
  await c.waitForFunction(()=>document.querySelector('#content').children.length>0);
  // Manifest and service worker use actual browser APIs; no offline private data.
  await a.goto(new URL('/app-install',base).href);
  assert.match(await a.locator('main').innerText(),/ВКадре как приложение/);
  const cdp=await a.context().newCDPSession(a);
  const appManifest=await cdp.send('Page.getAppManifest');
  assert.equal(appManifest.errors.filter(e=>e.critical).length,0);
  assert.equal(JSON.parse(appManifest.data).display,'standalone');
  await a.waitForFunction(()=>navigator.serviceWorker.controller!==null,{},{timeout:10000});
  assert.equal(await a.evaluate(async()=>(await caches.keys()).length),0);
  await a.goto(shoot);
  assert.match(await a.locator('main').innerText(),/Synthetic fashion shoot/);
  assert.equal(await a.evaluate(async()=>(await caches.keys()).length),0);
  await a.context().setOffline(true);
  await a.goto(shoot);
  assert.match(await a.locator('body').innerText(),/Нет соединения с ВКадре/);
  assert.doesNotMatch(await a.locator('body').innerText(),/Synthetic fashion shoot|Test Alice|Test Bob/);
  assert.equal(await a.locator('form').count(),0);
  await a.context().setOffline(false);
  await a.goto(shoot);
  assert.match(await a.locator('main').innerText(),/Synthetic fashion shoot/);
  assert.equal(await a.evaluate(async()=>(await caches.keys()).length),0);
  console.log('PASS: three isolated browser sessions, profiles, services, portfolio image, casting pipeline comparison and copy, shared invite, team consent, task/reference/chat, privacy, revision, CSRF, persistence, 320/390/1280 layout, keyboard skip, six appearance combinations, account recovery, calendar availability, mutual completion and reviews, location shortlist and reapproval, opt-in inspiration, intermediate widths, four role dashboards, recipient withdrawal, unchanged demo, manifest, network-only PWA and private offline fallback');
 } finally {await browser.close();}
}
run().catch(e=>{console.error(e);process.exitCode=1;}).finally(()=>{server.kill();fs.rmSync(dir,{recursive:true,force:true});});
