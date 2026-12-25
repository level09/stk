---
title: "Frontend"
description: "Vue 3 and Vuetify with no build step: page shape, conventions, and the components stk uses"
---

Pages are Jinja templates that mount a Vue 3 app (Options API) with Vuetify. Vue, Vuetify, Axios, and Tabler Icons are vendored into `stk/static/`, so there is no npm, bundler, or build step. Versions are pinned in `stk/static/VERSIONS.txt`; to bump one, edit `vendor.sh`, run `./vendor.sh`, then `uv run stk smoke`.

The fastest way to see the whole pattern is `uv run stk new <module>`: it writes a working CRUD page that follows every rule below.

## Page shape

A page is two files. The template places the page in the layout and passes it server data:

```html
{# myapp/report/templates/report/index.html #}
{% extends "layout.html" %}
{% block content %}<page-view></page-view>{% endblock %}
{% block js %}
<script type="module">
    import page from "/static/report/index.js";
    mountPage(page, {{ {"report": report} | tojson }});  // props; omit when there are none
</script>
{% endblock %}
```

The page itself is a Vue component in a static file, with no Jinja in it:

```js
// myapp/report/static/report/index.js
export default {
    props: ["report"],
    template: `
    <v-card class="ma-2 mt-12 w-100">
        <v-card-title>{{ report.title }}</v-card-title>
        <v-card-text>{{ report.body }}</v-card-text>
    </v-card>
    `,
    methods: {
        onWsMessage(msg) {},  // optional: WebSocket messages for this page
    },
};
```

`mountPage(page, props)` mounts the layout with stk's components, the theme and the WebSocket, and renders the component at `<page-view>`. User text passed as props is data, so `{{ }}` shows it exactly as typed. Import by the plain `/static/...` path: the layout's import map adds the version.

The template is a JavaScript template string, so inside it a backtick ends the string and `${ }` runs when the file loads. Build an attribute with `:href="'/reports/' + report.id"`. A mistake here is a script error, which `stk smoke /reports/` shows.

## Moving between pages

A link from one `mountPage` page to another replaces only the page. The menu, the theme and the WebSocket stay up, and the next page is fetched when the pointer rests on its link. Write ordinary links and routes: there is no router, and every URL still opens on its own.

The browser loads the page in full when it needs to: a page written inside the template, a redirect, an error, a link with a `#`, or anything that changes what surrounds the page (another user or role, a new deploy, a page with its own `css` or `head_js` block).

Two things follow for a page component:

- It is unmounted when the user leaves, but the window is not reset. Stop what it started: `clearInterval`, `removeEventListener` and `chart.destroy()` belong in `beforeUnmount()`.
- Flash messages show on the next full load. For a message after an action on the page, use a snackbar.

The layout shell (app bar, navigation drawer, `v-main`) lives in `layout.html`. Page templates fill `{% block content %}` and never redefine the shell. A page that defines no `{% block js %}` gets the layout's default, which mounts the bare shell; that is how the error pages render: `401.html`, `404.html` and `500.html`, plus `error.html` for every other status, which shows the code and its description. An app overrides one by path, or adds its own `<code>.html`. A page's own `js` block replaces the default, so it must mount `#app` itself.

## Page layout

stk's pages and `stk new` share a few classes from `layout.css`, so a page of yours lines up with them:

```html
<div class="stk-page">
    <header class="stk-head">
        <h1>Invoices</h1>
        <v-btn size="default" color="primary">Add invoice</v-btn>
        <p>One optional line under the title.</p>
    </header>
    <!-- a table, or rows: -->
    <ul class="stk-panel stk-rows">
        <li>
            <div class="stk-grow">Reminders <div class="stk-muted">Sent after 14 days</div></div>
            <span class="stk-state stk-state-on">On</span>
            <v-btn variant="outlined">Change</v-btn>
        </li>
    </ul>
</div>
```

Everything sits on one scale: steps of 4px, 14px text on 20px lines, 32px buttons and menu rows, 40px fields and table heads. Every page is `--page-width` wide (1120px) and its title starts at the same place, so do not size or centre a page yourself.

`stk-panel` is the outline around a list, `stk-form` keeps fields to 400px, `stk-section` spaces a second block under its own `h2`, `stk-code` holds a payload or key. Give a table `:loading` and a `no-data-text` that says what will appear there.

## Pages written inside the template

stk's own pages, and apps from before `mountPage`, hold their markup in `{% block content %}` and mount Vue over it. That still works, and needs these rules:

