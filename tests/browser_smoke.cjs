// Optional UI smoke test: npm install --no-save playwright; npx playwright install chromium
// Run against a local test copy with a fresh database, never a live ticket database.
const { chromium } = require('playwright');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
(async () => {
  const browser = await chromium.launch({headless:true});
  const page = await browser.newPage({viewport:{width:1365,height:900}});
  const base = process.env.CINEMA_BASE_URL || 'http://127.0.0.1:5000';
  const shots = path.join(__dirname,'..','docs','screenshots');fs.mkdirSync(shots,{recursive:true});
  const errors=[];page.on('pageerror', e=>errors.push(e.message));
  page.on('response', r=>{if(r.status()>=500) errors.push(`${r.status()} ${r.url()}`)});
  const checks=[];
  await page.goto(base+'/register');
  const login='qa'+Date.now();
  await page.locator('[name=full_name]').fill('User123');
  await page.locator('[name=username]').fill(login);
  await page.locator('[name=password]').fill('Secure123!');
  await page.locator('[name=password_confirm]').fill('Secure123!');
  await Promise.all([page.waitForResponse(r=>r.url().endsWith('/register')&&r.request().method()==='POST'&&r.status()===422),page.getByRole('button',{name:'Аккаунт құру'}).click()]);
  await page.locator('.flash.danger').waitFor();
  assert.equal(await page.locator('[name=username]').inputValue(),login);
  assert.equal(await page.locator('[name=password]').inputValue(),'');
  await page.screenshot({path:path.join(shots,'registration-validation.png'),fullPage:true});
  checks.push('Invalid name rejected, safe values preserved, password cleared');
  await page.locator('[name=full_name]').fill('Ораз Дінмұхаммед');
  await page.locator('[name=password]').fill('Secure123!');
  await page.locator('[name=password_confirm]').fill('Secure123!');
  await Promise.all([page.waitForURL('**/login'),page.getByRole('button',{name:'Аккаунт құру'}).click()]);
  await page.locator('[name=username]').fill(login);await page.locator('[name=password]').fill('Secure123!');
  await Promise.all([page.waitForURL(base+'/'),page.getByRole('button',{name:'Кіру',exact:true}).click()]);
  checks.push('Registration and login through browser');
  await page.locator('.card .button').first().click();
  await page.locator('button.seat').first().click();
  await page.waitForURL('**/tickets');
  await page.getByRole('link',{name:'Төлеу',exact:true}).click();
  const expiry=await page.locator('[name=expiry]').getAttribute('placeholder');
  async function fillCard(holder){
    await page.locator('[name=cardholder]').fill(holder);
    await page.locator('[name=card_number]').fill('4242 4242 4242 4242');
    await page.locator('[name=expiry]').fill(expiry);await page.locator('[name=cvv]').fill('123');
  }
  await fillCard('OTHER USER');
  await Promise.all([page.waitForResponse(r=>r.url().endsWith('/pay')&&r.request().method()==='POST'&&r.status()===422),page.getByRole('button',{name:/тест төлемі/}).click()]);
  await page.locator('.flash.danger').waitFor();
  assert.equal(await page.locator('[name=cvv]').inputValue(),'');
  await page.screenshot({path:path.join(shots,'payment-validation.png'),fullPage:true});
  checks.push('Wrong cardholder rejected; payment fields cleared');
  await fillCard('TEST USER');
  await Promise.all([page.waitForURL('**/tickets'),page.getByRole('button',{name:/тест төлемі/}).click()]);
  await page.locator('.status.sold').waitFor();
  assert.equal(await page.getByRole('link',{name:'Төлеу',exact:true}).count(),0);
  await page.screenshot({path:path.join(shots,'paid-ticket.png'),fullPage:true});
  checks.push('Booking and successful simulated payment; pay action removed');
  await page.setViewportSize({width:390,height:844});await page.goto(base+'/');
  await page.locator('.card .button').first().click();
  assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=window.innerWidth),true);
  await page.screenshot({path:path.join(shots,'mobile-seat-map.png'),fullPage:true});
  checks.push('Mobile seat layout has no horizontal overflow');
  await page.setViewportSize({width:1365,height:900});
  await page.getByRole('button',{name:'Шығу',exact:true}).click();
  await page.goto(base+'/login');await page.locator('[name=username]').fill('admin');await page.locator('[name=password]').fill('admin123');
  await page.getByRole('button',{name:'Кіру',exact:true}).click();await page.waitForURL(base+'/');
  for(const route of ['/cashier','/manage','/reports','/admin/users']) {
    const response=await page.goto(base+route);assert.equal(response.status(),200);
  }
  checks.push('Admin pages render in browser');
  assert.deepEqual(errors,[]);
  console.log(JSON.stringify({checks,errors},null,2));
  await browser.close();
})().catch(error=>{console.error(error);process.exit(1)});
