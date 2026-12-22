// Serve the compressed datasets with python3 app.py --no-refresh from the
// project root. Run with playwright-core available to Node, for example
// BASE_URL=http://127.0.0.1:5021/ node website/tests/shared_view.browser.js
'use strict';

const assert = require('node:assert/strict');
const { chromium } = require('playwright-core');

const base = process.env.BASE_URL || 'http://127.0.0.1:5021/';
const chrome = process.env.CHROME_PATH ||
  (process.platform === 'darwin' ? '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome' : undefined);
const preferences = 'metaCutaneousMelanomaTrial.settings.v1';
const filters = 'metaMelanomaTrials.advanced-filters.v1';
const conflicting = {
  [preferences]: { record_policy: 'latest', network_model: 'common', arms: 1,
    sidedness: 2, power: 0.77, alpha: 0.04, manualProbability: 0.29, allocation_ratio: 3 },
  [filters]: { schema_version: 1, selections: { setting: 'adjuvant_resected' } }
};
const settings = {
  'analysis-record-policy': 'all', 'network-model': 'random', 'planning-arms': '2',
  'planning-sidedness': '1', 'planning-power': '0.91', 'planning-alpha': '0.025',
  'planning-reference-rate': '43.75', 'planning-allocation': '1.5'
};

async function inSession(browser, url, saved, test) {
  const context = await browser.newContext({
    storageState: { cookies: [], origins: saved ? [{
      origin: new URL(base).origin,
      localStorage: Object.entries(saved).map(([name, value]) => ({ name, value: JSON.stringify(value) }))
    }] : [] }
  });
  const errors = [];
  try {
    const page = await context.newPage();
    page.setDefaultTimeout(30000);
    page.on('pageerror', error => errors.push(error.message));
    page.on('response', response => {
      if (response.status() >= 400 && response.url().includes('/data/')) {
        errors.push(response.status() + ' ' + response.url());
      }
    });
    // Capture exactly what the app writes without changing the system clipboard.
    await page.addInitScript(() => {
      Object.defineProperty(navigator, 'clipboard', {
        value: { async writeText(text) { window.copiedLink = text; } }
      });
    });
    await page.goto(url);
    const result = await test(page);
    assert.deepEqual(errors, []);
    return result;
  } catch (error) {
    if (errors.length) console.error(errors);
    throw error;
  } finally {
    await context.close();
  }
}

async function copyLink(page) {
  const button = page.getByRole('button', { name: 'Copy link to this view', exact: true });
  assert.equal(await button.getAttribute('title'), 'Copy a link with your current tab and selections');
  assert.equal(await button.locator('svg').count(), 1);
  const synced = page.url();
  await button.click();
  await button.getByText('Link copied ✓', { exact: true }).waitFor({ timeout: 3000 });
  const copied = await page.evaluate(() => window.copiedLink);
  assert.equal(copied, synced, 'Address bar should reflect the selections before copying');
  await button.getByText('Copy link', { exact: true }).waitFor({ timeout: 5000 });
  return copied;
}

async function chooseTreatment(page, role, search, label) {
  const field = page.locator('.treatment-filter-field').filter({ has: page.locator('#analysis-' + role) });
  await field.locator('.treatment-picker-trigger').click();
  await field.locator('.treatment-picker-search').fill(search);
  await field.getByRole('button', { name: label, exact: true }).first().click();
  await page.waitForSelector('#scoped-studies-rows[aria-busy="false"] .study-start');
}

async function readSettings(page) {
  return page.evaluate(ids => Object.fromEntries(ids.map(id => [id, document.getElementById(id).value])),
    Object.keys(settings));
}

async function readStudies(page) {
  await page.waitForSelector('#tab-articles[aria-selected="true"]');
  await page.waitForSelector('#scoped-studies-rows[aria-busy="false"] .study-start');
  return page.evaluate(() => {
    const get = id => document.getElementById(id);
    const treatment = role => {
      const control = get('analysis-' + role);
      return [control.value, control.parentElement.querySelector('.treatment-picker-value').textContent];
    };
    return {
      intervention: treatment('intervention'), comparator: treatment('comparator'),
      endpoint: get('analysis-endpoint').value,
      trialOnly: get('trial-only-toggle').getAttribute('aria-pressed'),
      expanded: get('advanced-filter-toggle').getAttribute('aria-expanded'),
      line: get('advanced-advanced_line')?.value, setting: get('advanced-setting')?.value,
      query: get('studies-trial-search').querySelector('input').value,
      sort: get('scoped-author-heading').getAttribute('aria-sort'),
      results: [...get('scoped-studies-rows').querySelectorAll('.study-start')].map(row => row.dataset.pmid)
    };
  });
}

