'use strict';

const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const source = fs.readFileSync('src/frw/web/app.js', 'utf8');
{
  const begin = source.indexOf('function expandStatusFields(');
  const end = source.indexOf('async function api(', begin);
  assert.ok(begin >= 0 && end > begin);
  const expand = vm.runInNewContext(source.slice(begin, end) + '\nexpandStatusFields');
  const original = {icao:'ABC123',field_times:{track:1}};
  const packed = {icao:'DEF456',field_groups:[[0,1.2,'Mode S',['latitude','longitude']],
    [1,0,'SBS',['callsign','__proto__']]]};
  expand({aircraft:[original,packed]});
  assert.deepEqual(original,{icao:'ABC123',field_times:{track:1}});
  assert.deepEqual(Object.keys(packed).sort(),['field_ages','field_sources','field_times','icao']);
  assert.equal(packed.field_times.latitude,0);
  assert.equal(packed.field_ages.longitude,1.2);
  assert.equal(packed.field_sources.callsign,'SBS');
  assert.equal(packed.field_sources.__proto__,'SBS');
  assert.equal(packed.field_ages.callsign,0);
}
const html = fs.readFileSync('src/frw/web/index.html', 'utf8');
const descriptorStart = source.indexOf('const fieldNames={};');
const descriptorEnd = source.indexOf('const nullable=', descriptorStart);
const saveStart = source.indexOf('async function save(groups)');
const saveEnd = source.indexOf('function navigate(', saveStart);
const formStart = source.indexOf("for(const [form,groups]of [['receiver-form'", saveEnd);
const formEnd = source.indexOf("$('key-form')", formStart);
const statusStart = source.indexOf('function renderContributorStream()');
const statusEnd = source.indexOf('function renderStatus()', statusStart);
assert(descriptorStart >= 0 && descriptorEnd > descriptorStart);
assert(saveStart >= 0 && saveEnd > saveStart);
assert(formStart >= 0 && formEnd > formStart);
assert(statusStart >= 0 && statusEnd > statusStart);

for (const text of [
  'OpenSky Network feeders', 'receiver type “other”', '127.0.0.1',
  'FlightAware and OpenSky Network', 'does not identify a feeder',
]) assert.ok(html.includes(text), `Expected feeder guidance: ${text}`);
assert.ok(html.includes('flightaware.com/adsb/piaware/advanced_configuration'));
assert.ok(html.includes('opensky-network.org/feed/debian'));
assert.match(html, /<div [^>]*id="planefinder-card"[^>]*hidden>/);
assert.match(html, /<div id="shared-output-panel" hidden>\s*<form id="shared-output" aria-labelledby="network-title">/);
assert.match(html, /<div id="aircraft-details"[^>]*role="dialog"[^>]*aria-labelledby="detail-callsign"/);
const workspace = fs.readFileSync('src/frw/web/console.js', 'utf8');
assert.deepEqual([...html.matchAll(/id="view-(?:atc|marine|map)"[^>]*>([^<]+)<\/button>/g)].map(match => match[1]),
  ['ATC Radar', 'Marine Radar', 'Map 3D']);
assert.match(html, /id="view-atc" aria-pressed="true"/);
{
  const document = {activeElement: null};
  const nodes = new Map();
  function byId(id) {
    if (!nodes.has(id)) nodes.set(id, {
      id, hidden: true, setAttribute(name, value) { this[name] = value; },
      focus() { document.activeElement = this; },
      contains(element) { return element?.id === 'sea-wx-close'; },
    });
    return nodes.get(id);
  }
  const begin = workspace.indexOf('function weatherCard(');
  const end = workspace.indexOf('function mount(', begin);
  assert.ok(begin >= 0 && end > begin);
  const createCard = vm.runInNewContext(workspace.slice(begin, end) + '\nweatherCard', {document, byId});
  let opened = 0;
  const update = createCard(() => { opened += 1; });
  const wx = byId('sea-wx'), card = byId('sea-weather');
  update('air', {});
  assert.ok(wx.hidden && card.hidden);
  update('sea', {active: 1});
  assert.equal(wx.hidden, false);
  wx.onclick();
  assert.equal(wx['aria-expanded'], 'true');
  assert.equal(document.activeElement, byId('sea-wx-close'));
  assert.match(byId('sea-weather-summary').textContent, /Waiting/);
  update('both', {weather_card: {mmsi: '123456789', channel: 'B', received_utc: '12:01:02', summary: 'Wind 18 kt'}});
  assert.match(byId('sea-weather-source').textContent, /123456789 · AIS B · Disconnected/);
  assert.equal(byId('sea-weather-summary').textContent, 'Wind 18 kt');
  assert.equal(byId('sea-weather-received').textContent, 'Received 12:01:02 UTC');
  update('sea', {error: 'Unavailable'});
  assert.equal(byId('sea-weather-source').textContent, '');
  assert.equal(byId('sea-weather-received').textContent, '');
  card.onkeydown({key: 'Escape', stopPropagation() {}});
  assert.ok(card.hidden && document.activeElement === wx);
  wx.onclick();
  byId('sea-wx-messages').onclick();
  assert.ok(opened === 1 && card.hidden);
  wx.onclick();
  update('air', {});
  assert.ok(card.hidden && wx.hidden && document.activeElement === byId('traffic-mode'));
}
for (const provider of ['FlightAware', 'OpenSky Network']) {
  assert.ok(workspace.includes(`['${provider}','shared-output-panel']`));
}

