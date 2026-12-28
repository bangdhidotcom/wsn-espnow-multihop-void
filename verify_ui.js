const { chromium } = require('playwright');

(async () => {
  const browser = await chromium.launch({ headless: true });
  const page = await browser.newPage();
  const consoleErrors = [];
  page.on('console', msg => {
    if (msg.type() === 'error') consoleErrors.push(msg.text());
  });
  page.on('pageerror', err => consoleErrors.push(err.message));

  const viewports = [1440, 834, 390, 360];
  let failures = [];

  for (const w of viewports) {
    await page.setViewportSize({ width: w, height: 900 });
    await page.goto('http://127.0.0.1:8794/', { waitUntil: 'domcontentloaded' });
    await page.waitForTimeout(1500); // let first poll render

    await page.evaluate(() => {
      document.querySelectorAll('#log, .panel .body, #beaconBody').forEach(el => {
        try { el.scrollTop = el.scrollHeight; } catch (e) {}
      });
      window.scrollTo(0, document.body.scrollHeight);
    });

    const overflowOk = await page.evaluate(() =>
      document.documentElement.scrollWidth <= document.documentElement.clientWidth
    );
    if (!overflowOk) {
      const sw = await page.evaluate(() => document.documentElement.scrollWidth);
      const cw = await page.evaluate(() => document.documentElement.clientWidth);
      failures.push(`${w}: overflow horizontal scrollWidth=${sw} clientWidth=${cw}`);
    }

    await page.screenshot({ path: `ui_${w}.png`, fullPage: true, timeout: 120000 });

    const hasScrollbarCSS = await page.evaluate(() => {
      for (const sheet of document.styleSheets) {
        try {
          const rules = sheet.cssRules || [];
          for (const r of rules) {
            if (r.selectorText && r.selectorText.includes('::-webkit-scrollbar')) {
              return true;
            }
          }
        } catch (e) { /* cross-origin sheet */ }
      }
      return false;
    });
    if (!hasScrollbarCSS) failures.push(`${w}: scrollbar themed CSS tidak ditemukan`);

    const whiteOverflow = await page.evaluate(() => {
      let found = false;
      try {
        document.querySelectorAll('*').forEach(el => {
          const style = getComputedStyle(el);
          if ((style.overflow === 'auto' || style.overflow === 'scroll' || style.overflowX === 'auto' || style.overflowX === 'scroll') &&
              style.backgroundColor === 'rgb(255, 255, 255)') found = true;
        });
      } catch (e) {}
      return found;
    });
    if (whiteOverflow) failures.push(`${w}: ada elemen overflow dengan latar putih`);
  }

  // Click BLE button (disconnect first since replay starts connected)
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto('http://127.0.0.1:8794/', { waitUntil: 'domcontentloaded' });
  await page.waitForTimeout(1500);
  const btnDisc = await page.$('#btnDisc');
  if (btnDisc) {
    await btnDisc.click();
    await page.waitForTimeout(1000);
  }
  const btnBle = await page.$('#btnBle');
  if (btnBle) {
    await btnBle.click();
    await page.waitForTimeout(5000);
    const logText = await page.evaluate(() => {
      const el = document.getElementById('log');
      return el ? el.innerText : '';
    });
    if (!logText.includes('BLE')) failures.push('BLE klik: log tidak mencantumkan BLE');
  } else {
    failures.push('tombol BLE (#btnBle) tidak ditemukan');
  }

  if (consoleErrors.length > 0) {
    failures.push(`console errors (${consoleErrors.length}): ${consoleErrors.slice(0, 5).join(' | ')}`);
  }

  await browser.close();

  console.log('=== HASIL VERIFIKASI UI ===');
  if (failures.length === 0) {
    console.log('SEMUA PENGUJIAN UI LULUS');
    process.exit(0);
  } else {
    failures.forEach(f => console.log('FAIL:', f));
    process.exit(1);
  }
})();
