/* Products list: "Arxivga olish" and "Sotuvga qaytarish" without leaving the page.
 * The picture drives out of its row while the server is asked, then the list is loaded again with the
 * same search and page. The message has a button that takes the step back.
 * Without this file the same button sends an ordinary form.
 */
(function () {
  'use strict';
  const { RS } = window;
  const calm = matchMedia('(prefers-reduced-motion: reduce)');
  const pause = (ms) => new Promise((resolve) => { setTimeout(resolve, ms); });

  // the pictures drive in only once
  setTimeout(() => document.documentElement.classList.add('is-settled'), 1700);

  async function send(action, token) {
    const body = new FormData();
    body.set('csrfmiddlewaretoken', token);
    const response = await fetch(action, { method: 'POST', body, redirect: 'manual' });
    if (response.type !== 'opaqueredirect') throw new Error(`answer ${response.status}`);
  }

  async function move(action, token, undo) {
    const row = document.querySelector(`form[data-archive][action="${action}"]`)?.closest('tr');
    row?.classList.add('is-leaving');
    try {
      await Promise.all([send(action, token), row && !calm.matches ? pause(520) : null]);
    } catch (error) {
      row?.classList.remove('is-leaving');
      RS.toast(gettext("Saqlanmadi. Internetni tekshirib, qayta urinib ko'ring."), 'danger');
      return;
    }
    try {
      const page = await RS.reload(location.href);
      page.querySelectorAll('#toasts .toast-note > div').forEach((message) => {
        const note = RS.toast(message.textContent, 'success');
        if (!undo) return;
        const button = RS.el('button', { type: 'button', className: 'undo', textContent: gettext('Qaytarish') });
        button.addEventListener('click', () => { note.remove(); move(action, token, false); }, { once: true });
        note.lastElementChild.before(button);
      });
      if (document.activeElement === document.body) document.getElementById('main').focus({ preventScroll: true });
    } catch (error) {
      location.reload(); // for example, signed out in another window
    }
  }

  document.addEventListener('submit', (event) => {
    const form = event.target.closest('form[data-archive]');
    if (!form) return;
    event.preventDefault();
    event.stopImmediatePropagation();
    move(form.getAttribute('action'), form.elements.csrfmiddlewaretoken.value, true);
  }, true);
}());