const elements = new Map();
const $ = id => {
  if (!elements.has(id)) elements.set(id, {
    id, disabled: false, hidden: false, checked: false, value: '', textContent: '',
    addEventListener() {},
  });
  return elements.get(id);
};
const calls = [];
const context = {
  $, document: { getElementById: $ },
  config: { feed_enabled: false, contributor_enabled: false, contributor_bind: '127.0.0.1',
    contributor_port: 31005 },
  status: null,
  api: async (...args) => { calls.push(args); return {}; },
  showNotice: () => {},
};
vm.createContext(context);
vm.runInContext(`${source.slice(descriptorStart, descriptorEnd)}
globalThis.testDescriptors = descriptors;
const nullable = new Set(['latitude', 'longitude', 'altitude_ft']);`, context);

for (const group of ['output-fields', 'contributor-fields', 'operation-fields']) {
  for (const [key, , type, choices] of context.testDescriptors[group]) {
    const element = $(`setting-${key}`);
    if (type === 'checkbox') {
      context.config[key] = false;
      element.checked = false;
    } else if (type === 'number') {
      context.config[key] = 0;
      element.value = '0';
    } else {
      const firstChoice = choices[0];
      const value = Array.isArray(firstChoice) ? firstChoice[0] : firstChoice;
      context.config[key] = value;
      element.value = String(value);
    }
  }
}
context.config.contributor_port = 31005;
$('setting-contributor_port').value = '31005';
$('setting-contributor_enabled').checked = true;
$('setting-contributor_bind').value = '0.0.0.0';
vm.runInContext(`${source.slice(source.indexOf('async function action('), source.indexOf('function buildFields()'))}
${source.slice(saveStart, saveEnd)}
${source.slice(formStart, formEnd)}`, context);

const form = $('shared-output');
let prevented = false;
form.onsubmit({
  submitter: { id: 'advanced-save', disabled: false },
  preventDefault() { prevented = true; },
});

const statusContext = {
  $, document: { getElementById: $ },
  config: { contributor_port: 31005 },
  status: { contributor_stream: { state: 'listening', bind: '127.0.0.1', port: 31005, clients: 2 } },
};
vm.runInNewContext(source.slice(statusStart, statusEnd), statusContext);
statusContext.renderContributorStream();
assert.match($('contributor-status').textContent, /127\.0\.0\.1:31005/);
assert.match($('contributor-status').textContent, /2 TCP connections/);
assert.match($('contributor-status').textContent, /Check each provider account for recent uploads/);

statusContext.status = { contributor_stream: {
  state: 'error', bind: '0.0.0.0', port: 31005, clients: 0,
  message: 'Could not open feeder output: port already in use.'
} };
statusContext.renderContributorStream();
assert.equal($('contributor-status').textContent, 'Could not open feeder output: port already in use.');
assert.equal(prevented, true);

