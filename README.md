# Pom

Pom is a shaggy burgundy pom-pom, deep burgundy on top warming to rose at the bottom, with a simple
kawaii face. He is modelled, furred and animated in Blender and rendered in Cycles, then shipped as short video
clips with a transparent background, the same approach Meta uses for Muse. A small script plays them.

Open `index.html` through any static server to try him:

```
python -m http.server 8000
```

then visit `http://localhost:8000`.

## Using Pom on a page

```js
import { MascotVideo } from './player/mascot-video.js';

const pom = await MascotVideo.create(element, { base: 'pom/', label: 'Pom' });
pom.setState('thinking');   // idle | listening | thinking | talking | happy | oops | sleeping | wake
pom.boop();                 // a one-off squish, e.g. on click
pom.destroy();
```

The player is plain JavaScript with no dependencies. It uses `pom/*.webm` (VP9 with alpha) in Chrome, Edge and
Firefox, and `pom/*.mp4` (on the blush background `#FBEFF3`) in Safari.

## States

| State | What Pom does |
|---|---|
| Idle | Breathes and blinks |
| Listening | Leans in eagerly with a tilt |
| Thinking | Puts his glasses on, rummages in an open file drawer with his hands on its top corners, tugging sheets out, then lifts the right file with a light bulb "aha!" |
| Talking | Chatty, big open-and-close mouth with a speech bubble |
| Happy | A gasp of delight, a crouch, a jump with a twirl, eyes popping wide at the top, then a wiggle dance |
| Oops | Shrinks with a sheepish head scratch and a sweat drop |
| Sleeping | Yawns, then sleeps as a cozy squished loaf |
| Wake | Pops out of a tiny curled seed (for opening from a small icon) |

## How changes stay smooth

Every state has a loop plus short "in" and "out" clips that meet at one shared neutral pose. Each loop returns to
its starting pose at the exit points listed in `pom/clips.json`. On a state change the player waits for the next
exit point, then plays `A out`, `B in` and `B loop` frame-accurately, so nothing pops. Only the idle clip
(about 120 KB) loads up front; the others load in the background.

## Re-rendering

The Blender scripts that produce Pom are in `source/` (Blender 5.3, Cycles, GPU):

1. `blender --background --factory-startup --python build_sprout.py -- --pom-burgundy` builds the model, then save
   a copy of `pom_burgundy.blend` as `pom_burgundy_e2.blend` (the file name selects the gradient look).
2. `blender --background pom_burgundy_e2.blend --python render_clips.py` renders every clip.
3. `encode_clips.ps1 -Name pom_burgundy_e2` turns the frames into the WebM and MP4 clips.

The scripts also build the other mascot variants explored alongside Pom.
