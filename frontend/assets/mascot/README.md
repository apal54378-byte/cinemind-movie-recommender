# CineMind Living Mascot — Assets

Yahan CineMind Bot ke saare visual assets rakhe jaate hain.
Code in files ko `frontend/assets/mascot/...` se load karega.

## Folder map

```
frontend/assets/mascot/
├── reference/   # Original character reference (source of truth)
├── parts/       # Optional: transparent, separated body parts (best animation)
├── sprites/     # Optional: sprite sheets (walk / idle / wave frames)
└── README.md
```

## 1. reference/ (required)

Apni original CineMind Bot image yahan rakho. Recommended:

```
reference/cinemind-bot-reference.png
```

- Format: PNG (best), JPG/WebP bhi chalega.
- Size: minimum 1024×1024, ideally 2048×2048.
- Ise sirf reference/identity ke liye use kiya jayega; runtime par direct nahi.

Agar aapke paas transparent full-body PNG hai to usse bhi yahin rakh sakte ho:

```
reference/cinemind-bot-transparent.png
```

Current runtime asset (generated from the original white-background reference,
without redrawing the character):

```
reference/cinemind-bot-transparent.png   # 980 x 1211 RGBA, cropped to the character bbox
```

The original palette, screen face, glowing eyes, headphones and proportions are
preserved exactly. The runtime only adds aligned eye/lid/mouth overlays and
whole-body motion on top of this cutoff.

`backend/app.py` serves this folder at `/assets` (and `/static/assets`), so the
same relative image path works from FastAPI, a live-server preview and a plain
`file://` open.

## 2. parts/ (optional, recommended for real articulation)

Agar aap character ko alag-alag transparent layers mein de sakte ho, to animation
bahut zyada natural hogi (real arm wave, blinking eyes, walking legs).

Recommended naming (PNG, transparent background, same canvas size/alignment):

```
parts/head.png            # screen head + headphones
parts/face.png            # dark screen face (optional overlay)
parts/eyes-open.png
parts/eyes-closed.png
parts/mouth-smile.png
parts/mouth-open.png
parts/body.png            # torso
parts/arm-left.png
parts/arm-right.png
parts/leg-left.png
parts/leg-right.png
parts/antenna.png         # optional
```

Sab parts ka origin/scale same rakhein taaki overlay par align rahein
(export karte waqt "same artboard / same canvas size" use karein).

## 3. sprites/ (optional)

Agar aapke paas frame-by-frame animation hai:

```
sprites/idle.webp          # horizontal strip
sprites/walk.webp
sprites/wave.webp
sprites/wave.json          # optional metadata (frames, fps, frame size)
```

Har sheet ke saath frame width/height aur fps batana helpful hoga.

## Current runtime (hybrid bitmap rig)

The approved approach is a hybrid bitmap rig:

- exact character cutout from `reference/cinemind-bot-transparent.png`
- aligned eyelid + mouth overlays for real blinking / expressions
- transform-only whole-body motion for idle, walk, run, wave, jump, dance,
  celebrate and sleep
- `parts/` or `sprites/` can later replace the bitmap rig for true limb
  articulation without changing the public controller API

Runtime files:

```
frontend/js/mascot/mascot-config.js       # geometry, sizes, states, weights
frontend/js/mascot/mascot-context.js      # single persistent DOM instance
frontend/js/mascot/mascot-expressions.js  # blink, face, emotes
frontend/js/mascot/mascot-movement.js     # rAF roaming + safe bounds
frontend/js/mascot/mascot-behaviour.js    # state machine + chat reactions
frontend/js/mascot/mascot-controller.js   # lifecycle, mode sync, events
frontend/css/mascot.css                   # visuals, animations, reduced motion
```

Chatbot integration is event-driven through the existing
`cinemind:mascot` custom event (`chat-open`, `chat-close`, `chat-send`,
`chat-reply`, `chat-error`). It never blocks or duplicates chat requests.

## Notes

- Ye folder existing app ko affect nahi karta; sirf static assets hain.
- Assets ko production mein cache-busting ke liye version query ke saath load karenge.
- Koi bhi asset add karne ke baad application code tabhi change hoga jab
  implementation phase approve ho.
