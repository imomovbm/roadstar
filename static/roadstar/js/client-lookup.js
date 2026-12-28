/*
 * Fills the client part of a form from our own database, then from soliq.uz and Didox.
 *
 * The form says what it is for: <form data-client-lookup="company | yatt | person | department">.
 * Inputs are found by name inside that form, the buttons by id (fetch-btn, spinner, edit-btn).
 */
(function () {
  'use strict';

  const form = document.querySelector('form[data-client-lookup]');
  if (!form) return;

  const KINDS = {
    company: { number: ['tin_number'], complete: /^\d{9}$/, ask: gettext("Avval INN kiriting."),
      local: 'check-company/?tin=', keepLocked: ['client_name', 'address', 'head_of_company'] },
    yatt: { number: ['pinfl_number'], complete: /^\d{14}$/, ask: gettext("Avval JSHSHIR kiriting."),
      passport: 'passport_series', local: 'check-company/?pinfl=',
      keepLocked: ['client_name', 'address', 'head_of_company', 'tin_number'] },
    person: { number: ['pinfl_number', 'pinfl'], complete: /^\d{14}$/, ask: gettext("Avval JSHSHIR kiriting."),
      passport: 'passport_number', local: 'check-person/?pinfl=',
      keepLocked: ['client_name', 'head_of_company', 'tin_number'] },
    department: { number: ['tin_number'], complete: /^\d{9}$/, ask: gettext("Avval INN kiriting.") },
  };
  const PASSPORT = /^[A-Za-z]{2}\d{7}$/;

  const kind = form.dataset.clientLookup;
  const config = KINDS[kind];
  const input = (name) => form.elements[name] || null;
  const numberInput = config && config.number.map(input).find(Boolean);
  if (!numberInput) return;

  const nameInput = input(kind === 'department' ? 'department' : 'client_name');
  const passportInput = config.passport ? input(config.passport) : null;
  const fetchButton = document.getElementById('fetch-btn');
  const spinner = document.getElementById('spinner');
  const editButton = document.getElementById('edit-btn');

  // A contract form creates the client together with the contract. The other
  // forms are the client's own page, where a search refreshes a saved client.
  const isContract = Boolean(form.querySelector('#item-container'));
  const recordId = input({ company: 'client_id', yatt: 'client_id', person: 'person_id', department: 'department_id' }[kind]);
  const isSavedRecord = !isContract && Boolean(recordId && recordId.value);
  const hiddenAtStart = [recordId, input('verified')]
    .filter((el) => el && el.type === 'hidden').map((el) => [el, el.value]);

  const filled = new Map();   // input -> the value a lookup put there
  let locked = [];            // inputs a lookup made read-only
  let unlockable = [];        // the part of them that edit-btn may open
  let lookedUp = '';          // the number the filled values belong to
  let running = false;
  let filling = false;

  const number = () => numberInput.value.replace(/\s/g, '');
  const passport = () => (passportInput ? passportInput.value.replace(/\s/g, '') : '');

  function notify(text, type) {
    if (window.RS && window.RS.toast) window.RS.toast(text, type);
    else alert(text);
  }

  function setValue(el, value) {
    el.value = value;
    el.dispatchEvent(new Event('input', { bubbles: true }));
  }

  // Phones are saved both with and without "+", and the forms differ too.
  function fitPattern(el, value) {
    if (!el.pattern) return value;
    const pattern = new RegExp(`^(?:${el.pattern})$`);
    return [value, `+${value}`, value.replace(/^\+/, '')].find((v) => pattern.test(v)) || value;
  }

  function fill(values) {
    filling = true;
    Object.entries(values).forEach(([name, value]) => {
      const el = input(name);
      if (!el || !value || el === numberInput) return;  // nothing to offer: keep what is typed
      const text = name === 'phone_number' ? fitPattern(el, String(value)) : String(value);
      setValue(el, text);
      filled.set(el, text);
    });
    filling = false;
  }

  function setVerified(value) {
    const el = input('verified');
    if (!el) return;
    if (el.type === 'checkbox') el.checked = value;
    else el.value = value ? 'true' : 'false';
  }

  function setLock(el, on) {
    el.readOnly = on;
    el.classList.toggle('locked-field', on);
  }

  function lockFilled(keepLocked) {
    locked = [...filled.keys()].filter((el) => el !== passportInput);
    unlockable = locked.filter((el) => !keepLocked.includes(el.name));
    locked.forEach((el) => setLock(el, true));
    showEditButton();
  }

  function unlockAll() {
    locked.forEach((el) => setLock(el, false));
    locked = [];
    unlockable = [];
    showEditButton();
  }

  function showEditButton() {
    if (!editButton) return;
    editButton.disabled = !unlockable.length;
    editButton.textContent = unlockable.some((el) => !el.readOnly) ? gettext("Maydonlarni qulflash") : gettext("Qo'lda o'zgartirish");
  }

  // Another client's address or bank account must never stay on the form.
  function dropFilled() {
    unlockAll();
    filled.forEach((value, el) => { if (el.value === value) setValue(el, ''); });
    filled.clear();
    lookedUp = '';
    if (isContract && recordId) recordId.value = '';
    if (!isSavedRecord) setVerified(false);
  }

  async function getJson(path) {
    const response = await fetch(`/users/api/${path}`);
    if (response.redirected) throw new Error(gettext("Sessiya tugagan. Sahifani yangilab, qayta kiring."));
    return { ok: response.ok, status: response.status, data: await response.json() };
  }

  async function findSaved() {
    if (!config.local || isSavedRecord) return null;
    const { data } = await getJson(config.local + encodeURIComponent(number()));
    if (!data.exists) return null;
    return {
      client_name: data.name, tin_number: data.tin_number, address: data.address,
      passport_series: data.passport_series, passport_number: data.passport_number,
      account_number: data.account_number, mfo: data.mfo, bank_address: data.bank_address,
      phone_number: data.phone_number, email: data.email, head_of_company: data.head_of_company,
      id: data.id, verified: data.verified,
    };
  }

  // Asks soliq.uz and Didox. Returns null when there is nothing to fill in and
  // the operator already knows why, or did not ask.
  async function findOutside(automatic) {
    let query = `tin=${encodeURIComponent(number())}`;
    if (config.passport) {
      query = `kind=${kind}&pinfl=${encodeURIComponent(number())}`;
      // soliq.uz knows only persons who are a YATT, so for a person it is asked only on a click.
      const askSoliq = PASSPORT.test(passport()) && !(automatic && kind === 'person');
      if (askSoliq) query += `&passport_series=${encodeURIComponent(passport())}`;
    }
    const { ok, status, data } = await getJson(`fetch-company/?${query}`);
    if (data.need_passport) {
      if (automatic) return null;
      passportInput.focus();
      const ask = gettext("soliq.uz dan qidirish uchun pasport seriya va raqamini kiriting (AA1234567).");
      notify(isSavedRecord ? ask : `${gettext("Tizimda bunday mijoz yo'q.")} ${ask}`, 'info');
      return null;
    }
    if (status === 404 && kind === 'person') {
      if (automatic) return null;
      throw new Error(gettext("Bu shaxs topilmadi. Ma'lumotlarni qo'lda kiriting."));
    }
    if (!ok) throw new Error(data.error || gettext("Ma'lumot topilmadi."));
    // Never mix a typed or saved bank account with another one from Didox.
    const hasBank = ['account_number', 'mfo'].some((name) => input(name) && input(name).value.trim());
    if (hasBank) ['account_number', 'mfo', 'bank_address'].forEach((name) => delete data[name]);
    if (kind === 'department') data.department = data.client_name;
    return data;
  }

  function labelOf(el) {
    const label = el.id && form.querySelector(`label[for="${el.id}"]`);
    return label ? label.textContent.trim() : el.name;
  }

  // Says what is left to type and puts the cursor in the first such field.
  function whatIsLeft() {
    const names = ['client_name', 'department', 'address', 'account_number', 'mfo', 'bank_address',
      'phone_number', 'head_of_company'];
    const empty = names.map(input).filter((el) => el && el.required && !el.value.trim());
    if (!empty.length) return '';
    empty[0].focus();
    return ` ${interpolate(gettext("Qo'lda kiriting: %s."), [empty.map(labelOf).join(', ')])}`;
  }

  async function lookup(automatic) {
    if (running) return;
    const wanted = number();
    const usedPassport = passport();
    if (!wanted) {
      if (!automatic) notify(config.ask, 'danger');
      return;
    }
    if (lookedUp && wanted !== lookedUp) dropFilled();

    running = true;
    if (fetchButton) fetchButton.disabled = true;
    if (spinner) spinner.style.display = 'inline-block';
    try {
      const saved = await findSaved();
      if (number() !== wanted) return;
      if (saved) {
        unlockAll();
        fill(saved);
        lookedUp = wanted;
        if (isContract && recordId) recordId.value = saved.id;
        setVerified(Boolean(saved.verified));
        if (isContract) lockFilled(config.keepLocked);
        notify(isContract
          ? interpolate(gettext('Mijoz tizimda topildi: %s.'), [saved.client_name || '']) + whatIsLeft()
          : interpolate(gettext("Bu mijoz tizimda bor: %s. Saqlasangiz, ma'lumotlari yangilanadi."), [saved.client_name || '']) + whatIsLeft(),
        'success');
        return;
      }

      const found = await findOutside(automatic);
      if (!found || number() !== wanted) return;
      unlockAll();
      fill(found);
      lookedUp = wanted;
      if (isContract && recordId) recordId.value = '';  // a new client, not the last one found
      setVerified(true);
      if (!isContract) lockFilled([]);
      const warning = found.warning ? ` ${interpolate(gettext('Diqqat, soliq.uz dagi holati: %s.'), [found.warning])}` : '';
      notify(interpolate(gettext("%s dan to'ldirildi: %s."), [found.source, nameInput.value]) + warning + whatIsLeft(), warning ? 'danger' : 'success');
    } catch (error) {
      // A browser's own error text ("Failed to fetch") means nothing to the operator.
      const ours = error.constructor === Error;
      if (!ours) console.error(error);
      notify(ours ? error.message : gettext("Ma'lumot olib bo'lmadi. Internetni tekshirib, qayta urinib ko'ring."), 'danger');
    } finally {
      running = false;
      if (fetchButton) fetchButton.disabled = false;
      if (spinner) spinner.style.display = 'none';
      // Something was typed during the search: search again if it is complete.
      const newPassport = passport() !== usedPassport && PASSPORT.test(passport());
      if (number() !== wanted || newPassport) lookupWhenComplete();
    }
  }

  // Search as soon as the number is complete, but only on a form that is still empty.
  function lookupWhenComplete() {
    if (filling || nameInput.value.trim() || !config.complete.test(number())) return;
    lookup(true);
  }

  numberInput.addEventListener('input', () => {
    if (lookedUp && number() !== lookedUp) dropFilled();
    lookupWhenComplete();
  });
  if (passportInput) {
    passportInput.addEventListener('input', () => { if (PASSPORT.test(passport())) lookupWhenComplete(); });
  }
  if (fetchButton) fetchButton.addEventListener('click', () => lookup(false));

  if (editButton) {
    editButton.addEventListener('click', () => {
      const relock = unlockable.some((el) => !el.readOnly);
      unlockable.forEach((el) => setLock(el, relock));
      showEditButton();
      if (!relock) unlockable[0].focus();
    });
  }

  form.addEventListener('reset', () => {
    unlockAll();
    filled.clear();
    lookedUp = '';
    hiddenAtStart.forEach(([el, value]) => { el.value = value; });
  });

  // The bank follows from the MFO: from clients saved before, or from Didox.
  const mfoInput = input('mfo');
  const bankInput = input('bank_address');
  if (mfoInput && bankInput) {
    let suggested = '';
    mfoInput.addEventListener('input', async () => {
      const mfo = mfoInput.value.trim();
      if (filling || !/^\d{5}$/.test(mfo)) return;
      if (bankInput.value.trim() && bankInput.value !== suggested) return;
      try {
        const { data } = await getJson(`bank-by-mfo/?mfo=${mfo}`);
        if (mfoInput.value.trim() !== mfo || !data.bank_address) return;
        if (bankInput.value.trim() && bankInput.value !== suggested) return;
        suggested = data.bank_address;
        setValue(bankInput, suggested);
      } catch (error) {
        console.error(error);  // only a convenience: the operator can type the bank
      }
    });
  }

  showEditButton();
})();
