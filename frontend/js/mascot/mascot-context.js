/* ============================================================
   CineMind Living Mascot - context
   Owns the single persistent DOM instance, sizing and mode flags.
   ============================================================ */
(function () {
  'use strict';

  const CLMS = (window.CLMS = window.CLMS || {});
  const config = CLMS.config;
  const ctx = (CLMS.context = {});

  const els = (ctx.els = {});
  let mounted = false;
  let facingLeft = false;

  ctx.mode = 'auth';
  ctx.chatOpen = false;
  ctx.reducedMotion = false;

  function pctX(px) {
    return ((px / config.VIEW_W) * 100).toFixed(3) + '%';
  }

  function pctY(px) {
    return ((px / config.VIEW_H) * 100).toFixed(3) + '%';
  }

  function positionBox(el, x, y, w, h) {
    el.style.left = pctX(x);
    el.style.top = pctY(y);
    el.style.width = pctX(w);
    el.style.height = pctY(h);
  }

  function buildFace() {
    const face = config.FACE;
    positionBox(
      els.eyeL,
      face.eyes.left.cx - face.eyes.left.rx,
      face.eyes.left.cy - face.eyes.left.ry,
      face.eyes.left.rx * 2,
      face.eyes.left.ry * 2
    );
    positionBox(
      els.eyeR,
      face.eyes.right.cx - face.eyes.right.rx,
      face.eyes.right.cy - face.eyes.right.ry,
      face.eyes.right.rx * 2,
      face.eyes.right.ry * 2
    );
    positionBox(
      els.lidL,
      face.eyes.left.cx - face.eyes.left.rx,
      face.eyes.left.cy - face.eyes.left.ry,
      face.eyes.left.rx * 2,
      face.eyes.left.ry * 2
    );
    positionBox(
      els.lidR,
      face.eyes.right.cx - face.eyes.right.rx,
      face.eyes.right.cy - face.eyes.right.ry,
      face.eyes.right.rx * 2,
      face.eyes.right.ry * 2
    );
    positionBox(
      els.mouth,
      face.mouth.cx - face.mouth.w / 2,
      face.mouth.cy - face.mouth.h / 2,
      face.mouth.w,
      face.mouth.h
    );
  }

  function build() {
    if (mounted) return;

    const root = document.createElement('div');
    root.id = 'clmsRoot';
    root.className = 'clms-root clms-mode-auth';
    root.setAttribute('aria-hidden', 'true');
    root.innerHTML =
      '<div class="clms-bot" data-state="idle" data-expression="idle" data-emote="none">' +
        '<span class="clms-shadow"></span>' +
        '<div class="clms-flip">' +
          '<div class="clms-body">' +
            '<img class="clms-sprite" alt="" draggable="false" decoding="async" />' +
            '<span class="clms-face">' +
              '<span class="clms-eye clms-eye-l"></span>' +
              '<span class="clms-eye clms-eye-r"></span>' +
              '<span class="clms-lid clms-lid-l"></span>' +
              '<span class="clms-lid clms-lid-r"></span>' +
              '<span class="clms-mouth"></span>' +
            '</span>' +
          '</div>' +
        '</div>' +
        '<span class="clms-emote"></span>' +
      '</div>';

    const sprite = root.querySelector('.clms-sprite');
    sprite.addEventListener('error', function () {
      if (!config.ASSET_FALLBACK || sprite.dataset.fallbackApplied) return;
      sprite.dataset.fallbackApplied = '1';
      sprite.src = config.ASSET_FALLBACK;
    });
    sprite.src = config.ASSET;

    els.root = root;
    els.bot = root.querySelector('.clms-bot');
    els.flip = root.querySelector('.clms-flip');
    els.body = root.querySelector('.clms-body');
    els.sprite = root.querySelector('.clms-sprite');
    els.emote = root.querySelector('.clms-emote');
    els.eyeL = root.querySelector('.clms-eye-l');
    els.eyeR = root.querySelector('.clms-eye-r');
    els.lidL = root.querySelector('.clms-lid-l');
    els.lidR = root.querySelector('.clms-lid-r');
    els.mouth = root.querySelector('.clms-mouth');

    buildFace();
    document.body.appendChild(root);
    mounted = true;
    refreshSize();
    setFacing(false);
  }

  function computeSize(mode) {
    const vw = window.innerWidth || document.documentElement.clientWidth || 0;
    const vh = window.innerHeight || document.documentElement.clientHeight || 0;

    if (mode === 'auth') {
      const byWidth = (vw * config.SIZE.auth.vw) / config.ASPECT;
      const byHeight = vh * config.SIZE.auth.vh;
      let h = Math.min(config.SIZE.auth.maxH, byHeight, byWidth);
      // Keep the auth-screen mascot in the empty margins on phones so it
      // never covers the gateway controls.
      if (vw <= 480) h = Math.min(h, 132);
      else if (vw <= 760) h = Math.min(h, 150);
      h = Math.max(config.SIZE.auth.minH, h);
      return { w: h * config.ASPECT, h: h };
    }

    const s = config.SIZE.companion;
    const h = vw <= 760 ? s.mobileH : vw <= 1080 ? s.tabletH : s.desktopH;
    return { w: h * config.ASPECT, h: h };
  }

  function refreshSize() {
    if (!mounted) return;
    const size = computeSize(ctx.mode);
    els.bot.style.setProperty('--clms-w', size.w.toFixed(2) + 'px');
    els.bot.style.setProperty('--clms-h', size.h.toFixed(2) + 'px');
    els.bot.style.width = size.w.toFixed(2) + 'px';
    els.bot.style.height = size.h.toFixed(2) + 'px';
    ctx.width = size.w;
    ctx.height = size.h;
  }

  function detectReducedMotion() {
    const mq = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)');
    ctx.reducedMotion = !!(mq && mq.matches);
    return mq;
  }

  function setMode(mode, options) {
    ctx.mode = mode === 'companion' ? 'companion' : 'auth';
    if (!mounted) build();

    els.root.classList.toggle('clms-mode-auth', ctx.mode === 'auth');
    els.root.classList.toggle('clms-mode-companion', ctx.mode === 'companion');
    els.root.classList.toggle('clms-chat-open', !!ctx.chatOpen);
    refreshSize();

    if (options && options.immediate && CLMS.movement) {
      CLMS.movement.snapToMode();
    }
  }

  function setChatOpen(open) {
    ctx.chatOpen = !!open;
    if (els.root) els.root.classList.toggle('clms-chat-open', ctx.chatOpen);
  }

  function setFacing(left) {
    left = !!left;
    if (left === facingLeft || !els.bot) return;
    facingLeft = left;
    els.bot.classList.toggle('clms-facing-left', facingLeft);
  }

  function isHiddenOnMobileChat() {
    return (
      ctx.mode === 'companion' &&
      ctx.chatOpen &&
      (window.innerWidth || 0) <= 760
    );
  }

  ctx.build = build;
  ctx.refreshSize = refreshSize;
  ctx.setMode = setMode;
  ctx.setChatOpen = setChatOpen;
  ctx.setFacing = setFacing;
  ctx.detectReducedMotion = detectReducedMotion;
  ctx.isHiddenOnMobileChat = isHiddenOnMobileChat;
})();