```html
{% block js %}
<script type="application/json" id="roles-data">{{ roles|tojson|safe }}</script>
<script>
window.app = Vue.createApp({
  mixins: [layoutMixin],          // drawer, nav, WebSocket
  delimiters: config.delimiters,  // ['${', '}'], so Jinja keeps {{ }}
  data() {
    return {roles: JSON.parse(document.querySelector('#roles-data').textContent)};
  },
});
registerStkComponents(app);       // stk/static/js/components/index.js
app.use(Vuetify.createVuetify(config.vuetifyConfig)).mount("#app");
</script>
{% endblock %}
```

- **Delimiters are `${expr}`**, never `{{expr}}`, which Jinja renders first. The delimiter ends at the first `}`, so an object literal inside it (`${ (x || {}).y }`) breaks the render function and the page stays blank. Move it into a method; `stk verify` fails on `{` inside `${ }`.
- **User text rendered by Jinja inside `#app` runs as code.** Vue compiles the rendered page, and Jinja's escaping leaves `${ }` intact, so a user named `${...}` executes script. Pass user text as data and show it with `${ }`, or put `v-pre` on the element that renders it.
- **Server data goes in `{% block js %}`.** Vue strips `<script>` tags inside the `#app` mount element, so the same JSON tag in `{% block content %}` reads back as null and the page crashes. A 200 response does not catch this; `stk smoke` does.
- **Every page calls `registerStkComponents(app)` before mount.** Without it the layout renders with no menu items, theme switch or bell, and nothing is logged. `stk verify` fails on a template that uses `layoutMixin` without it.
- **No `<tbody>`/`<tr>` inside `<v-table>`** or another custom element. The browser parser moves the rows out before Vue mounts. Use `v-data-table`, a native `<table>`, or flex rows.

## Rules that fail silently

- **Reference static JS and CSS with `url_for('static', filename=...)`.** It adds a content hash (`?v=...`) that the app and the shipped proxies cache forever. A literal `/static/...` path revalidates on every load, which is correct but slower. ES modules can import each other by plain path (`import "./chart.js"`): the layout's import map, `{{ import_map() }}`, maps every `.js` and `.mjs` file in the app's, extensions' and stk's static folders to its versioned URL, so nested imports are fresh after a deploy too. A layout that does not extend `stk/layout.html` calls `{{ import_map() }}` in its `<head>`, before any module script.
- **Template expressions cannot see page globals.** A `const labels = {...}` in the page script is undefined inside `${...}` and directives. Expose shared helpers with `app.config.globalProperties.labels = labels` before mount. The production Vue build fails such lookups silently (the cell renders nothing, columns shift), so look at the rendered table.
- **Vuetify 4 type classes are MD3.** The old MD2 classes apply no styling and log nothing:

  | Do not use (v3) | Use (v4) |
  |---|---|
  | `text-h2` | `text-display-large` |
  | `text-h4` | `text-headline-large` |
  | `text-h5` | `text-headline-small` |
  | `text-h6` | `text-title-large` |
  | `text-subtitle-1` | `text-title-medium` |
  | `text-subtitle-2` | `text-title-small` |
  | `text-body-1` | `text-body-large` |
  | `text-body-2` | `text-body-medium` |
  | `text-caption` | `text-body-small` |
  | `text-overline` | `text-label-small` |

  The font overrides in `stk/static/css/app.css` select on the MD3 names, so a stray MD2 class also loses the typeface. `stk verify` names every MD2 class, MDI icon, `setup()` and `<script>` in `{% block content %}` it finds in your templates and static JS.
- **Never ship the Vue development build.** Vue 3.5's production build loops forever on state mutated inside a computed, where the dev build only warns. That is why `filterNavByRole` in `stk/static/js/components/index.js` must stay pure.

## Talking to the server

Mutations wrap the payload in `{item: {...}}`; the view reads `json_data.get("item", {})`. Axios already sends the CSRF token from the layout.

```javascript
axios.post('/api/thing/', {item: this.eitem})                  // create
axios.post(`/api/thing/${this.eitem.id}`, {item: this.eitem})  // update (POST, not PUT)
axios.delete(`/api/thing/${item.id}`)                          // delete
axios.get(`/api/things?page=${this.options.page}&per_page=${this.options.itemsPerPage}`)
```

Logout is POST-only: call `logout()` from `layoutMixin`. See [JSON APIs](/api) for the server side.

## Navigation

The sidebar is data. stk's layout renders its own entries (Dashboard, the account pages, user administration) with the app's pages under Dashboard. An extension adds its page in `init_app`:

```python
def init_app(app):
    app.register_blueprint(bp_report)
    app.navigation.append(
        {
            "title": "Reports",
            "icon": "ti ti-chart-bar",
            "to": "/reports/",
            "role": "admin",
        }
    )
```