async function sender(page) {
  await page.waitForSelector('#settings-form');
  for (const [id, value] of Object.entries(settings)) {
    const field = page.locator('#' + id);
    if (await field.evaluate(el => el.tagName === 'SELECT')) await field.selectOption(value);
    else await field.fill(value);
  }
  await page.click('#settings-form [type=submit]');
  await page.waitForFunction(() => location.search.includes('0.4375'));
  const settingsLink = await copyLink(page);
  assert.equal(new URL(settingsLink).hash, '#settings');

  // Open the original tab-only URL on the sender's device.
  await page.goto(new URL('#analysis', base).href);
  await page.waitForSelector('#analysis-form .treatment-picker-trigger');
  await chooseTreatment(page, 'intervention', 'nivolumab', 'Nivolumab (all regimens)');
  await chooseTreatment(page, 'comparator', 'ipilimumab', 'Ipilimumab');
  await page.selectOption('#analysis-endpoint', 'overall_survival');
  await page.click('#trial-only-toggle');
  await page.click('#advanced-filter-toggle');
  await page.selectOption('#advanced-advanced_line', 'first_line');
  await page.waitForSelector('#scoped-studies-rows[aria-busy="false"] .study-start');
  await page.click('#scoped-sort-author');
  await page.fill('#studies-trial-search [data-trial-search]', 'NCT01844505');
  await page.waitForFunction(() => location.search.includes('NCT01844505'));
  const studies = await readStudies(page);
  assert.deepEqual(studies.intervention, ['treatment-class:agent:nivolumab', 'Nivolumab (all regimens)']);
  assert.deepEqual(studies.comparator, ['agent:ipilimumab', 'Ipilimumab']);
  assert.equal(studies.endpoint, 'overall_survival');
  assert.equal(studies.line, 'first_line');
  assert.equal(studies.setting, 'all');
  assert.equal(studies.expanded, 'true');
  assert.equal(studies.query, 'NCT01844505');
  assert.equal(studies.trialOnly, 'true');
  assert.equal(studies.sort, 'ascending');
  assert.ok(studies.results.includes('28889792'), 'Expected CheckMate 067 in the sender results');
  const studiesLink = await copyLink(page);
  assert.equal(new URL(studiesLink).hash, '#analysis');
  return { settingsLink, studiesLink, studies };
}

// Compare rendered controls and results in two different browser contexts.
// A still-loading tab may have a correct URL before its DOM has been restored.
async function roundTrip(browser, name, configure, ready, read) {
  const { link, expected } = await inSession(browser, new URL('#' + name, base).href, null, async page => {
    await page.waitForSelector('#analysis-' + name + ' .copy-view-link');
    await configure(page);
    await page.waitForSelector(ready);
    const expected = await page.evaluate(read);
    const link = await copyLink(page);
    assert.equal(new URL(link).hash, '#' + name);
    return { link, expected };
  });
  await inSession(browser, link, conflicting, async page => {
    await page.waitForSelector(ready);
    assert.deepEqual(await page.evaluate(read), expected);
    assert.deepEqual(await page.evaluate(() => JSON.parse(localStorage.getItem('metaMelanomaTrials.advanced-filters.v1'))),
      conflicting[filters], 'Opening a URL must leave the recipient’s saved preferences untouched');
  });
  console.log('PASS', name);
}

