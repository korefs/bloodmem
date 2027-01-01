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
    resetPrompt();
    document.documentElement.lang = pt ? 'pt-BR' : 'en';
    document.title = localized(englishTitle, 'Bloodmem — Memória que fica com você.');
    for (const [el, en] of labels) el.textContent = localized(en, el.dataset.pt);
    language.querySelector('span').textContent = localized('EN', 'PT');
    language.title = localized('Mudar para português', 'Switch to English');
    language.setAttribute('aria-label', localized('EN', 'PT') + ' — ' + language.title);
    nav.setAttribute('aria-label', localized('Main', 'Principal'));
    $('#hero-video').setAttribute('aria-label', localized('Bloodmem demo', 'Demonstração do Bloodmem'));
    $('#features').setAttribute('aria-label', localized('Features', 'Recursos'));
    $('.platforms').setAttribute('aria-label', localized('Platform', 'Plataforma'));
    $('#replay').setAttribute('aria-label', localized('Replay demo', 'Repetir demo'));
    $('#replay').title = $('#replay').getAttribute('aria-label');
  }

  const platform = all('.platforms [aria-pressed]');
  const code = $('#commands');
  const mac = code.textContent;
  const linux = mac.replace('brew install sqlite utf8proc',
    'sudo apt-get update\nsudo apt-get install -y build-essential clang curl git libsqlite3-dev libutf8proc-dev');
  const windows = String.raw`git clone https://github.com/korefs/bloodmem.git
cd bloodmem
python -I .\scripts\update.py
$env:Path = "$env:LOCALAPPDATA\Programs\Bloodmem;$env:Path"
bloodmem version`;
  let selectedPlatform = 0;
  function bindCopy(button, source) {
    const label = button.querySelector('span');
    const english = label.textContent;
    const icon = button.querySelector('use');
    let timer;
    function reset() {
      clearTimeout(timer);
      icon.setAttribute('href', '#copy');
      label.textContent = localized(english, label.dataset.pt);
    }
    button.addEventListener('click', async () => {
      reset();
      try {
        await navigator.clipboard.writeText(source.textContent);
        icon.setAttribute('href', '#check');
        label.textContent = localized('Copied', 'Copiado');
      } catch {
        const preview = source.closest('details');
        if (preview) preview.open = true;
        window.getSelection().selectAllChildren(source);
        label.textContent = localized('Selected', 'Selecionado');
      }
      timer = setTimeout(reset, 2300);
    });
    return reset;
  }
  const resetCode = bindCopy($('#copy-code'), code);
  const resetPrompt = bindCopy($('#copy-prompt'), $('#setup-prompt'));
  function selectPlatform(index) {
    selectedPlatform = index;
    platform.forEach((button, i) => button.setAttribute('aria-pressed', String(i === index)));
    code.textContent = [mac, linux, windows][index];
    if (index === 2) {
      $('#requires').textContent = localized(
        'Windows x64 · Install from PowerShell with Git and Python 3.10+ on PATH.',
        'Windows x64 · Instale pelo PowerShell com Git e Python 3.10+ no PATH.');
    } else if (index === 1) {
      $('#requires').textContent = localized('Ubuntu 24.04 · Tested on Linux x86-64.', 'Ubuntu 24.04 · Testado no Linux x86-64.');
    } else {
      const [el, en] = labels.find(([el]) => el.id === 'requires');
      el.textContent = localized(en, el.dataset.pt);
    }
    resetCode();
  }
  platform.forEach((button, i) => button.addEventListener('click', () => selectPlatform(i)));

  // Both demos are local simulations. The command is only ever rendered as text.
  const modes = all('.modes button');
  const panels = [$('#conversation'), $('#cli')];
  const chat = $('#chat');
  const editor = $('#edit-command');
  const command = $('#command');
  const footer = $('.term-foot');
  let cli = false, saved = command.value;
  const agents = all('.agents a');
  const picker = $('#agent-select');
  const install = $('#copy-agent');
  const installCode = install.querySelector('code');
  for (const link of agents) picker.add(new Option(link.textContent, link.dataset.agent));
  // The general demo crosses agents. A logo starts both sessions in that agent.
  let first = agents[0], second = agents[1];
  let copyTimer;
  function installLabel(done) {
    const label = done ? localized('Copied', 'Copiado') : localized('Copy install command', 'Copiar comando de instalação');
    install.querySelector('use').setAttribute('href', done ? '#check' : '#copy');
    install.setAttribute('aria-label', label + ' — ' + installCode.textContent);
    install.title = label;
  }
  install.addEventListener('click', async () => {
    const text = installCode.textContent;
    try {
      await navigator.clipboard.writeText(text);
      if (text !== installCode.textContent) return;
      installLabel(true);
      clearTimeout(copyTimer);
      copyTimer = setTimeout(() => installLabel(false), 2000);
    } catch {
      window.getSelection().selectAllChildren(installCode);
    }
  });
  function showAgent(i) {
    const active = i === 2 ? second : first;
    picker.value = active.dataset.agent;
    picker.setAttribute('aria-label', localized('Choose agent', 'Escolher agente'));
    $('.agent-picker').hidden = cli;
    $('#term-static').hidden = !cli;
    $('#term-static').textContent = '~/app';
    $('#term-agent').textContent = active.textContent;
    $('#agent-logo').src = active.querySelector('img').src;
    $('#agent-install').hidden = cli;
    installCode.textContent = 'bloodmem install --ide ' + active.dataset.agent;
    installLabel(false);
  }
  picker.addEventListener('change', () => {
    const selected = agents[picker.selectedIndex];
    if (index === 0) first = second = selected;
    else second = selected;
    showStep(index === 0 ? 0 : 2, true, index === 0);
  });
  const output = $('#output');
  const reduced = matchMedia('(prefers-reduced-motion: reduce)');
  const hero = $('.hero');
  const video = $('#hero-video');
  let videoTimer, inView = false;
  function scheduleVideo() {
    clearTimeout(videoTimer);
    if (inView && !document.hidden && !reduced.matches && !navigator.connection?.saveData) {
      videoTimer = setTimeout(() => playVideo(false), 3000);
    }
  }
  const videoObserver = new IntersectionObserver(([entry]) => {
    inView = entry.intersectionRatio >= .5;
    scheduleVideo();
  }, {threshold: .5});
  videoObserver.observe(video);
  document.addEventListener('visibilitychange', scheduleVideo);
  reduced.addEventListener('change', scheduleVideo);
  function playVideo(manual) {
    clearTimeout(videoTimer);
    videoObserver.disconnect();
    document.removeEventListener('visibilitychange', scheduleVideo);
    reduced.removeEventListener('change', scheduleVideo);
    hero.classList.add('show-video');
    if (manual) {
      video.currentTime = 0;
      video.scrollIntoView({block: 'nearest'});
    }
    video.play().catch(error => {
      if (!manual && error.name !== 'AbortError') hero.classList.remove('show-video');
    });
  }
  all('[aria-controls="hero-video"]').forEach(link => link.addEventListener('click', event => {
    if (video.error) return;
    event.preventDefault();
    playVideo(true);
  }));
  video.addEventListener('play', () => clearTimeout(videoTimer));
  video.addEventListener('ended', () => {
    videoTimer = setTimeout(() => hero.classList.remove('show-video'), 5000);
  });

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

  function conversation(i, instant, sequence) {
    chat.setAttribute('aria-busy', 'true');
    chat.replaceChildren();
    chat.className = i === 1 ? 'closed' : '';
    if (!instant) {
      chat.offsetWidth; // Restart the entrance when replacing a session.
      chat.classList.add('enter');
    }
    const playNext = delay => {
      if (!instant && sequence && i < 2) advance = setTimeout(() => showStep(i + 1, true, true), delay);
    };
    if (i === 1) {
      const logo = document.createElement('img');
      logo.src = 'assets/icon.svg';
      logo.alt = '';
      const title = document.createElement('strong');
      title.textContent = localized('Session closed', 'Sessão encerrada');
      const detail = document.createElement('small');
      detail.textContent = localized('1 memory saved in Bloodmem', '1 memória salva no Bloodmem');
      chat.append(logo, title, detail);
      chat.setAttribute('aria-busy', 'false');
      playNext(1900);
      return;
    }

    const lines = i === 0 ? [
      ['request', localized('Remember to run tests with ', 'Lembre de rodar os testes com '), saved],
      ['answer', localized('Got it. I’ll use that for this project.', 'Combinado. Vou usar esse comando neste projeto.')],
      ['memory', localized('Bloodmem saved the test command', 'O Bloodmem salvou o comando de testes')],
      ['exit', localized('Session ending…', 'Encerrando sessão…')]
    ] : [
      ['request', localized('How do I run the tests?', 'Como eu rodo os testes?')],
      ['memory', localized('Bloodmem recalled the command', 'O Bloodmem recuperou o comando') + ' · ' + first.textContent + localized(' · session 01', ' · sessão 01')],
      ['answer', localized('Run this in the project root:', 'Rode na raiz do projeto:')],
      ['shell', '', saved]
    ];
    function writeLine(n) {
      const [kind, text, value = ''] = lines[n];
      const line = document.createElement('p');
      line.className = kind;
      const message = document.createTextNode('');
      const highlight = document.createElement('mark');
      line.append(message);
      chat.append(line);
      let length = instant || kind === 'memory' ? Infinity : 0;
      function type() {
        length += kind === 'request' || kind === 'exit' ? 1 : 2;
        message.data = text.slice(0, length);
        if (value && length > text.length) {
          if (!highlight.parentNode) line.append(highlight);
          highlight.textContent = value.slice(0, length - text.length);
        }
        const more = length < text.length + value.length;
        line.classList.toggle('typing', more);
        if (more) typing = setTimeout(type, 31);
        else if (n === lines.length - 1) {
          chat.setAttribute('aria-busy', 'false');
          playNext(650);
        } else if (instant) writeLine(n + 1);
        else typing = setTimeout(() => writeLine(n + 1), kind === 'memory' && i === 0 ? 1400 : 470);
      }
      type();
    }
    writeLine(0);
  }

  function stopDemo() {
    clearTimeout(typing);
    clearTimeout(advance);
  }

  function showStep(i, animate = true, sequence = false) {
    stopDemo();
    editor.hidden = true;
    footer.hidden = false;
    panels[0].hidden = chat.hidden = $('#edit').hidden = cli;
    panels[1].hidden = output.hidden = $('#step-count').hidden = !cli;
    modes.forEach((mode, n) => mode.setAttribute('aria-pressed', String(n === Number(cli))));
    const steps = panels[Number(cli)].querySelectorAll('button');
    const instant = !animate || reduced.matches;
    showAgent(i);
    $('#term-title').textContent = cli ? 'CLI' : localized('Session ', 'Sessão ') + (i === 2 ? '02' : '01');
    index = i;
    steps.forEach((button, n) => button.setAttribute('aria-pressed', String(n === i)));
    $('#next span').textContent = i === 2 ? localized('Replay', 'Repetir') :
      cli ? localized('Next step', 'Próximo') : i === 0 ? localized('Close', 'Fechar') : localized('New session', 'Nova sessão');
    if (!cli) return conversation(i, instant, sequence);
    $('#step-count').textContent = '0' + (i + 1) + ' / 03';
    renderCLI(i, instant, sequence, steps.length);
  }

  function renderCLI(i, instant, sequence, count) {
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
      if (!instant && sequence && i < count - 1) {
        advance = setTimeout(() => showStep(i + 1, true, true), 3400);
      }
    }
    render();
  }
  // Play once when the terminal first comes into view. Manual steps stay put.
  const observer = new IntersectionObserver(entries => {
    if (entries.some(entry => entry.intersectionRatio >= .55)) {
      observer.disconnect();
      showStep(0, true, true);
    }
  }, {threshold: .55});
  observer.observe($('.terminal'));
  $('#demo').addEventListener('click', () => observer.disconnect());
  modes.forEach((mode, i) => mode.addEventListener('click', () => {
    cli = i === 1;
    showStep(0, true, true);
  }));
  panels.forEach(panel => panel.querySelectorAll('button').forEach((step, i) =>
    step.addEventListener('click', () => showStep(i))));
  $('#next').addEventListener('click', () => showStep((index + 1) % 3, true, index === 2));
  $('#replay').addEventListener('click', () => showStep(0, true, true));
  all('a[href="#demo"]').forEach(link => link.addEventListener('click', () => {
    observer.disconnect();
    cli = false;
    first = link.dataset.agent ? link : agents[0];
    second = link.dataset.agent ? link : agents[1];
    showStep(0, true, true);
  }));
  $('#edit').addEventListener('click', () => {
    stopDemo();
    $('.agent-picker').hidden = true;
    $('#term-static').hidden = false;
    $('#term-static').textContent = 'Bloodmem';
    $('#term-title').textContent = 'Demo';
    chat.hidden = footer.hidden = true;
    editor.hidden = false;
    command.value = saved;
    command.focus({preventScroll:true});
    command.select();
  });
  function cancelEdit() {
    showStep(index, false);
    $('#edit').focus();
  }
  $('#cancel').addEventListener('click', cancelEdit);
  editor.addEventListener('keydown', e => { if (e.key === 'Escape') cancelEdit(); });
  editor.addEventListener('submit', e => {
    e.preventDefault();
    if (!command.value.trim()) {
      command.value = '';
      command.reportValidity();
      return;
    }
    saved = command.value.trim();
    showStep(0, true, true);
    $('#next').focus({preventScroll:true});
  });
  reduced.addEventListener('change', () => { if (editor.hidden) showStep(index, false); });
  function refresh() {
    translate();
    selectPlatform(selectedPlatform);
    if (editor.hidden) showStep(index, false);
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
