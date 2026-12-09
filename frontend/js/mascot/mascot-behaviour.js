/* ============================================================
   CineMind Living Mascot - behaviour
   Weighted state machine and event-driven chat reactions.
   ============================================================ */
(function () {
  'use strict';

  const CLMS = (window.CLMS = window.CLMS || {});
  const config = CLMS.config;
  const ctx = CLMS.context;
  const behaviour = (CLMS.behaviour = {});

  let mode = 'auth';
  let current = '';
  let hold = false;
  let remaining = 0;
  let clock = 0;
  const cooldowns = {};

  function rand(min, max) {
    return min + Math.random() * (max - min);
  }

  function locationOf(name) {
    return name.toLowerCase();
  }

  function stateDuration(def) {
    if (!def || !def.dur) return 0;
    return rand(def.dur[0], def.dur[1]);
  }

  function speedFor(def) {
    if (!def || !def.speed) return 0;
    if (mode === 'companion' && def.speed === 'walk') {
      return config.SPEED.companionWalk;
    }
    return config.SPEED[def.speed] || 0;
  }

  function setState(name, options) {
    const def = config.STATES[name];
    if (!def) return;

    const opts = options || {};
    current = name;
    hold = opts.hold != null ? !!opts.hold : !!def.hold;
    remaining = opts.duration != null ? opts.duration : (hold ? 0 : stateDuration(def));

    if (CLMS.movement) CLMS.movement.setSpeed(hold ? 0 : speedFor(def));
    if (CLMS.expressions) {
      CLMS.expressions.setExpression(opts.expr || def.expr);
      CLMS.expressions.setEmote(opts.emote != null ? opts.emote : def.emote);
    }
    if (ctx.els.bot) {
      ctx.els.bot.dataset.state = locationOf(name);
      ctx.els.bot.dataset.stateName = name;
    }

    if (opts.cooldown !== false && current !== 'IDLE') {
      cooldowns[name] = clock + (config.COOLDOWN[name] || 0);
    }
  }

  function allowedPool() {
    const pool = config.WEIGHTS[mode] || config.WEIGHTS.auth;
    const reduced = config.REDUCED_STATES;
    const allowed = pool.filter(function (entry) {
      const name = entry[0];
      if (ctx.reducedMotion && reduced.indexOf(name) === -1) return false;
      if ((cooldowns[name] || 0) > clock) return false;
      return true;
    });
    return allowed.length ? allowed : [['IDLE', 1]];
  }

  function chooseNext() {
    const pool = allowedPool();
    const candidates = pool.length > 1
      ? (pool.filter(function (entry) { return entry[0] !== current; }) || [])
      : pool;
    const usable = candidates.length ? candidates : pool;

    let total = 0;
    for (let i = 0; i < usable.length; i++) total += usable[i][1];

    let pick = Math.random() * total;
    let next = usable[0][0];
    for (let i = 0; i < usable.length; i++) {
      pick -= usable[i][1];
      if (pick <= 0) {
        next = usable[i][0];
        break;
      }
    }

    setState(next);
  }

  function setMode(nextMode) {
    mode = nextMode === 'companion' ? 'companion' : 'auth';
    Object.keys(cooldowns).forEach(function (key) { delete cooldowns[key]; });
    const start = mode === 'auth' && !ctx.reducedMotion ? 'FREE_ROAM' : 'IDLE';
    setState(start, { duration: mode === 'auth' ? 1400 : 700, cooldown: false });
  }

  function react(type, detail) {
    const data = detail || {};
    switch (type) {
      case 'chat-open':
        setState('LISTENING', { hold: true });
        break;
      case 'chat-close':
        if (current === 'LISTENING') setState('HAPPY', { duration: 1300 });
        break;
      case 'chat-typing':
        if (current !== 'THINKING') setState('LISTENING', { hold: true });
        break;
      case 'chat-send':
        setState('THINKING', { hold: true });
        break;
      case 'chat-reply':
        if (Number(data.count) > 0) setState('CELEBRATING');
        else setState('HAPPY');
        break;
      case 'chat-error':
        setState('CONCERNED');
        break;
      case 'celebrate':
        setState('CELEBRATING');
        break;
      case 'notice':
        setState('CURIOUS');
        break;
      default:
        break;
    }
  }

  function update(dt) {
    clock += dt * 1000;
    if (hold) return;
    remaining -= dt * 1000;
    if (remaining <= 0) chooseNext();
  }

  behaviour.setState = setState;
  behaviour.setMode = setMode;
  behaviour.react = react;
  behaviour.update = update;
  behaviour.chooseNext = chooseNext;
  behaviour.getState = function () { return current; };
  behaviour.isHolding = function () { return hold; };
})();