async function testAnalysisTabs(browser) {
  await roundTrip(browser, 'treatment-map', async page => {
    await page.click('.tm-heading .advanced-filter-toggle');
    await page.selectOption('#map-advanced-setting', 'unresectable_metastatic');
    await page.waitForFunction(() => document.querySelector('.tm-applied-filters')?.textContent.includes('Unresectable'));
    await page.click('[data-comparator-id="agent:ipilimumab"]');
    await page.selectOption('.tm-endpoint-field select', 'PFS:HR');
    await page.selectOption('.tm-study-scope select', 'trials');
    await page.click('.tm-planning-toggle');
    for (const [name, value] of Object.entries({power:'92', alpha:'0.025', manualProbability:'43', allocation:'1.5'})) {
      const input = page.locator('.tm-planning-fields [name=' + name + ']');
      await input.fill(value);
      await input.press('Tab');
    }
    await page.selectOption('.tm-planning-fields [name=plannedSide]', 'tail');
    await page.selectOption('.tm-planning-fields [name=sidedness]', '1');
    await page.waitForFunction(() => JSON.parse(new URL(location.href).searchParams.get('view'))?.map?.settings.sidedness === 1);
  }, '.tm-planning-fields [name=plannedSide]', () => ({
    branch:document.querySelector('.tm-branch-field select').value,
    pair:document.querySelector('.rb-comparator[aria-selected=true]').dataset.comparatorId,
    clinical:document.querySelector('#map-advanced-setting').value,
    endpoint:document.querySelector('.tm-endpoint-field select').value,
    scope:document.querySelector('.tm-study-scope select').value,
    planning:[...document.querySelector('.tm-planning-fields').elements].map(el => [el.name,el.value])
  }));
  await roundTrip(browser, 'new-findings', async page => {
    await page.fill('#analysis-new-findings [data-trial-search]', 'PRADO');
    await page.waitForFunction(() => location.search.includes('PRADO'));
  }, '[data-findings-results] tbody', () => [
    document.querySelector('#analysis-new-findings [data-trial-search]').value,
    document.querySelector('[data-findings-results] tbody').textContent
  ]);
  await roundTrip(browser, 'phase-comparison', async page => {
    await page.selectOption('[data-phase-filter=drug]', 'Pembrolizumab');
    await page.selectOption('[data-phase-filter=setting]', 'Adjuvant');
    await page.selectOption('[data-phase-filter=status]', 'published');
    await page.fill('#analysis-phase-comparison [data-trial-search]', 'NCT03897881');
    await page.locator('.phase-cohort summary').first().click();
    await page.waitForFunction(() => JSON.parse(new URL(location.href).searchParams.get('view'))?.['phase-comparison']?.open.length);
  }, 'details.phase-cohort[open] .phase-comparison-body', () => [
    ...[...document.querySelectorAll('#analysis-phase-comparison input, [data-phase-filter]')].map(el => el.value),
    document.querySelector('details.phase-cohort[open]').textContent
  ]);
  await roundTrip(browser, 'trial-outcomes', async page => {
    await page.selectOption('[data-outcomes-endpoint]', 'PFS');
    await page.click('.to-table [data-sort-column=estimate][data-sort-direction=ascending]');
    await page.waitForFunction(() => location.search.includes('ascending'));
  }, '.to-table tbody', () => [
    document.querySelector('[data-outcomes-endpoint]').value, document.querySelector('.to-table tbody').textContent
  ]);
  await roundTrip(browser, 'underpowered-studies', async page => {
    await page.fill('[data-event-threshold]', '252');
    await page.fill('[data-participant-threshold]', '168');
    await page.click('[data-power-results] [data-sort-column=events][data-sort-direction=ascending]');
    await page.waitForFunction(() => location.search.includes('ascending'));
  }, '[data-power-results] tbody', () => [
    document.querySelector('[data-event-threshold]').value, document.querySelector('[data-participant-threshold]').value,
    document.querySelector('[data-power-results] tbody tr').textContent
  ]);
}

async function main() {
  const browser = await chromium.launch({ executablePath: chrome, headless: true });
  try {
    await testAnalysisTabs(browser);
    const { settingsLink, studiesLink, studies } = await inSession(browser, new URL('#settings', base).href, null, sender);
    for (const saved of [null, conflicting]) {
      await inSession(browser, studiesLink, saved, async page => {
        assert.deepEqual(await readStudies(page), studies, 'Restored Studies filters, captions and PMIDs');
        assert.deepEqual(await readSettings(page), settings, 'Studies link should carry the analysis settings');
      });
      await inSession(browser, settingsLink, saved, async page => {
        await page.waitForSelector('#settings-form');
        assert.deepEqual(await readSettings(page), settings, 'Restored Settings fields');
        assert.ok(await page.isVisible('#planning-allocation'), 'Two arms should show allocation ratio');
      });
      console.log('PASS Studies and Settings links with ' + (saved ? 'conflicting preferences' : 'empty storage'));
    }
  } finally {
    await browser.close();
  }
}

main().catch(error => { console.error(error); process.exitCode = 1; });
