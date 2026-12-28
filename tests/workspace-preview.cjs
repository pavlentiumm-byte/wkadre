/* Repeated UI interactions on exact generated preview, not just page width checks. */
const assert=require('node:assert/strict');
const {chromium}=require('playwright');
const {pathToFileURL}=require('node:url');
const path=require('node:path');
(async()=>{
 const browser=await chromium.launch({executablePath:process.env.CHROMIUM_PATH||undefined,headless:true,args:['--no-sandbox']});
 try{
  const p=await browser.newPage({viewport:{width:1366,height:850}});
  const errors=[];p.on('pageerror',e=>errors.push(e.message));
  await p.goto(pathToFileURL(path.resolve(process.argv[2])).href);
  assert.deepEqual(await p.locator('.pilot-main-nav>a>.pilot-nav-label').allTextContents(),['Каталог','Сообщения','Мои съемки','Кастинги']);
  assert.equal(await p.locator('#preview-controls').isVisible(),false);
  const unread=p.locator('.pilot-main-nav>a .pilot-unread-count');
  assert.ok(await unread.count(),'preview has unread messages');
  for(const width of [801,1024,1366,1440]){
   await p.setViewportSize({width,height:850});
   for(const count of ['1','12','99+']){
    await unread.evaluate((el,n)=>el.textContent=n,count);
    assert.ok(await unread.evaluate(el=>{const b=el.getBoundingClientRect(),a=el.parentElement.getBoundingClientRect(),t=el.previousElementSibling.getBoundingClientRect();return Math.abs(b.y+b.height/2-a.y-a.height/2)<=1&&b.x>=t.right&&b.right<=a.right;}),'expanded centered and fits '+width+' '+count);
   }
  }
  for(const width of [320,390,561,768]){
   await p.setViewportSize({width,height:850});
   assert.equal(await unread.evaluate(el=>getComputedStyle(el).position),'absolute','compact badge '+width);
  }
  await p.setViewportSize({width:1366,height:850});
  await p.locator('[data-sidebar-toggle]').click();
  assert.equal(await unread.evaluate(el=>getComputedStyle(el).position),'absolute','collapsed badge');
  await p.locator('[data-sidebar-toggle]').click();
  await unread.evaluate(el=>el.textContent='3');

  assert.equal(await p.locator('main .pilot-home').getByText('Требует внимания',{exact:true}).count(),0);
  const bell=p.locator('.pilot-notification-menu>summary');
  const more=p.locator('.pilot-more>summary');
  const popup=p.locator('.pilot-notification-popover');
  const measure=()=>p.evaluate(()=>{const home=document.querySelector('.pilot-home').getBoundingClientRect(),main=document.querySelector('main'),r=main.getBoundingClientRect();return Math.abs(r.right-parseFloat(getComputedStyle(main).paddingRight)-home.right);});
  for(let i=0;i<3;i++){
   await p.locator('[data-sidebar-toggle]').click();await p.waitForTimeout(220);
   assert.ok(await measure()<=2,'workspace should fill width collapsed');
   await bell.click();assert.equal(await popup.isVisible(),true);assert.ok(await popup.getByText('Требует внимания',{exact:true}).count());
   await p.keyboard.press('Escape');assert.equal(await popup.isVisible(),false);
   await p.locator('[data-sidebar-toggle]').click();await p.waitForTimeout(220);
   assert.ok(await measure()<=2,'workspace should fill width expanded');
  }
  for(const [width,height] of [[844,390],[667,375],[1024,400],[320,640],[390,844]]){
   await p.setViewportSize({width,height});await p.waitForTimeout(220);
   await bell.click();const box=await popup.boundingBox();assert.ok(box.x>=0&&box.x+box.width<=width+1&&box.y+box.height<=height+1,'popup viewport '+width+'x'+height);
   await p.keyboard.press('Escape');assert.equal(await popup.isVisible(),false);
   if(width>560){
    if(await p.locator('[data-sidebar-toggle]').isVisible() && await p.locator('html').getAttribute('data-sidebar')!=='collapsed'){await p.locator('[data-sidebar-toggle]').click();await p.waitForTimeout(220)}
    await more.click();await p.waitForTimeout(190);const r=await p.locator('.pilot-more-list').boundingBox();assert.ok(r.y>=-1&&r.y+r.height<=height+1&&r.x+r.width<=width+1,'More clipped '+width+'x'+height);
    assert.ok(await p.locator('.pilot-more-list a').first().evaluate(e=>{const r=e.getBoundingClientRect(),hit=document.elementFromPoint(r.x+r.width/2,r.y+r.height/2);return e.contains(hit)}));
    await p.keyboard.press('Escape');
   }
  }
  await p.setViewportSize({width:390,height:844});
  await p.locator('.pilot-main-nav>a[aria-label="Каталог"]').click();
  const search=p.locator('[data-preview-form="filter"] input[name=q]');
  await search.fill('Модель');await p.locator('[data-preview-form="filter"] button').click();
  assert.equal(await p.locator('.pilot-person:visible').count(),1);
  await p.locator('.pilot-person:visible a.person-name').click();
  const contact=p.getByRole('link',{name:'Написать',exact:true});assert.ok(await contact.getAttribute('href'));
  await contact.click();await p.locator('.pilot-thread-log').waitFor();
  await p.locator('.pilot-dialog-more>summary').click();await p.keyboard.press('Escape');assert.equal(await p.locator('.pilot-dialog-more').getAttribute('open'),null);
  await p.locator('.pilot-dialog-back').click();await p.locator('.pilot-dialog-list').waitFor();
  await p.locator('.pilot-main-nav>a[aria-label="Мои съемки"]').click();
  await p.locator('.pilot-workspace-switch').getByRole('link',{name:'Календарь'}).click();await p.locator('.pilot-cal-table').waitFor();
  const month=await p.locator('.pilot-cal-heading h2').innerText();await p.getByRole('link',{name:'Следующий месяц'}).click();
  await p.waitForFunction(m=>document.querySelector('.pilot-cal-heading h2')?.textContent!==m,month);assert.notEqual(await p.locator('.pilot-cal-heading h2').innerText(),month);
  await p.getByRole('link',{name:'Предыдущий месяц'}).click();await p.waitForFunction(m=>document.querySelector('.pilot-cal-heading h2')?.textContent===m,month);assert.equal(await p.locator('.pilot-cal-heading h2').innerText(),month);
  await p.locator('.pilot-account-menu>summary').click();await p.locator('.pilot-account-popover a[aria-label="Профиль"]').click();
  await p.locator('.own-profile-hero').waitFor();assert.equal(await p.getByRole('button',{name:'Выйти',exact:true}).count(),0);
  await p.getByRole('link',{name:'Редактировать профиль'}).click();await p.locator('input[name=name]').waitFor();assert.ok(await p.locator('input[name=name]').isDisabled());
  await p.locator('.pilot-account-menu>summary').click();await p.locator('.pilot-account-popover a[aria-label="Настройки"]').click();
  for(const palette of ['sage','sand','slate'])for(const theme of ['light','dark']){
   await p.locator('input[name=palette][value='+palette+']').check();await p.locator('input[name=theme][value='+theme+']').check();
   await p.locator('[data-preview-form=appearance] button').click();
   assert.equal(await p.locator('html').getAttribute('data-palette'),palette);assert.equal(await p.locator('html').getAttribute('data-theme'),theme);
  }
  await p.locator('input[name=language][value=en]').check();await p.locator('[data-preview-form=language] button').click();
  await p.locator('main [lang=en]').first().waitFor();await p.locator('input[name=language][value=ru]').check();await p.locator('[data-preview-form=language] button').click();
  await p.waitForFunction(()=>document.activeElement?.id==='main-content');
  assert.equal(errors.length,0);console.log('PASS repeated collapse/open/close, landscape and phone popup, filters, profile/dialog route, keyboard, month navigation, owner profile and compact six theme controls');
 }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1;});
