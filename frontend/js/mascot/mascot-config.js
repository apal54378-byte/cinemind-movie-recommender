/* ============================================================
   CineMind AI Mascot — Configuration
   Single source of truth for asset paths, articulated parts,
   joint pivot coordinates, states, and timings.
   ============================================================ */
(function () {
  'use strict';

  const CLMS = (window.CLMS = window.CLMS || {});

  CLMS.config = {
    ASSET: 'assets/mascot/cinemind-bot.png',
    ASSET_FALLBACK: 'static/assets/mascot/cinemind-bot.png',
    PARTS_BASE: 'assets/mascot/parts/',
    PARTS_FALLBACK_BASE: 'static/assets/mascot/parts/',
    PARTS: {
      'leg-left': 'leg-left.png',
      'leg-right': 'leg-right.png',
      torso: 'torso.png',
      'arm-left': 'arm-left.png',
      'arm-right': 'arm-right.png',
      head: 'head.png',
      'eyes-open': 'eyes-open.png',
      'eyes-closed': 'eyes-closed.png',
    },
    VIEW_W: 512,
    VIEW_H: 788,
    ASPECT: 512 / 788,
    // Measured joint pivots in percentages of the 512x788 canvas
    PIVOTS: {
      head: { xPct: 44.5, yPct: 42.1 },
      armRight: { xPct: 70.7, yPct: 52.3 },
      armLeft: { xPct: 20.7, yPct: 47.7 },
      legLeft: { xPct: 31.6, yPct: 70.8 },
      legRight: { xPct: 55.1, yPct: 70.4 },
    },
    STATES: [
      'idle',
      'welcome',
      'hover',
      'opening',
      'open',
      'thinking',
      'happy',
      'error',
      'closing',
    ],
    TIMINGS: {
      welcomeMs: 1650,
      openingMs: 260,
      closingMs: 240,
      happyMs: 1550,
      errorMs: 1900,
      blinkMinMs: 3200,
      blinkMaxMs: 6200,
      blinkDurationMs: 160,
    },
  };
})();
