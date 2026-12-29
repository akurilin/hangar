const $ = (selector) => document.querySelector(selector);
const grid = $('#grid');
const search = $('.search input');
const details = $('#details');

const POLL_MS = 5000;
const START_POLL_MS = 900;
const TOAST_MS = 4200;
let tab = 'library';
let revision = 0;
let notice;
let opening;
let timer;

function message(text) {
  const error = $('dialog[open] .error');
  if (error) {
    error.textContent = text;
    return;
  }
  clearTimeout(notice);
  $('#toast').textContent = text;
  $('#toast').hidden = false;
  notice = setTimeout(() => ($('#toast').hidden = true), TOAST_MS);
}

async function request(path, body) {
  const options =
    body === undefined
      ? {}
      : {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(body),
        };
  const response = await fetch('/api/' + path, options);
  if (!response.ok) {
    const error = await response.json().catch(() => ({}));
    throw Error(error.detail || 'Hangar could not complete that request.');
  }
  return path === 'grid' ? response.text() : response.json();
}

function filter() {
  const cards = [...grid.children];
  const library = cards.filter((card) => card.dataset.tab === 'library');
  const local = library.filter((card) => card.dataset.environment === 'local');
  const running = local.filter((card) => card.dataset.url).length;
  const production = library.length - local.length;
  const query = search.value.trim().toLowerCase();
  const discover = tab === 'discover';
  grid.classList.toggle('discover', discover);
  for (const card of cards) {
    const { name, path, port, environment, provider, url } = card.dataset;
    const terms = [name, path, port, environment, provider, url].join(' ').toLowerCase();
    card.hidden = card.dataset.tab !== tab || !terms.includes(query);
  }
  $('#total').textContent = library.length;
  $('#found').textContent = cards.length - library.length;
  $('h1').textContent = discover ? 'Discover' : 'My apps';
  $('#summary').textContent = discover
    ? 'Web projects detected in ~/code'
    : [
        local.length && running + ' running · ' + (local.length - running) + ' offline',
        production && production + ' in production',
      ].filter(Boolean).join(' · ');
  $('#empty').hidden = cards.some((card) => !card.hidden);
  $('#empty h2').textContent = query
    ? 'No matches'
    : discover
      ? 'No more projects'
      : 'Your library is empty';
  $('#empty p').textContent = query
    ? 'Try a different name, host or port.'
    : 'New projects in ~/code appear automatically.';
  document
    .querySelectorAll('nav button')
    .forEach((btn) => btn.setAttribute('aria-pressed', btn.dataset.tab === tab));
}

function selectTab(value) {
  tab = value;
  search.value = '';
  filter();
}

// Update changed cards only so that polling preserves keyboard focus and hover.
async function refresh() {
  const current = ++revision;
  clearTimeout(timer);
  try {
    const markup = await request('grid');
    if (current !== revision) return;
    const template = document.createElement('template');
    template.innerHTML = markup;
    const next = [...template.content.children];
    const keep = new Set(next.map((card) => card.id));
    for (const old of [...grid.children]) if (!keep.has(old.id)) old.remove();
    for (const [index, card] of next.entries()) {
      const old = document.getElementById(card.id);
      card.hidden = old?.hidden ?? true;
      if (old && old.isEqualNode(card)) continue;
      if (old) {
        const focused = old.contains(document.activeElement) ? document.activeElement : null;
        old.replaceWith(card);
        if (focused?.matches('input')) card.querySelector('input')?.focus({ preventScroll: true });
      } else grid.insertBefore(card, grid.children[index] || null);
    }
    filter();
    if (details.open) {
      const selected = document.getElementById('app-' + details.dataset.key);
      if (selected && selected.dataset.tab === 'library') syncDetails(selected);
      else details.close();
    }
    if (opening) {
      const app = document.getElementById(opening)?.dataset;
      if (app?.url) {
        opening = null;
        location.assign(app.url);
      } else if (app?.status !== 'Starting') {
        opening = null;
        message(app?.note || 'App stopped before it was ready. Check its log.');
      }
    }
  } catch (error) {
    message(error.message);
  } finally {
    if (current === revision && !document.hidden)
      timer = setTimeout(refresh, $('#grid [data-status="Starting"]') ? START_POLL_MS : POLL_MS);
  }
}

function syncDetails(card) {
  const data = card.dataset;
  details.dataset.key = data.id;
  $('#name').textContent = data.name;
  $('#location').textContent = data.path;
  $('#command').textContent = data.command;
  $('#note').textContent = [
    data.status,
    data.provider,
    data.url || (data.port && ':' + data.port),
    data.note,
    data.preview,
  ]
    .filter(Boolean)
    .join(' · ');
  $('[data-do=remove]').hidden = !('managed' in data) || 'owned' in data || !!data.url;
  $('[data-do=log]').hidden = !('managed' in data);
}
function showDetails(card) {
  syncDetails(card);
  $('#details .error').textContent = '';
  $('pre').hidden = true;
  details.showModal();
}

// Login belongs to the individual LaunchAgent. Never change the running state here.
grid.addEventListener('change', async (event) => {
  const toggle = event.target;
  if (!toggle.matches('[role=switch]')) return;
  const card = toggle.closest('article');
  const { id, name } = card.dataset;
  toggle.disabled = true;
  try {
    const action = toggle.checked ? 'enable-login' : 'disable-login';
    await request('apps/' + id + '/' + action, {});
    message(name + (toggle.checked ? ' will start at login.' : ' will stay off at login.'));
    await refresh();
  } catch (error) {
    toggle.checked = !toggle.checked;
    message(error.message);
  } finally {
    toggle.disabled = false;
  }
});

document.addEventListener('click', async (event) => {
  const button = event.target.closest('button');
  if (!button) return;
  if (button.classList.contains('close')) return button.closest('dialog').close();
  if (button.dataset.tab) return selectTab(button.dataset.tab);
  const card = button.closest('article') || document.getElementById('app-' + details.dataset.key);
  const action = button.dataset.do;
  if (action === 'details') {
    showDetails(card);
    if (button.matches('.actions button') && card.hasAttribute('data-owned'))
      $('#details [data-do=log]').click();
    return;
  }
  if (action === 'open') return window.open(card.dataset.url, '_blank', 'noreferrer');
  button.disabled = true;
  try {
    if (!action || !card) return;
    const path = 'apps/' + card.dataset.id + '/';
    if (action === 'log') {
      const log = $('pre');
      log.textContent = await request(path + 'log');
      log.hidden = false;
      log.scrollTop = log.scrollHeight;
      return;
    }
    if (
      action === 'remove' &&
      !confirm('Remove this app and its login job? Project files stay in place.')
    )
      return;
    if (action === 'stop') {
      opening = null;
      if (card.hasAttribute('data-protected')) message(card.dataset.note);
    }
    await request(path + (action === 'launch' ? 'start' : action), {
      target: button.dataset.target,
    });
    if (action === 'launch') opening = card.id;
    details.close();
    await refresh();
  } catch (error) {
    message(error.message);
  } finally {
    button.disabled = false;
  }
});

search.oninput = filter;
document.addEventListener('keydown', (event) => {
  if (event.key === '/' && !document.querySelector('dialog[open]') && event.target !== search) {
    event.preventDefault();
    search.focus();
  }
});
document.addEventListener('visibilitychange', () => {
  if (document.hidden) clearTimeout(timer);
  else refresh();
});
// A restored tab may contain markup from before an app was added or stopped.
window.addEventListener('pageshow', (event) => {
  if (event.persisted) refresh();
});
filter();
if (!document.hidden) timer = setTimeout(refresh, POLL_MS);
