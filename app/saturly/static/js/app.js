/* Общий скрипт сайта: тема, поиск, мелкая интерактивность.
   Никакого фреймворка — страницы приходят с сервера готовыми. */

(function () {
  'use strict';

  // --- Тема ---
  var toggle = document.getElementById('theme-toggle');
  if (toggle) {
    toggle.addEventListener('click', function () {
      var root = document.documentElement;
      var next = root.dataset.theme === 'light' ? 'dark' : 'light';
      root.dataset.theme = next;
      try { localStorage.setItem('saturly-theme', next); } catch (e) {}
      var meta = document.querySelector('meta[name="theme-color"]');
      if (meta) meta.setAttribute('content', next === 'light' ? '#f6f7fb' : '#0a0e17');
    });
  }

  // Другая вкладка сменила тему — подхватываем.
  window.addEventListener('storage', function (e) {
    if (e.key === 'saturly-theme' && e.newValue) document.documentElement.dataset.theme = e.newValue;
  });

  // --- Поиск ---
  var input = document.getElementById('search-input');
  var box = document.getElementById('search-results');
  if (input && box) {
    var timer = null;
    var lastQuery = '';

    function hide() { box.hidden = true; box.innerHTML = ''; }

    function render(data, query) {
      var html = '';
      if (data.athlete) {
        html += '<a href="/athletes/' + data.athlete.athlete_id + '">' +
                'Athlete <strong>' + data.athlete.athlete_id + '</strong>' +
                '<span class="hint"> — open profile</span></a>';
      }
      (data.events || []).forEach(function (e) {
        var sub = [e.location, e.country].filter(Boolean).join(', ');
        html += '<a href="/events/' + e.slug + '">' + escapeHtml(e.name) +
                (e.series === 2 ? ' <span class="chip violet">juniors</span>' : '') +
                (sub ? '<div class="hint">' + escapeHtml(sub) + '</div>' : '') + '</a>';
      });
      if (!html) html = '<div style="padding:.7rem .8rem" class="hint">Nothing found for “' + escapeHtml(query) + '”</div>';
      box.innerHTML = html;
      box.className = 'search-results';
      box.hidden = false;
    }

    input.addEventListener('input', function () {
      var q = input.value.trim();
      if (timer) clearTimeout(timer);
      if (q.length < 2) { hide(); return; }
      timer = setTimeout(function () {
        if (q === lastQuery) return;
        lastQuery = q;
        fetch('/api/search?q=' + encodeURIComponent(q))
          .then(function (r) { return r.json(); })
          .then(function (d) { render(d, q); })
          .catch(hide);
      }, 180);
    });

    input.addEventListener('keydown', function (e) {
      if (e.key === 'Escape') { hide(); input.blur(); }
      if (e.key === 'Enter') {
        var first = box.querySelector('a');
        if (first) { window.location.href = first.getAttribute('href'); }
      }
    });

    document.addEventListener('click', function (e) {
      if (!e.target.closest('#search')) hide();
    });
  }

  // Быстрый доступ к поиску с клавиатуры.
  document.addEventListener('keydown', function (e) {
    if (e.key === '/' && document.activeElement === document.body && input) {
      e.preventDefault();
      input.focus();
    }
  });

  function escapeHtml(s) {
    return String(s).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }

  // --- Формы-фильтры: отправляем сразу при выборе ---
  document.querySelectorAll('form[data-autosubmit] select, form[data-autosubmit] input[type=radio]')
    .forEach(function (el) {
      el.addEventListener('change', function () { el.form.submit(); });
    });

  // --- Раскрывающиеся блоки с запоминанием состояния ---
  document.querySelectorAll('details[data-remember]').forEach(function (d) {
    var key = 'saturly-open-' + d.dataset.remember;
    try {
      if (localStorage.getItem(key) === '1') d.open = true;
    } catch (e) {}
    d.addEventListener('toggle', function () {
      try { localStorage.setItem(key, d.open ? '1' : '0'); } catch (e) {}
    });
  });

  window.saturly = { escapeHtml: escapeHtml };
})();