Entries appear in extension order. `match` lists other paths that keep a link highlighted. A group takes `children` instead of `to`, a section title is `{"heading": "..."}`. `role` is a single string, not an array. Optional link fields: `target`, `badge`, `badgeClass`. Hiding an entry is cosmetic; the view itself must check the role. To replace the whole sidebar, override `layout.html`, extend `stk/layout.html`, and fill `{% block navigation %}` with your own `stkNavigation` array. To show only the app's entries, without stk's Dashboard, Account and Administration sections, use `app_navigation()`, which returns `app.navigation`:

```html
{% block navigation %}
<script>const stkNavigation = {{ app_navigation() | tojson }};</script>
{% endblock %}
```

## Overriding templates and static files

Templates and static files resolve app first, then each extension's, then stk's, so a file at the same path in `myapp/templates/` or `myapp/static/` replaces stk's. The original stays reachable as `stk/<name>`:

```html
{# myapp/templates/layout.html #}
{% extends "stk/layout.html" %}
{% block title %}{{ config.APP_NAME }}{% endblock %}
```

`layout.html` has the blocks `title`, `css`, `head_js`, `body_class`, `app_bar_actions` (the signed-in user's buttons and menu in the app bar), `user_menu` (the links in that menu), `sidebar` (the navigation drawer), `content`, `navigation`, and `js`. An app with its own shell replaces larger pieces and keeps stk's head, CSRF setup, core scripts, flash messages and logout form: `body_start` (inside `<body>`, before `#app`, e.g. a boot skeleton), `app_bar` (the whole bar), `main` (the `v-main` around `content`, with its centring classes; call `{{ self.content() }}` inside yours), `app_end` (inside `v-layout` after `v-main`, for an app footer or dialogs) and `layout_script` (stk's `layoutMixin`; a replacement must define `layoutMixin` itself). For a top-bar-only shell, empty `sidebar` (the menu button goes with it) and put the app's links in the user menu:

```html
{# myapp/templates/layout.html #}
{% extends "stk/layout.html" %}
{% block sidebar %}{% endblock %}
{% block user_menu %}<v-list-item href="/admin/">Admin</v-list-item>{{ super() }}{% endblock %}
```

Override a block rather than copying the layout: a copy stops receiving stk's fixes. Block names are shared by every template in the chain, so a page's own block named like one of these replaces it: an in-page heading block called `title` lands in the browser tab, so call it `heading`. `url_for('static', ...)` versions the file that will actually be served.

App-wide fonts, CSS tokens and scripts go in `myapp/templates/_head.html`. Every layout (`layout.html`, the sign-in page's `auth_layout.html`, and `login-layout.html` for the other security pages) includes it in `<head>`, outside any block, so it stays on pages that empty `css` or replace every block. Yours replaces stk's, which holds only the favicon, so put your favicon there too. stk loads no web fonts: it uses the system typeface, and two CSS variables change it (see [Making It Yours](/branding)).

Two functions a script loaded from `_head.html` can define change stk's frontend without copying its files:

```js
// myapp/static/js/app.js, loaded from _head.html
function configureApp(config) {            // runs at the end of config.js
  config.vuetifyConfig.theme.themes.light.colors.primary = '#0f766e';
  config.vuetifyConfig.defaults.VTextField.density = 'comfortable';
}
function registerAppComponents(app) {      // runs inside registerStkComponents
  app.component('kv-editor', KvEditor);
}
```

Both run before Vue mounts and before the page's own script. `stk/static/css/app.css` is stk's look (corners, lines, fonts, view transitions): an app with its own theme replaces it with its own `static/css/app.css` and keeps what it wants. Copying `stk/static/js/config.js` or `stk/static/js/components/index.js` instead freezes them at the version you copied; `stk doctor` warns about every copied stk file.

Vuetify marks no theme on the page, so on every page that calls `registerStkComponents` the root puts `dark-mode` on `<html>` and `<body>` while the dark theme is on, whatever switched it. App CSS that changes with the theme selects on it: `:root.dark-mode { --ink: #e7e7e4; }`.

## layoutMixin

Defined in `stk/templates/layout.html`. Every page gets:

- **data:** `drawer`, `isNavCollapsed`, `isMobile`, `navItems`, `wsConnected`
- **computed:** `filteredNavItems` (nav filtered by the user's roles)
- **methods:** `logout()`, `toggleNavCollapse()` (persisted in localStorage)
- **mounted:** restores nav state and, for signed-in users, connects the `/ws` WebSocket with backoff. Messages of `{type: 'notification'}` go to the bell; override `_onWsMessage(msg)` for your own types. See [Background Work](/background-work).

## Icons

Tabler Icons (`ti ti-*`), self-hosted. Never Material Design Icons.

```html
<i class="ti ti-pencil" style="font-size: 20px;"></i>
<v-btn icon="ti ti-x" variant="text" size="small"></v-btn>
<v-icon class="mr-2">ti ti-pencil</v-icon>
```

Vuetify's internal icons map to Tabler through `config.vuetifyConfig.icons.aliases`.

## Components

Global defaults from `config.vuetifyConfig.defaults`, so pages rarely repeat them:

| Component | Defaults |
|---|---|
| `VTextField`, `VSelect`, `VTextarea`, `VCombobox` | `variant="outlined"` |
| `VBtn` | `variant="elevated"`, `size="small"`, `rounded="0"` |
| `VCard` | `elevation="0"`, `rounded="0"` |
| `VChip` | `size="small"`, `rounded="sm"` |
| `VDialog` | `rounded="0"` |
| `VMenu` | `offset="10"` |
| `VToolbar` | `elevation="0"` |
| `VDataTableServer` | `items-per-page="25"`, options `[25, 50, 100]` |

### Server-paginated table

```html
<v-data-table-server
  :items="items" :items-length="itemsLength" :headers="headers"
  :page="options.page" :items-per-page="options.itemsPerPage"
  @update:options="refresh" hover
>
  <template v-slot:top>
    <v-toolbar color="transparent">
      <v-btn class="ml-auto" color="primary" @click="createItem">
        <template v-slot:prepend><i class="ti ti-plus"></i></template>
        Add
      </v-btn>
    </v-toolbar>
  </template>
  <template v-slot:item.actions="{ item }">
    <v-btn icon="ti ti-pencil" size="small" variant="text" title="Edit" aria-label="Edit" @click="editItem(item)"></v-btn>
    <v-btn icon="ti ti-trash" size="small" variant="text" title="Delete" aria-label="Delete" @click="deleteItem(item)"></v-btn>
  </template>
</v-data-table-server>
```

```javascript
headers: [
  {title: 'Name', key: 'name'},       // sorts
  {title: 'Roles', value: 'roles'},   // does not
  {title: '', value: 'actions', align: 'end'},
],

refresh(options) {
  if (options) this.options = options;
  axios.get('/api/things', {params: tableParams(this.options)})
    .then(res => { this.items = res.data.items; this.itemsLength = res.data.total; })
    .catch(() => this.showSnack('Failed to load'));
},
```

A column sorts when its header has `key`, and the endpoint must list that name in [`sort_by`](/api). `tableParams` turns the table's options into `page`, `per_page` and `sort`. When a search or a filter changes, call `refresh({...this.options, page: 1})`.

### Edit dialog

Put `v-if` on the inner card so the form remounts each time it opens, and copy the row with `toRaw(item)` before editing.

```html
<v-dialog v-model="edialog" width="660">
  <v-card v-if="edialog">
    <v-toolbar>
      <v-toolbar-title>Editor</v-toolbar-title>
      <template v-slot:append>
        <v-btn @click="edialog=false" icon="ti ti-x" variant="text"></v-btn>
      </template>
    </v-toolbar>
    <v-card-text>
      <v-text-field label="Name" v-model="eitem.name"></v-text-field>
      <v-select label="Roles" :items="roles" item-title="name" v-model="eitem.roles"
                multiple chips clearable return-object></v-select>
      <v-switch color="primary" label="Active" v-model="eitem.active"></v-switch>
    </v-card-text>
    <v-card-actions>
      <v-spacer></v-spacer>
      <v-btn @click="edialog=false" variant="text">Cancel</v-btn>
      <v-btn color="primary" @click="saveItem">Save</v-btn>
    </v-card-actions>
  </v-card>
</v-dialog>
```

### Snackbar

```html
<v-snackbar v-model="snackBar" rounded="pill" elevation="25">
  ${snackMessage}
  <template v-slot:actions>
    <v-btn @click="snackBar=false" icon="ti ti-x" size="small" variant="text"></v-btn>
  </template>
</v-snackbar>
```

### stk components

Registered by `registerStkComponents(app)`:

| Tag | Purpose |
|---|---|
| `<vertical-nav-link>`, `<vertical-nav-group>`, `<vertical-nav-section-title>` | Sidebar entries |
| `<transition-expand>` | Animated height for nav groups |
| `<notification-dropdown>` | With `stk.notification` in the app's extensions, the signed-in user's bell: unread badge, list, mark read. Loads `/api/notifications` itself and takes live ones from the socket |
| `<theme-switcher>` | Light/dark toggle, persisted in localStorage |

Create notifications on the server with `notify()`; see [Background Work](/background-work#notifications).
