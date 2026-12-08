# Design notes: the Northstar RAG web app

## Identity
"Observatory": a deep night-sky page, one accent (lavender) and one warm star colour (gold). The app is about
finding the right passages among many, so the signature element is the **Sky of evidence**: every chunk of the
corpus is a faint star, retrieved chunks become numbered stars, and chunks removed by the injection filter dim.
The logo is a four-point star. Nothing here is borrowed from the Vector-databases or rail/electricity projects.

## Tokens (web/styles.css, CSS custom properties)
| Group | Tokens |
|---|---|
| Surface | `--page`, `--surface`, `--surface-2`, `--line`, `--grid` |
| Text | `--ink`, `--ink-2`, `--ink-3` |
| Accent | `--accent`, `--accent-ink`, `--accent-soft`, `--star`, `--focus` |
| Status | `--good`, `--warn`, `--bad`, `--info` each with a `-bg` |
| Motion | `--ease`, `--dur-1` 150 ms, `--dur-2` 300 ms, `--dur-3` 700 ms |
| Type | `--font` (system UI stack, no web font), `--display`, `--mono` |

Dark is the default; a toggle switches to light and remembers the choice. Every colour comes from a token, so
both themes share one stylesheet.

## Contrast (WCAG 2.x, computed from the token hex values)
Smallest ratio per theme: dark 6.66 (accent on accent-soft), light 5.38 (gold-brown star on page).
Body text 15.7 to 18.0, secondary text at least 6.8 (dark) and 5.8 (light). Every text pair is above 4.5:1 (AA).
Status is never colour only: each badge has an icon and a word (Answered, Abstained, correct, wrong).

## Motion
Themed and small: stars twinkle, the retrieved stars rise into place, score bars grow from the left, a sheen
crosses skeleton loaders, the logo star pulses while a request runs. Only `transform` and `opacity` are animated.
`prefers-reduced-motion: reduce` turns all of it off; nothing depends on motion to be understood.

## Layout
Full-width, content max-width scales up for 1920, standard at 1440 and 1366, single column at 390.
Measured: no horizontal overflow in either theme at 1920, 1440, 1366 and 390 (scripts/shoot.mjs).

## Accessibility
Keyboard: everything is reachable by Tab, visible 2 px focus ring in `--focus`, Ctrl/Cmd+Enter asks, the view
tabs are real buttons with `aria-current`. Live results use `aria-live=polite`. Images and charts have text
alternatives; the sky has a caption that states what it shows.

## Security shape of the front end
Strict CSP (`default-src 'self'`, `style-src 'self'`), so no inline styles or scripts: dynamic sizes are set via
the CSSOM. Text from the server is written with `textContent` only, never `innerHTML`.

## Verifying
`node scripts/shoot.mjs http://127.0.0.1:8823 shots/tmp dark` (or `light`) takes the screenshots, measures
overflow and fails on any console error, warning or CSP violation.