async function checkMarineDrafts() {
  const nodes = new Map();
  const makeNode = id => ({
    id, children: [], value: '', checked: false,
    addEventListener(name, callback) { this['on' + name] = callback; },
    setAttribute(name, value) { this[name] = value; },
    append(...items) { this.children.push(...items); },
    replaceChildren(...items) { this.children = items; },
    insertBefore() {}, closest() { return this; }, focus() {},
    click() { this.onclick(); },
  });
  const byId = id => {
    if (!nodes.has(id)) nodes.set(id, makeNode(id));
    return nodes.get(id);
  };
  const controls = {
    byId, document: {createElement: makeNode, querySelector: byId},
    MutationObserver: class { observe() {} },
    Option: class { constructor(text, value) { this.text = text; this.value = value; } },
  };
  const start = workspace.indexOf('function tabs(');
  const end = workspace.indexOf('let loadAlerts', start);
  assert.ok(start >= 0 && end > start);
  vm.runInNewContext(workspace.slice(start, end), controls);
  const stored = {partners: {AISHub: 'First', 'AIS-catcher':'Community', 'aprs.fi':'HTTPS', VesselFinder: 'Second'}, destinations: {}, counts: {}, revision: 0};
  const refreshes = [];
  const writes = [];
  const choose = controls.connections(async (route, changes) => {
    if (route === 'marine') return {profiles: [
      {source:'serial', protocol:'ais', name:'Marina', id:'12345678', enabled:true},
      {source:'serial', protocol:'adsb', name:'Aircraft', id:'23456789', enabled:true},
      {source:'tcp', protocol:'ais', name:'Network', id:'34567890', enabled:true}
    ]};
    if (route === 'marine/refresh') { refreshes.push(changes.provider); return stored; }
    assert.equal(route, 'marine/settings');
    if (changes) {
      writes.push(changes);
      stored.destinations = changes.destinations;
      if (changes.catcher) stored.catcher = {...changes.catcher, has_key:true, api_key:undefined};
      if (changes.aprs) {
        const {password, ...options} = changes.aprs;
        stored.aprs = {...options, has_password:password === undefined ? stored.aprs.has_password : Boolean(password)};
      }
    }
    return stored;
  }, {}, () => {});
  choose(5);
  await new Promise(resolve => setImmediate(resolve));
  const [hub, community, aprs, other] = byId('partner-tabs').children;
  const host = byId('marine-host'), enabled = byId('marine-enabled');
  host.value = 'first.example.test';
  enabled.checked = true;
  hub.click();
  assert.equal(host.value, 'first.example.test');
  assert.equal(enabled.checked, true);
  other.click();
  assert.equal(host.value, '');
  assert.equal(enabled.checked, false);
  host.value = 'second.example.test';
  other.onkeydown({key: 'End', preventDefault() {}});
  assert.equal(host.value, 'second.example.test');
  hub.click();
  assert.equal(host.value, 'first.example.test');
  host.value = '';
  enabled.checked = false;
  hub.onkeydown({key: 'Home', preventDefault() {}});
  assert.equal(host.value, '');
  assert.equal(enabled.checked, false);
  assert.equal(writes.length, 0);
  other.click();
  byId('marine-form').onsubmit({preventDefault() {}});
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(writes.length, 1);
  assert.deepEqual(Object.keys(writes[0].destinations), ['VesselFinder']);
  assert.equal(host.value, 'second.example.test');
  hub.click();
  byId('marine-key').value='hub-draft';
  community.click();
  assert.equal(byId('aishub-fields').disabled,true);
  assert.equal(byId('catcher-fields').disabled,false);
  assert.equal(byId('marine-request').disabled,true);
  byId('marine-catcher-approved').checked=true;
  byId('marine-catcher-key').value='community-fixture';
  byId('marine-catcher-mmsi').value='123456789';
  byId('marine-form').onsubmit({preventDefault() {}});
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(writes[1].catcher.api_key,'community-fixture');
  assert.equal(writes[1].catcher.approved,true);
  assert.equal(writes[1].api_key,undefined);
  assert.equal(byId('marine-catcher-key').value,'');
  assert.equal(byId('marine-request').disabled,false);
  byId('marine-request').click();
  await new Promise(resolve => setImmediate(resolve));
  assert.deepEqual(refreshes,['AIS-catcher']);
  hub.click();
  assert.equal(byId('marine-key').value,'hub-draft');
  assert.equal(byId('marine-request').disabled,true);
  assert.equal(byId('catcher-fields').disabled,true);
  const upload = key => byId('marine-aprs-' + key);
  const save = async () => {
    byId('marine-form').onsubmit({preventDefault() {}});
    await new Promise(resolve => setImmediate(resolve));
    return writes.at(-1);
  };
  aprs.click();
  assert.equal(byId('aprs-fields').disabled,false);
  assert.deepEqual(upload('source').children.map(option => option.value),['','12345678']);
  assert.equal(upload('enabled').checked,false);
  assert.equal(upload('voyage').checked,false);
  upload('source').value='12345678';
  upload('enabled').checked=true;
  upload('station').value='PORT-1';
  upload('password').value='fixture-only';
  other.click();
  assert.equal(byId('aprs-fields').disabled,true);
  assert.equal((await save()).aprs,undefined);
  aprs.click();
  const submitted = await save();
  assert.equal(submitted.aprs.password,'fixture-only');
  assert.equal(submitted.aprs.interval_seconds,60);
  assert.equal(upload('password').value,'');
  assert.equal((await save()).aprs.password,undefined);
  upload('password').value='discard';
  byId('station-settings').onclose();
  assert.equal(upload('password').value,'');
  assert.equal(upload('enabled').checked,true);
  upload('clear').checked=true;
  upload('clear').onchange();
  const removed=await save();
  assert.equal(removed.aprs.password,'');
  assert.equal(removed.aprs.enabled,false);
  assert.equal(byId('marine-key').value,'hub-draft');
}

(async () => {
  await checkMarineDrafts();
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(calls.length, 1);
  assert.equal(calls[0][0], 'settings');
  const settings = calls[0][1].settings;
  assert.equal(settings.contributor_enabled, true);
  assert.equal(settings.contributor_bind, '0.0.0.0');
  assert.equal(settings.contributor_port, 31005);
  assert.equal(settings.feed_enabled, false, 'provider feeder setting stays independent of Flightradar24');
  console.log('Contributor settings save and connection/error status interactions passed.');
})().catch(error => { console.error(error); process.exitCode = 1; });
