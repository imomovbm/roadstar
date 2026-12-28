/* Contract text editor: one row of buttons (contracts/_editor_bar.html) for every .editor-text on the page.
 * It offers only formats that the page, the PDF and the Word file can all show (contracts/clauses.py).
 */
(function () {
  'use strict';

  const STATES = ['bold', 'italic', 'underline', 'strikeThrough', 'superscript', 'subscript', 'insertUnorderedList', 'insertOrderedList', 'justifyLeft', 'justifyCenter', 'justifyRight', 'justifyFull'];
  const KEEP = { B: 'b', STRONG: 'b', I: 'i', EM: 'i', U: 'u', S: 's', STRIKE: 's', DEL: 's', SUP: 'sup', SUB: 'sub' };
  const LINES = /^(P|DIV|H[1-6]|BLOCKQUOTE|TR|SECTION|ARTICLE)$/;
  const run = (command, value = null) => document.execCommand(command, false, value);
  /* After "m²" and Enter the browser forgets that superscript was switched off: keep the letters as they were. */
  const letters = () => STATES.slice(0, 6).map((name) => document.queryCommandState(name));
  const restore = (before) => letters().forEach((on, i) => { if (on !== before[i]) run(STATES[i]); });
  const safe = (text) => text.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');

  /* Text copied from Word, Google Docs or a site: keep its bold, lists and lines, drop its fonts, colours and tables. */
  function clean(node) {
    if (node.nodeType === Node.TEXT_NODE) return safe(node.data.replace(/[ \t]*[\r\n]+[ \t\r\n]*/g, ' '));
    if (node.nodeType !== Node.ELEMENT_NODE || /^(SCRIPT|STYLE|META|TITLE|LINK|IMG|SVG)$/i.test(node.tagName)) return '';
    const style = node.style || {};
    if (/mso-list:\s*ignore/i.test(node.getAttribute('style') || '')) return ''; // Word's own bullet or number
    let inner = wordLists([...node.childNodes]).map((part) => (typeof part === 'string' ? part : clean(part))).join('');
    if (node.tagName === 'BR') return '<br>';
    if (!inner.trim()) return inner && !LINES.test(node.tagName) ? ' ' : '';
    if (node.tagName === 'UL' || node.tagName === 'OL' || node.tagName === 'LI') {
      const tag = node.tagName.toLowerCase();
      return `<${tag}>${inner}</${tag}>`;
    }
    const tags = new Set();
    if (KEEP[node.tagName]) tags.add(KEEP[node.tagName]);
    if (/^(bold|[6-9]00)$/.test(style.fontWeight)) tags.add('b');
    if (/^(normal|[1-4]00)$/.test(style.fontWeight)) tags.delete('b'); // Google Docs wraps everything in such a <b>
    if (style.fontStyle === 'italic') tags.add('i');
    if (/underline/.test(style.textDecoration)) tags.add('u');
    if (/line-through/.test(style.textDecoration)) tags.add('s');
    tags.forEach((tag) => { inner = `<${tag}>${inner}</${tag}>`; });
    if (!LINES.test(node.tagName)) return node.tagName === 'TD' ? `${inner} ` : inner;
    const align = (style.textAlign || node.getAttribute('align') || '').match(/^(center|right)$/);
    return `<div${align ? ` style="text-align:${align[0]}"` : ''}>${inner}</div>`;
  }

  /* Word writes a list as paragraphs with a marker in each: make it a real list again. */
  function wordLists(nodes) {
    const out = [];
    let list = null;
    const close = () => { if (list) out.push(`<${list.tag}>${list.items.join('')}</${list.tag}>`); list = null; };
    nodes.forEach((node) => {
      const marker = node.nodeType === Node.ELEMENT_NODE && node.tagName === 'P' && /mso-list:\s*l\d/i.test(node.getAttribute('style') || '')
        && [...node.querySelectorAll('span')].find((span) => /mso-list:\s*ignore/i.test(span.getAttribute('style') || ''));
      if (marker) {
        const tag = /^\s*[\dA-Za-zА-Яа-я]{1,4}[.)]/.test(marker.textContent) ? 'ol' : 'ul';
        if (list && list.tag !== tag) close();
        list = list || { tag, items: [] };
        list.items.push(`<li>${[...node.childNodes].map(clean).join('').trim()}</li>`);
      } else if (!list || node.nodeType !== Node.TEXT_NODE || node.data.trim()) {
        close();
        out.push(node);
      }
    });
    close();
    return out;
  }

  const bar = document.querySelector('.editor-bar');
  const buttons = [...bar.querySelectorAll('[data-cmd]')];
  const textOf = (node) => (node instanceof Element ? node : node?.parentElement)?.closest('.editor-text') || null;
  let current = null; // the text the buttons work on: the one with the cursor, also while a button has the focus

  const refresh = () => buttons.forEach((button) => {
    if (STATES.includes(button.dataset.cmd)) button.setAttribute('aria-pressed', document.queryCommandState(button.dataset.cmd));
  });

  function act(command) {
    if (!current?.isConnected) current = document.querySelector('.editor-text');
    if (!current) return;
    if (!current.contains(getSelection().anchorNode)) {
      current.focus();
      getSelection().selectAllChildren(current);
      getSelection().collapseToEnd();
    }
    current.focus();
    run('styleWithCSS', false);
    if (command === 'clear') {
      run('removeFormat');
      ['insertUnorderedList', 'insertOrderedList'].forEach((list) => { if (document.queryCommandState(list)) run(list); });
      run('justifyFull');
    } else {
      const before = letters();
      run(command);
      if (STATES.indexOf(command) > 5) restore(before);
    }
    refresh();
  }

  buttons[0].tabIndex = 0;
  buttons.forEach((button) => {
    button.addEventListener('mousedown', (event) => event.preventDefault()); // keep the selection
    button.addEventListener('click', () => act(button.dataset.cmd));
  });

  // One Tab stop for the whole bar, arrows inside it
  bar.addEventListener('keydown', (event) => {
    const step = { ArrowRight: 1, ArrowLeft: -1 }[event.key];
    const now = buttons.indexOf(document.activeElement);
    if (!step || now < 0) return;
    event.preventDefault();
    const next = buttons[(now + step + buttons.length) % buttons.length];
    buttons.forEach((button) => { button.tabIndex = button === next ? 0 : -1; });
    next.focus();
  });

  // Texts come and go in the points editor, so the page listens for all of them.
  let before = null;
  document.addEventListener('beforeinput', (event) => {
    if (textOf(event.target)) before = /^insert(Paragraph|LineBreak)$/.test(event.inputType) ? letters() : null;
  });
  document.addEventListener('input', () => { if (before) { const was = before; before = null; restore(was); } });
  document.addEventListener('paste', (event) => {
    if (!textOf(event.target)) return;
    event.preventDefault();
    const html = event.clipboardData.getData('text/html');
    const words = event.clipboardData.getData('text/plain');
    if (!html) { run('insertText', words); return; }
    const page = new DOMParser().parseFromString(html, 'text/html');
    run('styleWithCSS', false);
    run('insertHTML', clean(page.body).replace(/^<div>(.*)<\/div>$/s, '$1').trim() || safe(words));
  });
  document.addEventListener('drop', (event) => { if (textOf(event.target)) event.preventDefault(); });
  document.addEventListener('selectionchange', () => {
    const text = textOf(getSelection().anchorNode);
    if (!text) return;
    current = text;
    refresh();
  });

  // A text with data-name is sent as a field of its form.
  bar.closest('form').addEventListener('formdata', (event) => {
    event.target.querySelectorAll('.editor-text[data-name]').forEach((text) => event.formData.set(text.dataset.name, text.innerHTML));
  });
  document.execCommand('defaultParagraphSeparator', false, 'div');
}());
