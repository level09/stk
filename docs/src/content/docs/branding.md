---
title: "Making It Yours"
description: "Turn stk into your product without editing its templates"
---

A new app starts in stkit's colours: ink, bone and one green. Its mark is drawn from its name, so two apps never look the same in a row of browser tabs, and the type is the system's. You, or your coding agent, design the rest from the product's idea. Never copy stk's templates to restyle them: a copy stops receiving framework fixes.

| What | Where |
|---|---|
| Name, tagline, description | `APP_NAME`, `APP_TAGLINE`, `APP_DESCRIPTION` on your `Config` or in `.env` |
| Logo | `myapp/templates/_brand.html` |
| Icon, typeface, scripts | `myapp/templates/_head.html` |
| Colours, component defaults | `configureApp(config)` in a script loaded from `_head.html` |
| Panel beside the sign-in form | `myapp/templates/_auth_panel.html` |
| Home page | `myapp/templates/index.html` |

Then look at both themes in a browser: `uv run stk smoke` writes `.stk/smoke/dashboard.png` and `.stk/smoke/dashboard-dark.png`.

## Name and copy

```bash
APP_NAME=Acme
APP_TAGLINE=Invoices that send themselves.
APP_DESCRIPTION=Acme chases late payments so you do not have to.
```

`APP_NAME` is the page title, the default logo, the author meta tag, and the heading on exported recovery codes. `APP_TAGLINE` heads the home page and the sign-in panel, `APP_DESCRIPTION` sits under it, and `APP_DESCRIPTION` is every page's meta description (none when empty).

The authenticator label is `SECURITY_TOTP_ISSUER`. It is not read from the environment, so set it on the `Config` in your app's `settings.py` to make authenticator apps show your product's name. `stk init` sets `APP_NAME` there already.

## Logo and icon

`_brand.html` is the only template that holds the logo. An inline SVG with `fill="currentColor"` follows both themes. Size it from `brand_size` (40 in the app bar):

```html
<svg viewBox="0 0 120 32" height="{{ brand_size|default(40) }}" fill="currentColor" role="img" aria-label="{{ config.APP_NAME }}">...</svg>
```

Draw it as SVG: one simple shape taken from what the product does, never a stock symbol such as a gear, a globe or a generic document. Check the icon at 16 pixels, where thin lines and small dots blur, and in both themes.

For an image file, put it under `myapp/static/img/` and add `class="logo-adaptive"` if it is dark on light: dark mode inverts it.

The icon link lives in `_head.html`. Without your own `_head.html`, stk uses `myapp/static/img/favicon.ico` if you have one, else the drawn mark, or the first letter of `APP_NAME` once you have your own `_brand.html`.

The drawn mark (`app_mark()` in a template) and the dark frame around the page belong to an app without a logo. Your own `_brand.html` ends both: the bar and sidebar then follow the theme's `background`.

## Typeface and colours

```html
<!-- myapp/templates/_head.html -->
<link rel="icon" href="{{ url_for('static', filename='img/icon.svg') }}">
<style>:root { --font-body: 'Inter', sans-serif; --font-heading: 'Fraunces', serif; }</style>
<script src="{{ url_for('static', filename='js/theme.js') }}"></script>
```

Load the fonts there too, from your own `static/` if you can. `theme.js` changes the Vuetify theme:

```js
function configureApp(config) {
    const {light, dark} = config.vuetifyConfig.theme.themes;
    light.colors.primary = '#0f5132';
    dark.colors.primary = '#7ddba3';
}
```

Set both themes: `background` is the bar and sidebar, `surface` is the page. Corners and lines are variables too, `--radius` (dialogs, menus, the page), `--radius-control` (buttons, fields), `--line` and `--page-width`, set in the same `:root` rule as the fonts. For a different look altogether, replace `static/css/app.css` with your own.

## Sign-in panel

A panel in your primary colour (a quiet surface in dark mode) sits beside the sign-in and sign-up forms. It shows the drawn mark, your tagline, or `myapp/static/img/auth-bg.webp` if you have that photo. With your own `_brand.html` and neither a tagline nor a photo, the form stands alone. `_auth_panel.html` replaces the panel's content and leaves the forms, passkeys and OAuth to stk.
