# Vendored JavaScript

Pinned, locally served copies (no CDN requests at runtime):

| File | Library | Version | Source |
|---|---|---|---|
| `htmx.min.js` | htmx | 2.0.4 | `https://unpkg.com/htmx.org@2.0.4/dist/htmx.min.js` |
| `alpine.min.js` | Alpine.js | 3.14.3 | `https://unpkg.com/alpinejs@3.14.3/dist/cdn.min.js` |
| `chart.umd.min.js` | Chart.js | 4.4.7 | `https://cdn.jsdelivr.net/npm/chart.js@4.4.7/dist/chart.umd.min.js` |

The Alpine CDN build auto-starts; htmx and Alpine are loaded with `defer` in `templates/base.html`.
Chart.js is loaded synchronously only on the commodity detail page so its inline initialiser can run
immediately afterwards.
