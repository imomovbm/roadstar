/*
 * Signing the Didox draft of a contract with the E-IMZO key of the signer, on the contract page.
 *
 * The E-IMZO program on the signer's computer answers a WebSocket on 127.0.0.1. It lists the keys, asks for the
 * password in its own window and gives back a signature: the key and the password never reach this page or our server.
 * The site key (API-KEY) only allows pages of this domain to talk to the program. https://github.com/qo0p/e-imzo-doc
 *
 * 1. our server gives the text that Didox wants signed (didox/to-sign), 2. E-IMZO signs it,
 * 3. our server passes the signature on to Didox (didox/sign), and Didox sends the contract to the client.
 */
(function () {
  'use strict';

  const dialog = document.getElementById('eimzo');
  if (!dialog) return;

  const { el } = window.RS;
  const PROGRAM = `${location.protocol === 'https:' ? 'wss://127.0.0.1:64443' : 'ws://127.0.0.1:64646'}/service/cryptapi`;
  const DOWNLOAD = 'https://e-imzo.soliq.uz/download/';
  const OLDEST = 337;      // version 3.37
  const WITH_TOKENS = 486; // version 4.86
  const FIELDS = /(?:^|,)(cn|name|surname|l|st|c|ou|o|uid|t|businesscategory|serialnumber|validfrom|validto|1\.2\.860\.3\.16\.1\.[12])=/i;

  const find = (selector) => dialog.querySelector(selector);
  const problemBox = find('.alert');
  const waitLine = find('.eimzo-wait');
  const list = find('.eimzo-keys');
  const go = find('[data-go]');
  const again = find('[data-again]');
  const fill = (text, values) => interpolate(text, values, true);

  let keys = [];
  let visit = 0;       // another number means: the dialog was closed since
  let sending = false; // the signature is on its way, so closing would only hide what happens
  let stale = false;   // our server refused something: the page may show an old state

  class Problem extends Error {
    constructor(text, link) { super(text); this.link = link; }
  }

  /* ---- The E-IMZO program: one question for each connection ---- */
  function program(question) {
    return new Promise((resolve, reject) => {
      const lost = () => reject(new Problem(
        gettext("E-IMZO dasturi bilan bog'lanib bo'lmadi. U shu kompyuterda o'rnatilgan va ishga tushirilgan bo'lishi kerak. Brauzer kompyuterdagi dasturlarga ulanish uchun ruxsat so'rasa, ruxsat bering."), true));
      let socket;
      try { socket = new WebSocket(PROGRAM); } catch { lost(); return; }
      socket.onopen = () => socket.send(JSON.stringify(question));
      socket.onclose = lost; // after an answer this changes nothing
      socket.onmessage = (event) => {
        let answer = {};
        try { answer = JSON.parse(event.data); } catch { /* handled as a refusal */ }
        if (answer.success) resolve(answer);
        else if (String(answer.reason).includes('BadPaddingException')) reject(new Problem(gettext("Kalit paroli noto'g'ri. Qaytadan urinib ko'ring.")));
        else reject(new Problem(`E-IMZO: ${answer.reason || gettext("noma'lum xato")}`));
        socket.close();
      };
    });
  }

  function readKey(certificate) {
    const facts = {};
    const parts = String(certificate.alias).split(FIELDS);
    for (let i = 1; i < parts.length; i += 2) facts[parts[i].toLowerCase()] = parts[i + 1].trim();
    const [day, time] = (facts.validto || '').split(' ');
    return {
      file: [certificate.disk, certificate.path, certificate.name, certificate.alias],
      person: facts.cn || '', organisation: facts.o || '',
      tin: facts['1.2.860.3.16.1.1'] || facts.uid || '',
      until: (day || '').split('.').reverse().join('.'),
      isOver: Boolean(day) && new Date(`${day.replaceAll('.', '-')}T${time || '23:59:59'}+05:00`) < new Date(),
    };
  }

  async function findKeys() {
    const { major, minor } = await program({ name: 'version' });
    const version = Number(major) * 100 + Number(minor);
    if (version < OLDEST) throw new Problem(gettext("E-IMZO dasturining versiyasi eski. Yangisini o'rnating."), true);
    try {
      await program({ name: 'apikey', arguments: [location.hostname, dialog.dataset.key] });
    } catch (error) {
      if (error.link) throw error;
      throw new Problem(fill(gettext("E-IMZO bu sayt kalitini qabul qilmadi (%(site)s). Administrator uni Boshqaruv panelining Didox sahifasida tekshirishi kerak. %(reason)s"),
        { site: location.hostname, reason: error.message }));
    }
    const files = await program({ plugin: 'pfx', name: 'list_all_certificates' });
    const found = (files.certificates || []).map(readKey);
    if (version >= WITH_TOKENS) {
      // Without a token some versions answer with an error.
      const tokens = await program({ plugin: 'ckc', name: 'list_ckc' }).catch(() => ({}));
      if (tokens.devices?.length) found.unshift({ isToken: true, device: tokens.devices[0].deviceID || '' });
    }
    return found;
  }

  /* ---- Our server ---- */
  async function ask(url, fields) {
    const body = new FormData();
    Object.entries({ csrfmiddlewaretoken: find('[name="csrfmiddlewaretoken"]').value, ...fields }).forEach(([name, value]) => body.append(name, value));
    const response = await fetch(url, { method: 'POST', body }).catch(() => null);
    const answer = await response?.json().catch(() => null);
    if (response?.ok && answer) return answer;
    stale = true;
    throw new Problem(answer?.error || gettext("Sayt javob bermadi. Sahifani yangilab, shartnoma holatini tekshiring."));
  }

  /* ---- What the dialog shows ---- */
  function show({ wait = '', problem = null }) {
    waitLine.hidden = !wait;
    waitLine.lastElementChild.textContent = wait;
    problemBox.hidden = !problem;
    problemBox.lastElementChild.replaceChildren(problem ? problem.message : '');
    if (problem?.link) problemBox.lastElementChild.append(' ', el('a', { href: DOWNLOAD, target: '_blank', rel: 'noopener', textContent: gettext('E-IMZO ni yuklab olish') }));
    again.hidden = Boolean(wait) || keys.length > 0;
    go.hidden = !again.hidden;
    go.disabled = Boolean(wait) || !find('[name="key"]:checked');
    list.querySelectorAll('input').forEach((input) => { input.disabled = Boolean(wait) || 'over' in input.dataset; });
    dialog.querySelectorAll('[data-close]').forEach((button) => { button.disabled = sending; });
  }

  function choice(key, index) {
    const input = el('input', { type: 'radio', name: 'key', value: index, className: 'form-check-input' });
    if (key.isOver) input.dataset.over = '';
    const note = key.isToken ? key.device : [
      key.organisation && key.person, key.tin && `${gettext('INN')} ${key.tin}`,
      key.until && fill(key.isOver ? gettext('muddati tugagan: %(day)s') : gettext('%(day)s gacha amal qiladi'), { day: key.until }),
    ].filter(Boolean).join(' · ');
    return el('label', { className: `eimzo-key${key.isOver ? ' is-over' : ''}` }, input,
      el('span', {}, el('b', { textContent: key.isToken ? gettext('USB token yoki ID-karta') : key.organisation || key.person }), el('small', { textContent: note })));
  }

  function showKeys() {
    const rows = keys.map((key, index) => ({ key, row: choice(key, index) })).sort((a, b) => Number(a.key.isOver || 0) - Number(b.key.isOver || 0));
    const isOurs = ({ key }) => key.isToken || key.tin === dialog.dataset.tin;
    const ours = rows.filter(isOurs);
    const rest = rows.filter((row) => !isOurs(row));
    const usable = ours.filter(({ key }) => !key.isOver);
    list.replaceChildren(...ours.map(({ row }) => row));
    if (!usable.length) list.append(el('p', { className: 'muted', textContent: fill(gettext("Tashkilotning (INN %(tin)s) amaldagi kaliti bu kompyuterda topilmadi."), { tin: dialog.dataset.tin }) }));
    if (rest.length) {
      list.append(el('details', { open: !usable.length }, el('summary', { textContent: fill(gettext('Boshqa kalitlar (%(count)s)'), { count: rest.length }) }), ...rest.map(({ row }) => row)));
    }
    if (usable.length === 1) usable[0].row.querySelector('input').checked = true;
    show({});
  }

  async function start() {
    const mine = visit;
    keys = [];
    list.replaceChildren();
    show({ wait: gettext('E-IMZO dasturidagi kalitlar qidirilmoqda…') });
    try {
      const found = await findKeys();
      if (mine !== visit) return;
      if (!found.length) throw new Problem(gettext("Bu kompyuterda E-IMZO kaliti topilmadi. Kalit fayli shu kompyuterda bo'lishi yoki token ulangan bo'lishi kerak."));
      keys = found;
      showKeys();
    } catch (problem) {
      if (mine === visit) show({ problem });
    }
  }

  // Didox compares with its own JSON, so it is written the way browsers write it, in UTF-8.
  const base64 = (text) => btoa(Array.from(new TextEncoder().encode(text), (byte) => String.fromCharCode(byte)).join(''));

  async function sign() {
    const mine = visit;
    const key = keys[Number(find('[name="key"]:checked').value)];
    show({ wait: gettext('Imzolanadigan hujjat Didoxdan olinmoqda…') });
    try {
      const draft = await ask(dialog.dataset.toSign);
      if (mine !== visit) return;
      show({ wait: gettext("Kalit parolini E-IMZO oynasida kiriting. Oyna ko'rinmasa, u brauzerning orqasida bo'lishi mumkin.") });
      const id = key.isToken ? 'ckc' : (await program({ plugin: 'pfx', name: 'load_key', arguments: key.file })).keyId;
      const signed = await program({ plugin: 'pkcs7', name: 'create_pkcs7', arguments: [base64(JSON.stringify(draft.content)), id, 'no'] });
      if (mine !== visit) return; // closed in the meantime: then nothing is sent
      sending = true;
      show({ wait: gettext("Imzo Didoxga yuborilmoqda. Sahifani yopmang.") });
      await ask(dialog.dataset.sign, {
        document: draft.document, pkcs7: String(signed.pkcs7_64).replace(/\s/g, ''), signature: String(signed.signature_hex).replace(/\s/g, '') });
      location.hash = 'didox';
      location.reload();
    } catch (problem) {
      sending = false;
      if (mine === visit) show({ problem });
    }
  }

  document.querySelector('[data-eimzo]').addEventListener('click', () => { dialog.showModal(); start(); });
  again.addEventListener('click', start);
  go.addEventListener('click', sign);
  list.addEventListener('change', () => show({}));
  dialog.addEventListener('click', (event) => {
    if (!sending && (event.target === dialog || event.target.closest('[data-close]'))) dialog.close();
  });
  dialog.addEventListener('cancel', (event) => { if (sending) event.preventDefault(); });
  dialog.addEventListener('close', () => {
    visit += 1;
    if (stale) location.reload();
  });
}());
