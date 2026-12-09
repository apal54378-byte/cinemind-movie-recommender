/* ============================================================
   CineMind Living Mascot - movement
   Transform-only roaming with smooth acceleration and safe bounds.
   ============================================================ */
(function () {
  'use strict';

  const CLMS = (window.CLMS = window.CLMS || {});
  const config = CLMS.config;
  const ctx = CLMS.context;
  const move = (CLMS.movement = {});

  const pos = { x: 0, y: 0 };
  const vel = { x: 0, y: 0 };
  let target = null;
  let wait = 0;
  let desiredSpeed = 0;
  let glideSpeed = 0;
  let hasPosition = false;

  function rand(min, max) {
    return min + Math.random() * (max - min);
  }

  function clamp(v, min, max) {
    if (max < min) return min;
    return Math.max(min, Math.min(max, v));
  }

  function viewport() {
    return {
      w: window.innerWidth || document.documentElement.clientWidth || 0,
      h: window.innerHeight || document.documentElement.clientHeight || 0
    };
  }

  function authBounds() {
    const v = viewport();
    const m = config.MARGIN.auth;
    return {
      left: m,
      top: m,
      right: Math.max(m, v.w - ctx.width - m),
      bottom: Math.max(m, v.h - ctx.height - m)
    };
  }

  function companionAnchor() {
    const v = viewport();
    const c = config.COMPANION;
    const right = ctx.chatOpen && v.w > 760 ? c.chatRightGap : c.rightGap;
    return {
      x: Math.max(config.MARGIN.app, v.w - ctx.width - right),
      y: Math.max(config.MARGIN.app, v.h - ctx.height - c.bottomGap)
    };
  }

  function companionBounds() {
    const v = viewport();
    const c = config.COMPANION;
    const anchor = companionAnchor();
    return {
      left: Math.max(config.MARGIN.app, anchor.x - c.padLeft),
      top: Math.max(config.MARGIN.app, anchor.y - c.padUp),
      right: Math.min(Math.max(config.MARGIN.app, v.w - ctx.width - config.MARGIN.app), anchor.x),
      bottom: Math.min(Math.max(config.MARGIN.app, v.h - ctx.height - config.MARGIN.app), anchor.y)
    };
  }

  function activeBounds() {
    return ctx.mode === 'auth' ? authBounds() : companionBounds();
  }

  function visibleRect(el) {
    if (!el) return null;
    const r = el.getBoundingClientRect();
    if (r.width <= 0 || r.height <= 0) return null;
    if (r.right < 0 || r.bottom < 0 || r.left > window.innerWidth || r.top > window.innerHeight) return null;
    return r;
  }

  function inflate(r, by) {
    return {
      left: r.left - by,
      top: r.top - by,
      right: r.right + by,
      bottom: r.bottom + by
    };
  }

  function authObstacles() {
    const list = [];
    const gateway = document.getElementById('authGateway');
    if (gateway && !gateway.hidden) {
      const card = visibleRect(gateway.querySelector('.auth-gateway-card'));
      if (card) list.push(inflate(card, 22));
    }
    return list;
  }

  function overlaps(x, y, rects) {
    const w = ctx.width;
    const h = ctx.height;
    return rects.some((r) =>
      x < r.right && x + w > r.left && y < r.bottom && y + h > r.top
    );
  }

  function pickAuthTarget() {
    const b = authBounds();
    const obstacles = authObstacles();

    for (let i = 0; i < 32; i++) {
      const x = rand(b.left, b.right);
      const y = rand(b.top, b.bottom);
      if (!overlaps(x, y, obstacles)) return { x: x, y: y };
    }

    // Fallback: use the open area below or above the gateway card.
    for (let i = 0; i < obstacles.length; i++) {
      const o = obstacles[i];
      const belowTop = o.bottom + 10;
      if (belowTop <= b.bottom) {
        return { x: rand(b.left, b.right), y: rand(belowTop, b.bottom) };
      }
      const aboveBottom = o.top - 10 - ctx.height;
      if (aboveBottom >= b.top) {
        return { x: rand(b.left, b.right), y: rand(b.top, aboveBottom) };
      }
    }

    // Fallback: use a corner that is clear of the gateway card.
    const corners = [
      { x: b.right, y: b.bottom },
      { x: b.left, y: b.bottom },
      { x: b.right, y: b.top },
      { x: b.left, y: b.top }
    ];
    for (let i = 0; i < corners.length; i++) {
      if (!overlaps(corners[i].x, corners[i].y, obstacles)) return corners[i];
    }
    return corners[0];
  }

  function pickCompanionTarget() {
    const b = companionBounds();
    return {
      x: rand(b.left, b.right),
      y: rand(b.top, b.bottom)
    };
  }

  function pickTarget() {
    return ctx.mode === 'auth' ? pickAuthTarget() : pickCompanionTarget();
  }

  function applyTransform() {
    if (!ctx.els.bot) return;
    ctx.els.bot.style.transform =
      'translate3d(' + pos.x.toFixed(2) + 'px, ' + pos.y.toFixed(2) + 'px, 0)';
  }

  function placeInitial() {
    if (ctx.mode === 'auth') {
      const t = pickAuthTarget();
      pos.x = t.x;
      pos.y = t.y;
    } else {
      const a = companionAnchor();
      pos.x = Math.max(config.MARGIN.app, a.x - Math.min(28, config.COMPANION.padLeft * 0.3));
      pos.y = a.y;
    }
    target = null;
    wait = 0;
    desiredSpeed = 0;
    glideSpeed = 0;
    vel.x = 0;
    vel.y = 0;
    hasPosition = true;
    ctx.setFacing(false);
    applyTransform();
  }

  function snapToMode() {
    placeInitial();
  }

  function reanchor(glide) {
    if (ctx.mode !== 'companion') return;
    const anchor = companionAnchor();
    const b = companionBounds();
    target = {
      x: clamp(anchor.x, b.left, b.right),
      y: clamp(anchor.y, b.top, b.bottom)
    };
    wait = 0;
    glideSpeed = Math.max(0, Number(glide) || 0);
  }

  function setSpeed(px) {
    desiredSpeed = Math.max(0, Number(px) || 0);
    if (desiredSpeed > 0 && !target && wait <= 0 && hasPosition) {
      target = pickTarget();
    }
  }

  function onResize() {
    if (!hasPosition) return;
    const b = activeBounds();
    pos.x = clamp(pos.x, b.left, b.right);
    pos.y = clamp(pos.y, b.top, b.bottom);
    if (target) {
      if (target.x < b.left || target.x > b.right || target.y < b.top || target.y > b.bottom) {
        target = null;
      }
    }
    applyTransform();
  }

  function update(dt) {
    if (!ctx.els.bot || !hasPosition) return;

    if (wait > 0) wait -= dt;

    const hidden = ctx.isHiddenOnMobileChat();
    const stateSpeed = glideSpeed > 0 ? glideSpeed : desiredSpeed;
    const maxSpeed = hidden ? 0 : stateSpeed;
    const accel = maxSpeed > 0 ? config.ACCEL * 2 : config.ACCEL * 3;
    const k = 1 - Math.exp(-accel * dt);

    if (maxSpeed > 0) {
      if (!target && wait <= 0) target = pickTarget();

      if (target) {
        const dx = target.x - pos.x;
        const dy = target.y - pos.y;
        const dist = Math.sqrt(dx * dx + dy * dy);

        if (dist < 7) {
          pos.x = target.x;
          pos.y = target.y;
          target = null;
          wait = rand(0.28, 0.95);
          glideSpeed = 0;
        } else {
          const desiredX = (dx / dist) * maxSpeed;
          const desiredY = (dy / dist) * maxSpeed;
          vel.x += (desiredX - vel.x) * k;
          vel.y += (desiredY - vel.y) * k;
        }
      }
    } else {
      vel.x += (0 - vel.x) * k;
      vel.y += (0 - vel.y) * k;
    }

    pos.x += vel.x * dt;
    pos.y += vel.y * dt;

    const b = activeBounds();
    const nx = clamp(pos.x, b.left, b.right);
    const ny = clamp(pos.y, b.top, b.bottom);
    if (nx !== pos.x) vel.x = 0;
    if (ny !== pos.y) vel.y = 0;
    pos.x = nx;
    pos.y = ny;

    if (Math.abs(vel.x) > config.FACE_THRESHOLD) {
      ctx.setFacing(vel.x < 0);
    }

    applyTransform();
  }

  move.snapToMode = snapToMode;
  move.reanchor = reanchor;
  move.setSpeed = setSpeed;
  move.onResize = onResize;
  move.update = update;
  move.getPosition = function () { return { x: pos.x, y: pos.y }; };
})();
