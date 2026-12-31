# Design

Clear, calm and trustworthy: a finance app that is also friendly. Spanish texts, speaking to the user as «tú», in short sentences.

## System
Everything is in `finances/static/style.css`: tokens, base, layout, components, then pages.
- **Colors**: only the variables in `:root`, each with its light and dark value. Navy `#03203D` for titles, main buttons
  and the balance. Stone `#639CC5` for accents, never for text on white.
- **Green, red and amber** mean money in or done, money out or a problem, and something to look at. They always come
  with a sign, a word or an icon.
- **Space** in steps of 8 px, with 4 px for the smallest. Corners of 12 px for what is pressed and 16 px for cards.
- **Letter**: Inter if the device has it, or else the system's own. The security policy blocks downloading fonts.
- **To press**: nothing under 44 px high. Movement is short, and off for those who ask for less.

## Parts
- `_icons.html`: icons, always beside a text that says the same.
- `_parts.html`: `alert`, `empty` (nothing to show, and what to do) and `confirmed` (asks before something hard to undo).
- `_transaction.html`: a payment, the same in the dashboard and in New payments, under its day.
- `_month.html`: the month and its arrows.
- `_done` in `web.py`: after a change, the next page says once what was done.

## Home
One navy scene from side to side, the same in light and dark mode. The slogan leads; the piggy bank is large, at the
right, and lit from behind. `piggy-bank-night.webp` has no background and its floor is already blue: it is made for
`#03203D` only. It never goes under the words, and the page's edges cut it, not a box.

## Layout
- **Phone**: the menu is a bar at the bottom. One column.
- **From 768 px**: the menu goes to the top; cards and charts stand side by side.
- **From 960 px**: the dashboard has its tools on the left, in view while the list moves.
