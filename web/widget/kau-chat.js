/* 한국항공대 공지 챗봇 위젯 (다른 페이지에 붙일 수 있게 이 파일 하나 + kau-chat.css 로 분리)
 *
 * 쓰는 법
 *   <link rel="stylesheet" href="https://챗봇서버/widget/kau-chat.css">
 *   <script src="https://챗봇서버/widget/kau-chat.js"></script>
 *   <script>
 *     KauChat.mount('#chat', { api: 'https://챗봇서버' });   // 페이지 안에 채팅창을 펼쳐 놓기
 *     KauChat.popup({ api: 'https://챗봇서버' });            // 오른쪽 아래 아이콘 -> 누르면 팝업
 *   </script>
 * api 를 비우면 이 파일을 준 서버를 그대로 쓴다.
 */
(function () {
  var EXAMPLES = ['기말 강의평가 언제까지야?', '휴학 신청 방법 알려줘', '복수전공 신청 기간', '기숙사 입사 모집'];

  function esc(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }
  function el(tag, cls, html) {
    var e = document.createElement(tag);
    if (cls) e.className = cls;
    if (html != null) e.innerHTML = html;
    return e;
  }
  var scriptBase = (function () {
    var s = document.currentScript;
    return s ? s.src.replace(/\/widget\/kau-chat\.js.*$/, '') : '';
  })();

  function Chat(root, opt) {
    opt = opt || {};
    var api = (opt.api != null && opt.api !== '' ? opt.api : scriptBase).replace(/\/$/, '');
    var history = [];
    root.classList.add('kc', 'kc-kau-light'); // 학교 라이트 테마
    root.innerHTML = '';

    var head = el('div', 'kc-head',
      '<div class="kc-logo">KAU</div><div><div class="kc-title">항공대 공지 도우미</div>' +
      '<div class="kc-sub">학교 공지사항에서 찾아 답해요</div></div>');
    if (opt.onClose) {
      var x = el('button', 'kc-close', '×');
      x.setAttribute('aria-label', '닫기');
      x.onclick = opt.onClose;
      head.appendChild(x);
    }
    var log = el('div', 'kc-log');
    var form = el('form', 'kc-form');
    var input = el('input', 'kc-input');
    input.placeholder = '궁금한 것을 물어보세요 (예: 휴학 신청 기간)';
    input.maxLength = 300;
    var btn = el('button', 'kc-send', '보내기');
    btn.type = 'submit';
    form.appendChild(input);
    form.appendChild(btn);
    root.appendChild(head);
    root.appendChild(log);
    root.appendChild(form);

    var hello = el('div', 'kc-msg kc-bot',
      '안녕하세요! 항공대 <b>일반공지·학사공지</b>에서 찾아서 답해 드려요. 답 아래의 원문 링크도 꼭 확인해 주세요.');
    var chips = el('div', 'kc-chips');
    EXAMPLES.forEach(function (q) {
      var c = el('button', 'kc-chip', esc(q));
      c.type = 'button';
      c.onclick = function () { ask(q); };
      chips.appendChild(c);
    });
    log.appendChild(hello);
    log.appendChild(chips);

    function scroll() { log.scrollTop = log.scrollHeight; }

    function fmtAnswer(t) {
      return esc(t)
        .replace(/\*\*(.+?)\*\*/g, '<b>$1</b>')
        .replace(/\[(\d+)\]/g, '<sup class="kc-ref">$1</sup>')
        .replace(/\n/g, '<br>');
    }

    function render(box, r) {
      var html = '<div class="kc-text">' + fmtAnswer(r.answer) + '</div>';
      if (r.sources && r.sources.length) {
        html += '<div class="kc-srcs"><div class="kc-cap">원문 보기</div>';
        r.sources.forEach(function (s) {
          html += '<a class="kc-src" href="' + esc(s.url) + '" target="_blank" rel="noopener">' +
            (s.n ? '<span class="kc-num">' + s.n + '</span>' : '') +
            '<span class="kc-st">' + esc(s.title) + '</span>' +
            '<span class="kc-sd">' + esc(s.board) + ' · ' + esc(s.date) + (s.kind !== 'text' ? ' · 그림 공지' : '') + '</span></a>';
        });
        html += '</div>';
      }
      if (r.image_notices && r.image_notices.length) {
        html += '<div class="kc-imgs"><div class="kc-cap">그림 공지예요, 원문을 확인하세요</div>';
        r.image_notices.forEach(function (s) {
          html += '<a class="kc-src kc-img" href="' + esc(s.url) + '" target="_blank" rel="noopener">' +
            '<span class="kc-num">그림</span><span class="kc-st">' + esc(s.title) + '</span>' +
            '<span class="kc-sd">' + esc(s.board) + ' · ' + esc(s.date) + '</span></a>';
        });
        html += '</div>';
      }
      if (opt.showCost && r.usage) {
        html += '<div class="kc-cost">토큰 ' + r.usage.input_tokens + '+' + r.usage.output_tokens +
          ' · 약 ' + r.usage.cost_krw + '원 · ' + r.seconds + '초</div>';
      }
      box.innerHTML = html;
    }

    function addFeedback(box, q, r) {
      var row = el('div', 'kc-fb', '<span class="kc-fbq">답이 도움이 됐나요?</span>' +
        '<button type="button" class="kc-fbb" data-r="up" aria-label="도움이 됐어요">👍</button>' +
        '<button type="button" class="kc-fbb" data-r="down" aria-label="틀렸거나 아쉬워요">👎</button>');
      box.appendChild(row);
      function send(rating, comment) {
        fetch(api + '/api/feedback', {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ rating: rating, comment: comment || '', question: q, answer: r.answer || '', kind: r.kind || '',
            sources: (r.sources || []).map(function (s) { return s.title; }) })
        }).catch(function () {});
      }
      row.onclick = function (e) {
        var b = e.target.closest('.kc-fbb'); if (!b) return;
        var rating = b.getAttribute('data-r');
        if (rating === 'up') { send('up'); row.innerHTML = '<span class="kc-fbq">고마워요! 기록했어요.</span>'; return; }
        row.innerHTML = '<input class="kc-fbi" maxlength="200" placeholder="어떤 점이 틀렸나요? (선택)">' +
          '<button type="button" class="kc-fbb kc-fbs">보내기</button>';
        var inp = row.querySelector('.kc-fbi');
        row.querySelector('.kc-fbs').onclick = function () {
          send('down', inp.value); row.innerHTML = '<span class="kc-fbq">알려 줘서 고마워요. 더 나아지게 할게요.</span>';
        };
        row.onclick = null; inp.focus();
      };
    }

    function ask(q) {
      q = (q || '').trim();
      if (!q || btn.disabled) return;
      if (chips.parentNode) chips.parentNode.removeChild(chips);
      log.appendChild(el('div', 'kc-msg kc-me', esc(q)));
      var box = el('div', 'kc-msg kc-bot', '<span class="kc-dots"><i></i><i></i><i></i></span>');
      log.appendChild(box);
      scroll();
      input.value = '';
      btn.disabled = true;
      var payload = JSON.stringify({ question: q, history: history.slice(-4) });
      var done = function (r) {
        render(box, r);
        if (!(r.kind === 'offtopic' || r.kind === 'blocked' || r.error)) addFeedback(box, q, r);
        history.push({ role: 'user', content: q }, { role: 'assistant', content: r.answer });
      };
      var fail = function (e) {
        box.innerHTML = '<div class="kc-text">' + esc((e && e.message) || '연결에 실패했어요. 잠시 후 다시 시도해 주세요.') + '</div>';
      };
      var finish = function () { btn.disabled = false; input.focus(); scroll(); };
      // 글자가 만들어지는 대로 보여 주는 방식(스트리밍). 브라우저가 지원하지 않으면 한 번에 받는 방식으로 대신한다
      var canStream = window.fetch && window.TextDecoder && window.ReadableStream;
      (canStream ? streamAsk(payload, box) : plainAsk(payload)).then(done).catch(fail).then(finish);
    }

    function plainAsk(payload) {
      return fetch(api + '/api/chat', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: payload })
        .then(function (res) {
          return res.json().then(function (j) { if (!res.ok) throw new Error(j.error || '오류'); return j; });
        });
    }

    function streamAsk(payload, box) {
      return fetch(api + '/api/chat/stream', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: payload })
        .then(function (res) {
          if (!res.ok || !res.body) { return res.json().then(function (j) { throw new Error(j.error || '오류'); }); }
          var reader = res.body.getReader(), dec = new TextDecoder('utf-8'), buf = '', text = '', final = null, failMsg = null;
          function handle(block) {
            var ev = (block.match(/^event: (.*)$/m) || [])[1], dl = (block.match(/^data: (.*)$/m) || [])[1];
            if (!ev || !dl) return;
            var d = JSON.parse(dl);
            if (ev === 'delta') {
              text += d.text;
              box.innerHTML = '<div class="kc-text">' + fmtAnswer(text) + '</div>';
              scroll();
            } else if (ev === 'final') { final = d; }
            else if (ev === 'error') { failMsg = d.error || '오류'; }
          }
          function pump() {
            return reader.read().then(function (x) {
              if (x.value) buf += dec.decode(x.value, { stream: !x.done });
              var parts = buf.split('\n\n'); buf = parts.pop();
              parts.forEach(handle);
              if (!x.done) return pump();
              if (buf.trim()) handle(buf);
              if (failMsg) throw new Error(failMsg);
              if (!final) throw new Error('답을 끝까지 받지 못했어요. 다시 물어봐 주세요.');
              return final;  // 마지막에 근거 카드·검증 문구가 붙은 완성본으로 바꿔 그린다
            });
          }
          return pump();
        });
    }

    form.onsubmit = function (e) { e.preventDefault(); ask(input.value); };
    this.ask = ask;
    this.focus = function () { input.focus(); };
  }

  window.KauChat = {
    mount: function (target, opt) {
      var root = typeof target === 'string' ? document.querySelector(target) : target;
      return new Chat(root, opt);
    },
    popup: function (opt) {
      opt = opt || {};
      var panel = el('div', 'kc-pop');
      var fab = el('button', 'kc-fab',
        '<svg viewBox="0 0 24 24" width="28" height="28" aria-hidden="true"><path fill="currentColor" d="M4 4h16a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H9l-4.5 3.5V18H4a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2zm3 6.5a1.5 1.5 0 1 0 0 .01zm5 0a1.5 1.5 0 1 0 0 .01zm5 0a1.5 1.5 0 1 0 0 .01z"/></svg>');
      fab.setAttribute('aria-label', '공지 도우미 열기');
      document.body.appendChild(panel);
      document.body.appendChild(fab);
      var chat = null;
      function toggle(open) {
        panel.classList.toggle('kc-open', open);
        fab.classList.toggle('kc-hide', open);
        if (open) {
          if (!chat) chat = new Chat(panel, Object.assign({}, opt, { onClose: function () { toggle(false); } }));
          chat.focus();
        }
      }
      fab.onclick = function () { toggle(true); };
      return { open: function () { toggle(true); }, close: function () { toggle(false); } };
    }
  };
})();
