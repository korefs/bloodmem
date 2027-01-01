(() => {
  const $ = selector => document.querySelector(selector);
  const all = selector => [...document.querySelectorAll(selector)];
  const menu = $('#menu');
  const nav = $('#navigation');
  function toggleMenu(open) {
    menu.setAttribute('aria-expanded', String(open));
    nav.classList.toggle('open', open);
    menu.querySelector('path').setAttribute('d', open ? 'M5 5l14 14M19 5 5 19' : 'M3 8h18M3 16h18');
  }
  menu.addEventListener('click', () => toggleMenu(!nav.classList.contains('open')));
  document.addEventListener('click', e => { if (!menu.contains(e.target)) toggleMenu(false); });
  document.addEventListener('keydown', e => {
    if (e.key === 'Escape' && nav.classList.contains('open')) {
      toggleMenu(false);
      menu.focus();
    }
  });

  let pt = false;
  const localized = (en, br) => pt ? br : en;
  const language = $('#language');
  const labels = all('[data-pt]').map(el => [el, el.textContent]);
  const englishTitle = document.title;
  function translate() {
    document.documentElement.lang = pt ? 'pt-BR' : 'en';
    document.title = localized(englishTitle, 'Bloodmem — Memória local persistente para agentes de IA');
    for (const [el, en] of labels) el.textContent = localized(en, el.dataset.pt);
    language.querySelector('span').textContent = localized('EN', 'PT');
    language.title = localized('Mudar para português', 'Switch to English');
    language.setAttribute('aria-label', localized('EN', 'PT') + ' — ' + language.title);
    nav.setAttribute('aria-label', localized('Main', 'Principal'));
    $('#features').setAttribute('aria-label', localized('Features', 'Recursos'));
    $('.platforms').setAttribute('aria-label', localized('Platform', 'Plataforma'));
    $('#replay').setAttribute('aria-label', localized('Replay demo', 'Repetir demo'));
    $('#replay').title = $('#replay').getAttribute('aria-label');
    document.dispatchEvent(new Event('languagechange'));
  }

  const platform = all('.platforms [aria-pressed]');
  const code = $('#commands');
  const mac = code.textContent;
  const linux = mac.replace('brew install sqlite utf8proc',
    'sudo apt-get update\nsudo apt-get install -y build-essential clang curl git libsqlite3-dev libutf8proc-dev');
  let ubuntu = false;
  let copied;
  const copyButton = $('#copy-code');
  function copyState(done) {
    copyButton.querySelector('use').setAttribute('href', done ? '#check' : '#copy');
    copyButton.querySelector('span').textContent = done ? localized('Copied', 'Copiado') : localized('Copy', 'Copiar');
  }
  function selectPlatform(useLinux) {
    ubuntu = useLinux;
    platform[0].setAttribute('aria-pressed', String(!ubuntu));
    platform[1].setAttribute('aria-pressed', String(ubuntu));
    code.textContent = ubuntu ? linux : mac;
    if (ubuntu) {
      $('#requires').textContent = localized('Ubuntu 24.04 · Tested on Linux x86-64.', 'Ubuntu 24.04 · Testado no Linux x86-64.');
    } else {
      const [el, en] = labels.find(([el]) => el.id === 'requires');
      el.textContent = localized(en, el.dataset.pt);
    }
    clearTimeout(copied);
    copyState(false);
  }
  platform.forEach((button, i) => button.addEventListener('click', () => selectPlatform(i === 1)));
  copyButton.addEventListener('click', async () => {
    clearTimeout(copied);
    try {
      await navigator.clipboard.writeText(code.textContent);
      copyState(true);
    } catch {
      const selection = window.getSelection();
      selection.selectAllChildren(code);
      copyButton.querySelector('span').textContent = localized('Selected', 'Selecionado');
    }
    copied = setTimeout(() => copyState(false), 2300);
  });

  // This is a scripted CLI walkthrough. Commands and return values mirror
  // the example run on an empty database. No user data leaves the page.
  const steps = all('.steps button');
  const output = $('#output');
  const reduced = matchMedia('(prefers-reduced-motion: reduce)');
  let index = 0, typing = 0, advance = 0;
  function walkthrough() {
    const title = localized('Café menu', 'Cardápio do café');
    const policy = n => localized('Cache for ' + n + ' minutes.', 'Cache por ' + n + ' minutos.');
    const save = (session, n) => ['mem_save', {
      session_id: session, title, content: policy(n), topic_key: 'cache/menu'
    }];
    return [
      [
        ['mem_session_start', { id:'s1', project:'shop' }],
        save('s1', 15),
        ['#', localized('Saved as observation #1', 'Salvo como registro #1')],
        ['mem_session_end', { id:'s1' }]
      ],
      [
        ['mem_session_start', { id:'s2', project:'shop' }],
        ['mem_search', { project:'shop', query:'cafe' }],
        ['#', localized('1 match', '1 resultado') + ' · ' + title + ' — ' + policy(15)]
      ],
      [
        save('s2', 5),
        ['#', localized('Updated observation #1', 'Registro #1 atualizado')],
        ['mem_versions', { id:1 }],
        ['#', localized('Previous version', 'Versão anterior') + ' — ' + policy(15)]
      ]
    ];
  }

  function showStep(i, animate = true, sequence = false) {
    clearTimeout(typing);
    clearTimeout(advance);
    index = i;
    steps.forEach((button, n) => button.setAttribute('aria-pressed', String(n === i)));
    $('#step-count').textContent = '0' + (i + 1) + ' / 03';
    $('#next span').textContent = i === 2 ? localized('Restart', 'Reiniciar') : localized('Next step', 'Próximo');
    const tokens = [];
    for (const [operation, args] of walkthrough()[i]) {
      if (operation === '#') tokens.push(['result', '# ' + args + '\n\n']);
      else tokens.push(['prompt', '$ '], ['', 'bin/bloodmem memory.db '], ['cmd', operation],
        ['value', " '" + JSON.stringify(args) + "'\n\n"]);
    }
    const cursor = document.createElement('span');
    cursor.className = 'cursor';
    output.replaceChildren();
    const nodes = tokens.map(([className]) => {
      const node = document.createElement('span');
      node.className = className;
      output.append(node);
      return node;
    });
    const instant = !animate || reduced.matches;
    const start = performance.now();
    function render() {
      let remaining = instant ? Infinity : Math.floor((performance.now() - start) / 9) + 1;
      for (const [n, [, text]] of tokens.entries()) {
        if (nodes[n].textContent.length < text.length) nodes[n].textContent = text.slice(0, remaining);
        remaining -= text.length;
        if (remaining < 0) {
          nodes[n].after(cursor);
          typing = setTimeout(render, 24);
          return;
        }
      }
      cursor.remove();
      if (!instant && sequence && i < steps.length - 1) {
        advance = setTimeout(() => showStep(i + 1, true, true), 3400);
      }
    }
    render();
  }
  steps.forEach((step, i) => step.addEventListener('click', () => showStep(i)));
  $('#next').addEventListener('click', () => showStep((index + 1) % 3));
  $('#replay').addEventListener('click', () => showStep(0, true, true));
  all('a[href="#demo"]').forEach(link => link.addEventListener('click', () => showStep(0, true, true)));
  reduced.addEventListener('change', () => showStep(index, false));
  function refresh() {
    translate();
    selectPlatform(ubuntu);
    showStep(index, false);
  }
  language.hidden = false;
  language.addEventListener('click', () => {
    pt = !pt;
    refresh();
    try { localStorage.setItem('bloodmem.lang', document.documentElement.lang); } catch {}
  });
  try { pt = localStorage.getItem('bloodmem.lang') === 'pt-BR'; } catch {}
  refresh();
})();
