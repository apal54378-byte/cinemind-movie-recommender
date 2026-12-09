/* ============================================================
   CineMind Living Mascot - expressions
   Blinking, eye/mouth expressions and floating emotes.
   ============================================================ */
(function () {
  'use strict';

  const CLMS = (window.CLMS = window.CLMS || {});
  const config = CLMS.config;
  const ctx = CLMS.context;
  const exp = (CLMS.expressions = {});

  const EMOTES = {
    question: '?',
    sparkle: '\u2726',
    dots: '\u00B7\u00B7\u00B7',
    zzz: 'Zz',
    exclaim: '!'
  };

  let expression = 'idle';
  let emote = '';
  let blinkIn = 0;
  let blinkLeft = 0;

  function rand(min, max) {
    return min + Math.random() * (max - min);
  }

  blinkIn = rand(config.BLINK.min, config.BLINK.max);

  function resetBlink() {
    blinkIn = rand(config.BLINK.min, config.BLINK.max);
    blinkLeft = 0;
    if (ctx.els.root) ctx.els.root.classList.remove('is-blinking');
  }

  function setExpression(name) {
    const next = name || 'idle';
    if (next === expression) return;
    expression = next;
    const bot = ctx.els.bot;
    if (!bot) return;
    bot.dataset.expression = expression;
    if (expression === 'sleeping') {
      blinkIn = Infinity;
      blinkLeft = 0;
      ctx.els.root.classList.remove('is-blinking');
    } else if (!isFinite(blinkIn)) {
      resetBlink();
    }
  }

  function setEmote(name) {
    const next = name && EMOTES[name] ? name : '';
    if (next === emote) return;
    emote = next;
    const bot = ctx.els.bot;
    if (!bot) return;
    bot.dataset.emote = emote || 'none';
    ctx.els.emote.textContent = emote ? EMOTES[emote] : '';
  }

  function update(dt) {
    if (!ctx.els.root || !isFinite(blinkIn)) return;

    if (blinkLeft > 0) {
      blinkLeft -= dt * 1000;
      if (blinkLeft <= 0) {
        blinkLeft = 0;
        ctx.els.root.classList.remove('is-blinking');
        blinkIn = rand(config.BLINK.min, config.BLINK.max);
      }
      return;
    }

    blinkIn -= dt * 1000;
    if (blinkIn <= 0) {
      ctx.els.root.classList.add('is-blinking');
      blinkLeft = config.BLINK.duration;
    }
  }

  function reset() {
    expression = 'idle';
    emote = '';
    resetBlink();
    if (ctx.els.bot) {
      ctx.els.bot.dataset.expression = 'idle';
      ctx.els.bot.dataset.emote = 'none';
    }
    if (ctx.els.emote) ctx.els.emote.textContent = '';
  }

  exp.setExpression = setExpression;
  exp.setEmote = setEmote;
  exp.update = update;
  exp.reset = reset;
  exp.getExpression = function () { return expression; };
})();
