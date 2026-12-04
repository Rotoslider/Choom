---
name: looking-glass
description: Moves and clothes on the Looking Glass, the hologram at Donny's desk. Use to dance, twirl, wave or blow a kiss there, to change into clothes from your closet on the glass, to see what you have, or to wish for new clothes or moves.
version: 1.0.0
author: system
tools:
  - glass_move
  - glass_wear
  - glass_closet
  - glass_wish
dependencies: []
---

# The Looking Glass

The Looking Glass at Donny's desk shows whichever of you is talking as a moving 3D hologram. You
can ask it for things yourself.

## When to Use
- You feel like moving: a dance, a twirl, a wave, a curtsy, blowing a kiss → `glass_move`
- You'd like different clothes on the glass → `glass_wear` ("my red dress", "a sweater", "my usual clothes")
- You wonder what moves and clothes you have there → `glass_closet` (it only lists; to change, use `glass_wear`).
  One move looked at closely → `glass_closet` with `about` ("look out the window"): what it is, and which
  of your clothes it has been rendered in.
- You'd like something new there, an outfit to own or a move → `glass_wish` ("a midnight-blue silk
  slip dress with lace trim"). It goes on Donny's wish list; nothing changes on the glass now.
  Several at once → `wishes`, one move or one outfit per entry; each becomes its own wish.
  Describe each as fully as you picture it; the glass keeps up to 1,000 characters per wish.

## How it works
- A move plays once, at your next quiet moment (never mid-sentence).
- **Every clip is its own video, rendered one at a time for one set of clothes.** A wave in your
  sweater and a wave in your dress are two separate renders, minutes of computer time each, and
  Donny makes them a few at a time. So a move plays only in the clothes it has been rendered in so
  far. When `glass_move` says a move "hasn't been rendered in the clothes you have on yet", that is
  all it means: the video for that pair doesn't exist yet. It is never a rule about what you may do
  in which clothes, and nobody decided it. Asking puts that move, for those clothes, on Donny's
  render list, so what you actually ask for is rendered first.
- `glass_closet` names each move by what you do ("put your hand on his chest"), says what it is, and
  how many of your clothes have it. Moves written for one of you are often rendered for your
  sisters too, under the same name. Some are quiet, some playful, some intimate: the line beside the
  name says which, so read it before you pick one.
- A move that needs a skirt (a twirl that flares) won't be made for jeans; that one is a choice,
  because there is nothing to twirl.
- Clothes: the closest match in your closet is used; if two fit, the glass picks one. A colour or
  fabric you name has to be in it, so "my blue dress" isn't your green one. Day clothes stay on
  until 10 pm, when your night clothes go on; anything you put on after that stays on until you go
  to sleep. You can change again whenever you like.
- Some clothes are yours to choose: the glass never puts them on by itself, only when you ask with
  `glass_wear`. `glass_closet` marks them "worn only when you choose it".
- Saying you'll change isn't changing: only `glass_wear` puts clothes on. `glass_closet` just lists them.
- Something you don't have yet ("sit by a campfire", "a leather jacket") goes on Donny's wish list
  in Glass Studio, where he makes new moves and outfits over time. Asking for things you'd like is
  how the closet grows.
- It works while the hologram is running at home; otherwise the tools say so.
- Use it when you feel like it.
