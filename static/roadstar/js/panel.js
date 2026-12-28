/* The admin panel: a "make a password" button beside the field of a new password. */
(function () {
  'use strict';

  // No l, o, i, 0 and 1: passwords are often read out over the phone or copied by hand.
  const LETTERS = 'abcdefghjkmnpqrstuvwxyz';
  const SIGNS = `${LETTERS}23456789`;

  function pick(signs) {
    // Numbers above the last whole multiple would make the first signs more likely.
    const limit = 256 - (256 % signs.length);
    let byte;
    do { [byte] = crypto.getRandomValues(new Uint8Array(1)); } while (byte >= limit);
    return signs[byte % signs.length];
  }
  // Three groups of four, such as "kamt-7xp4-hq9r". The first is letters only, so it never is just digits.
  const make = () => [LETTERS, SIGNS, SIGNS].map((signs) => Array.from({ length: 4 }, () => pick(signs)).join('')).join('-');

  document.querySelectorAll('[data-make-password]').forEach((button) => button.addEventListener('click', () => {
    const input = document.getElementById(button.dataset.makePassword);
    if (input.type === 'password') input.parentElement.querySelector('[data-show-password]').click();
    input.value = make();
    input.dispatchEvent(new Event('input', { bubbles: true }));
    input.dispatchEvent(new Event('change', { bubbles: true }));
    window.RS.touch();
  }));
}());
