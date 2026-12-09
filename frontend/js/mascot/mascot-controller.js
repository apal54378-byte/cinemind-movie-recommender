/* ============================================================
   CineMind AI Mascot — Articulated State Controller
   Drives the 9-state launcher/header mascot rig, layered part
   loading + fallback, natural blinking, and reduced-motion/tab pause.
   ============================================================ */
(function () {
  'use strict';

  const CLMS = (window.CLMS = window.CLMS || {});
  const config = CLMS.config || {};
  const timings = config.TIMINGS || {
    welcomeMs: 1650,
    openingMs: 260,
    closingMs: 240,
    happyMs: 1550,
    errorMs: 1900,
    blinkMinMs: 3200,
    blinkMaxMs: 6200,
    blinkDurationMs: 160,
  };

  const controller = (CLMS.controller = {});

  let launcher = null;
  let panel = null;
  let headerAvatar = null;
  let statusText = null;
  let bodyObserver = null;
  let motionQuery = null;

  let booted = false;
  let currentState = 'idle';
  let chatOpen = false;
  let isHovered = false;
  let inFlight = false;
  let welcomePlayed = false;
  let reducedMotion = false;
  let walking = false;

  let stateTimer = 0;
  let blinkTimer = 0;
  let blinkEndTimer = 0;

  function clearStateTimer() {
    if (stateTimer) {
      clearTimeout(stateTimer);
      stateTimer = 0;
    }
  }

  function clearBlinkTimers() {
    if (blinkTimer) {
      clearTimeout(blinkTimer);
      blinkTimer = 0;
    }
    if (blinkEndTimer) {
      clearTimeout(blinkEndTimer);
      blinkEndTimer = 0;
    }
    setBlinkClass(false);
  }

  function setBlinkClass(active) {
    [launcher, headerAvatar].forEach(el => {
      if (el) el.classList.toggle('is-blinking', !!active);
    });
  }

  function scheduleBlink() {
    clearBlinkTimers();
    if (!booted || document.hidden || reducedMotion) return;
    if (document.body.classList.contains('auth-gated')) return;

    const min = timings.blinkMinMs || 3200;
    const max = timings.blinkMaxMs || 6200;
    const delay = min + Math.random() * Math.max(200, max - min);

    blinkTimer = setTimeout(() => {
      if (document.hidden || reducedMotion) return;
      if (currentState !== 'error') {
        setBlinkClass(true);
        blinkEndTimer = setTimeout(() => {
          setBlinkClass(false);
          scheduleBlink();
        }, timings.blinkDurationMs || 160);
      } else {
        scheduleBlink();
      }
    }, delay);
  }

  function syncStatusLabel(state) {
    if (!statusText) return;
    if (state === 'thinking') {
      statusText.textContent = '● Thinking…';
      statusText.dataset.tone = 'thinking';
    } else if (state === 'happy') {
      statusText.textContent = '● Ready with picks';
      statusText.dataset.tone = 'happy';
    } else if (state === 'error') {
      statusText.textContent = '● Connection issue';
      statusText.dataset.tone = 'error';
    } else {
      statusText.textContent = '● Online';
      statusText.dataset.tone = 'online';
    }
  }

  function applyStateToDOM(state) {
    [launcher, panel, headerAvatar].forEach(el => {
      if (el) {
        el.setAttribute('data-mascot-state', state);
        el.setAttribute('data-mascot-walk', walking ? 'true' : 'false');
      }
    });
    if (launcher) {
      launcher.setAttribute('aria-expanded', String(chatOpen));
    }
    syncStatusLabel(state);
  }

  function setState(nextState, durationMs) {
    clearStateTimer();
    currentState = nextState || 'idle';
    applyStateToDOM(currentState);

    if (durationMs && durationMs > 0) {
      stateTimer = setTimeout(() => {
        stateTimer = 0;
        if (inFlight) {
          setState('thinking');
          return;
        }
        if (chatOpen) {
          setState('open');
        } else {
          setState(isHovered ? 'hover' : 'idle');
        }
      }, durationMs);
    }
  }

  function setWalking(active) {
    walking = !!active && !reducedMotion;
    [launcher, panel, headerAvatar].forEach(el => {
      if (el) el.setAttribute('data-mascot-walk', walking ? 'true' : 'false');
    });
  }

  function maybePlayWelcome() {
    if (welcomePlayed) return;
    if (document.body.classList.contains('auth-gated')) return;
    welcomePlayed = true;
    scheduleBlink();
    if (reducedMotion || chatOpen || inFlight) return;
    setState('welcome', timings.welcomeMs || 1650);
  }

  function onPointerEnter() {
    isHovered = true;
    if (chatOpen || inFlight || reducedMotion) return;
    if (currentState === 'idle' || currentState === 'welcome') {
      setState('hover');
    }
  }

  function onPointerLeave() {
    isHovered = false;
    if (currentState === 'hover') {
      setState('idle');
    }
  }

  function wireFallbackImage(img) {
    if (!img || !config.ASSET_FALLBACK) return;
    img.addEventListener('error', () => {
      if (img.dataset.fallbackApplied) return;
      img.dataset.fallbackApplied = '1';
      img.src = config.ASSET_FALLBACK;
    }, { once: true });
  }

  function wireRigContainer(container) {
    if (!container) return;
    const parts = Array.from(container.querySelectorAll('.mascot-part'));
    if (!parts.length) return;

    let failed = false;
    const checkAllLoaded = () => {
      if (failed) return;
      const ready = parts.every(img => img.complete && img.naturalWidth > 0);
      if (ready) {
        container.classList.add('mascot-rig-ready');
      }
    };

    parts.forEach(img => {
      if (img.complete && img.naturalWidth > 0) return;
      img.addEventListener('load', checkAllLoaded, { once: true });
      img.addEventListener('error', () => {
        const partName = img.dataset.part;
        const fileName = config.PARTS && partName ? config.PARTS[partName] : '';
        if (config.PARTS_FALLBACK_BASE && fileName && !img.dataset.fallbackApplied) {
          img.dataset.fallbackApplied = '1';
          img.src = config.PARTS_FALLBACK_BASE + fileName;
          img.addEventListener('load', checkAllLoaded, { once: true });
          img.addEventListener('error', () => {
            failed = true;
            container.classList.remove('mascot-rig-ready');
          }, { once: true });
          return;
        }
        failed = true;
        container.classList.remove('mascot-rig-ready');
      }, { once: true });
    });

    checkAllLoaded();
  }

  function notify(type, detail) {
    if (!type) return;
    const data = detail || {};

    switch (type) {
      case 'chat-open':
        chatOpen = true;
        if (inFlight) {
          setState('thinking');
        } else {
          setState('opening', reducedMotion ? 0 : (timings.openingMs || 260));
          if (reducedMotion) setState('open');
        }
        break;

      case 'chat-close':
        chatOpen = false;
        if (inFlight) {
          setState('thinking');
        } else {
          setState('closing', reducedMotion ? 0 : (timings.closingMs || 240));
          if (reducedMotion) setState(isHovered ? 'hover' : 'idle');
        }
        break;

      case 'chat-send':
        inFlight = true;
        setState('thinking');
        break;

      case 'chat-reply':
        inFlight = false;
        setState('happy', reducedMotion ? 600 : (timings.happyMs || 1550));
        break;

      case 'chat-error':
        inFlight = false;
        setState('error', reducedMotion ? 900 : (timings.errorMs || 1900));
        break;

      case 'chat-typing':
        if (!inFlight && chatOpen && currentState !== 'happy' && currentState !== 'error') {
          setState('open');
        }
        break;

      case 'welcome':
        maybePlayWelcome();
        break;

      case 'celebrate':
        if (!inFlight) {
          setState('happy', reducedMotion ? 600 : (timings.happyMs || 1550));
        }
        break;

      case 'walk':
        setWalking(!!data.active);
        break;

      default:
        void data;
        break;
    }
  }

  function onMascotEvent(event) {
    const detail = event && event.detail;
    if (!detail || !detail.type) return;
    notify(detail.type, detail);
  }

  function onVisibilityChange() {
    const paused = !!document.hidden;
    [launcher, headerAvatar].forEach(el => {
      if (el) el.classList.toggle('mascot-paused', paused);
    });
    if (paused) {
      clearBlinkTimers();
    } else {
      scheduleBlink();
    }
  }

  function refreshReducedMotion() {
    reducedMotion = !!(motionQuery && motionQuery.matches);
    [launcher, panel, headerAvatar].forEach(el => {
      if (el) el.classList.toggle('mascot-reduced-motion', reducedMotion);
    });
    if (reducedMotion) {
      walking = false;
      clearBlinkTimers();
      if (currentState === 'welcome' || currentState === 'hover') {
        setState(chatOpen ? 'open' : 'idle');
      } else {
        applyStateToDOM(currentState);
      }
    } else {
      scheduleBlink();
    }
  }

  function boot() {
    if (booted) return;
    booted = true;

    launcher = document.getElementById('chatLauncher');
    panel = document.getElementById('chatPanel');
    headerAvatar = document.getElementById('chatMascotAvatar');
    statusText = document.getElementById('chatStatusText');

    document.querySelectorAll('.mascot-fallback-img, .mascot-img').forEach(wireFallbackImage);
    wireRigContainer(launcher);
    wireRigContainer(headerAvatar);

    if (launcher) {
      launcher.addEventListener('pointerenter', onPointerEnter);
      launcher.addEventListener('pointerleave', onPointerLeave);
    }

    motionQuery = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)');
    refreshReducedMotion();
    if (motionQuery) {
      if (motionQuery.addEventListener) motionQuery.addEventListener('change', refreshReducedMotion);
      else if (motionQuery.addListener) motionQuery.addListener(refreshReducedMotion);
    }

    document.addEventListener('cinemind:mascot', onMascotEvent);
    document.addEventListener('visibilitychange', onVisibilityChange);

    bodyObserver = new MutationObserver(() => {
      if (!document.body.classList.contains('auth-gated')) {
        maybePlayWelcome();
      } else {
        clearBlinkTimers();
      }
    });
    bodyObserver.observe(document.body, { attributes: true, attributeFilter: ['class'] });

    chatOpen = !!(panel && panel.classList.contains('open'));
    applyStateToDOM(chatOpen ? 'open' : 'idle');
    maybePlayWelcome();
    CLMS.ready = true;
  }

  function destroy() {
    clearStateTimer();
    clearBlinkTimers();
    if (launcher) {
      launcher.removeEventListener('pointerenter', onPointerEnter);
      launcher.removeEventListener('pointerleave', onPointerLeave);
    }
    document.removeEventListener('cinemind:mascot', onMascotEvent);
    document.removeEventListener('visibilitychange', onVisibilityChange);
    if (motionQuery) {
      if (motionQuery.removeEventListener) motionQuery.removeEventListener('change', refreshReducedMotion);
      else if (motionQuery.removeListener) motionQuery.removeListener(refreshReducedMotion);
    }
    if (bodyObserver) {
      bodyObserver.disconnect();
      bodyObserver = null;
    }
    booted = false;
    CLMS.ready = false;
  }

  controller.notify = notify;
  controller.setState = setState;
  controller.setWalking = setWalking;
  controller.getState = function () { return currentState; };
  controller.destroy = destroy;

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', boot, { once: true });
  } else {
    boot();
  }
})();
