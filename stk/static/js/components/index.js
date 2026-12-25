/**
 * stk Components Registration
 * Registers all custom components globally on a Vue app
 */

/**
 * The frame of every page: width, padding, title row. Slots: actions (buttons beside
 * the title) and the content. `v-model:search` adds the search field.
 */
const StkPage = {
  props: {
    title: { type: String, required: true },
    text: String,
    back: String,
    backText: { type: String, default: 'Back' },
    search: String,
    searchLabel: { type: String, default: 'Search' },
  },
  emits: ['update:search'],
  template: `
    <div class="stk-page">
      <a v-if="back" class="stk-back" :href="back"><i class="ti ti-chevron-left"></i> {{ backText }}</a>
      <header class="stk-head">
        <h1>{{ title }}</h1>
        <v-text-field
          v-if="search !== undefined"
          class="stk-search"
          density="compact"
          prepend-inner-icon="ti ti-search"
          hide-details
          single-line
          :label="searchLabel"
          :model-value="search"
          @update:model-value="$emit('update:search', $event)"
        ></v-text-field>
        <slot name="actions"></slot>
        <p v-if="text">{{ text }}</p>
      </header>
      <slot></slot>
    </div>
  `,
};

/**
 * A table of a list endpoint: loads, sorts and pages by itself, and starts over when
 * `params` (a search, a filter) changes. Cells use Vuetify's slots, `v-slot:item.name`.
 * Call `refresh()` on its ref after a change.
 */
const StkTable = {
  props: {
    url: { type: String, required: true },
    headers: { type: Array, required: true },
    params: { type: Object, default: () => ({}) },
    empty: { type: String, default: 'Nothing here yet' },
  },
  data: () => ({ items: [], total: 0, loading: true, failed: false, options: { page: 1, itemsPerPage: 25 } }),
  computed: {
    query() { return JSON.stringify(this.params); },
    emptyText() {
      if (this.failed) return 'This list did not load. Reload the page to try again.';
      return Object.values(this.params).some(Boolean) ? 'Nothing matches your search' : this.empty;
    },
  },
  watch: {
    query() { this.refresh({ ...this.options, page: 1 }); },
  },
  methods: {
    async refresh(options) {
      if (options) this.options = options;
      const { page, itemsPerPage, sortBy = [] } = this.options;
      const sort = sortBy[0] && (sortBy[0].order === 'desc' ? '-' : '') + sortBy[0].key;
      const call = this.lastCall = {};  // a slow answer to an earlier question is dropped
      this.loading = true;
      try {
        const { data } = await axios.get(this.url, { params: { page, per_page: itemsPerPage, sort, ...this.params } });
        if (call !== this.lastCall) return;
        Object.assign(this, { items: data.items, total: data.total, failed: false });
      } catch (error) {
        if (call !== this.lastCall) return;
        console.error(`Error fetching ${this.url}:`, error);
        Object.assign(this, { items: [], total: 0, failed: true });
      }
      this.loading = false;
    },
  },
  template: `
    <v-data-table-server
      :headers="headers"
      :items="items"
      :items-length="total"
      :loading="loading"
      :no-data-text="emptyText"
      :hide-default-footer="total <= 25"
      :page="options.page"
      :items-per-page="options.itemsPerPage"
      @update:options="refresh"
      hover
    >
      <template v-for="(_, name) in $slots" :key="name" v-slot:[name]="slot">
        <slot :name="name" v-bind="slot || {}"></slot>
      </template>
    </v-data-table-server>
  `,
};

/** A dialog around a form. Emits `submit`; without `action` it only shows its content. */
const StkDialog = {
  props: {
    modelValue: Boolean,
    title: { type: String, required: true },
    action: String,
    disabled: Boolean,
  },
  emits: ['update:modelValue', 'submit'],
  template: `
    <v-dialog :model-value="modelValue" @update:model-value="$emit('update:modelValue', $event)" width="560">
      <v-form v-if="modelValue" @submit.prevent="$emit('submit')">
        <v-card>
          <v-toolbar>
            <v-toolbar-title>{{ title }}</v-toolbar-title>
            <template v-slot:append>
              <v-btn icon="ti ti-x" size="small" variant="text" aria-label="Close" @click="$emit('update:modelValue', false)"></v-btn>
            </template>
          </v-toolbar>
          <v-card-text><slot></slot></v-card-text>
          <v-card-actions v-if="action">
            <v-spacer></v-spacer>
            <v-btn color="primary" variant="elevated" type="submit" :disabled="disabled">{{ action }}</v-btn>
          </v-card-actions>
        </v-card>
      </v-form>
    </v-dialog>
  `,
};

function registerStkComponents(app) {
  // What pages are built from
  app.component('stk-page', StkPage);
  app.component('stk-table', StkTable);
  app.component('stk-dialog', StkDialog);

  // Register transition component
  app.component('transition-expand', TransitionExpand);

  // Register navigation components
  app.component('vertical-nav-link', VerticalNavLink);
  app.component('vertical-nav-group', VerticalNavGroup);
  app.component('vertical-nav-section-title', VerticalNavSectionTitle);

  // Register UI components
  app.component('notification-dropdown', NotificationDropdown);
  app.component('theme-switcher', ThemeSwitcher);

  // Vuetify 4 marks no theme on the page, so the root mirrors it as .dark-mode on <html> and <body>
  // for app CSS that switches with the theme, on every page and whatever changes the theme.
  app.mixin({
    mounted() {
      if (this !== this.$root) return;
      this.$watch(() => this.$vuetify.theme.global.name, name => {
        for (const el of [document.documentElement, document.body]) el.classList.toggle('dark-mode', name === 'dark');
      }, { immediate: true });
    },
  });

  // The app's own global components: define `function registerAppComponents(app)` in a script
  // loaded from _head.html, instead of copying this file.
  if (typeof registerAppComponents === 'function') registerAppComponents(app);

  return app;
}

// The page on screen. The nav links read `path`, so a swap moves the highlight.
const stkPage = Vue.reactive({ path: location.pathname });
const stkView = Vue.shallowRef();

/**
 * Show a page component inside the layout, where the template puts <page-view>.
 * The component comes from a static JS file, so its own template uses {{ }} and never
 * meets Jinja; only the layout around it is compiled from the page's HTML.
 * The first call mounts the layout. A later one, from a page startPageSwaps() fetched,
 * replaces only the page.
 * @param {Object} page - Vue component (Options API)
 * @param {Object} props - Server data for the component's props
 */
function mountPage(page, props = {}) {
  const mounted = stkView.value;
  stkView.value = { page, props, key: (mounted?.key ?? 0) + 1 };
  if (mounted) return stkPage.swapped?.();
  let view;
  const app = Vue.createApp({
    mixins: [layoutMixin],
    delimiters: config.delimiters,
    methods: {
      // WebSocket messages reach the page's own onWsMessage(msg), if it has one.
      _onWsMessage(msg) { view?.onWsMessage?.(msg); },
    },
  });
  registerStkComponents(app);
  app.component('page-view', {
    render() {
      const { page, props, key } = stkView.value;
      return Vue.h(page, { ...props, key, ref: el => { view = el; } });
    },
  });
  const shell = pageShell(document);  // before Vue changes the DOM
  const root = app.use(Vuetify.createVuetify(config.vuetifyConfig)).mount('#app');
  startPageSwaps(shell, root);
  return app;
}

/**
 * Everything around the page: layout markup, scripts, styles and the import map. Two
 * pages with the same shell have the same menu, user, roles and deployed version.
 */
function pageShell(doc) {
  const parts = doc.querySelectorAll('#app, script:not([type="module"]), style, link[rel="stylesheet"]');
  return [doc.body.className, ...Array.from(parts, el => el.outerHTML)].join('\n');
}

/**
 * Follow links by replacing only the page, so the layout and its WebSocket stay up.
 * The next page is fetched as ordinary HTML and must have the same shell. Anything else
 * (a page without mountPage, a redirect, an error, a new deploy, another user) is left
 * to the browser.
 */
function startPageSwaps(shell, root) {
  const plain = new Set();  // links the browser has to follow itself
  let ready = {}, shown = location.pathname + location.search, busy = false, hover;

  const load = async (url) => {
    const response = await fetch(url, { headers: { 'X-Stk-Swap': '1' } });
    if (!response.ok || response.redirected || !response.headers.get('content-type')?.startsWith('text/html')) {
      response.body?.cancel();
      return null;
    }
    const doc = new DOMParser().parseFromString(await response.text(), 'text/html');
    const scripts = doc.querySelectorAll('script[type="module"]');
    const same = scripts.length === 1 && scripts[0].text.includes('mountPage(') && pageShell(doc) === shell;
    return same ? { title: doc.title, script: scripts[0].text } : null;
  };
  const get = (url) => {
    if (ready.url !== url || Date.now() - ready.at > 5000) ready = { url, at: Date.now(), page: load(url).catch(() => null) };
    return ready.page;
  };

  const visit = async (url, push) => {
    busy = true;  // until the page is up, the browser follows any other click
    const page = await get(url);
    ready = {};
    if (!page) return push ? location.assign(url) : location.reload();
    if (push) history.pushState({ stk: true }, '', url);
    shown = location.pathname + location.search;
    document.title = page.title;
    const script = Object.assign(document.createElement('script'), { type: 'module', text: page.script });
    const reload = () => location.reload();  // the page's script failed: show it as a normal load would
    script.onerror = reload;
    window.addEventListener('error', reload);
    await new Promise(resolve => { stkPage.swapped = resolve; document.body.append(script); });
    window.removeEventListener('error', reload);
    script.remove();
    stkPage.path = location.pathname;
    if (root.isMobile) root.drawer = false;
    await Vue.nextTick();
    if (push) window.scrollTo(0, 0);
    const main = document.querySelector('main');  // where a full load would start reading
    if (main) Object.assign(main, { tabIndex: -1 }).focus({ preventScroll: true });
    busy = false;
  };

  const linkOf = (event) => {
    const a = event.target.closest?.('a[href]');
    if (!a || a.origin !== location.origin || (a.target && a.target !== '_self') || a.hasAttribute('download')) return null;
    if (a.hash || /^\/(login|oauth|static)(\/|$)/.test(a.pathname) || plain.has(a.href)) return null;
    return a.href;
  };
  document.addEventListener('click', (event) => {
    if (busy || event.defaultPrevented || event.button || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    const url = linkOf(event);
    if (!url) return;
    event.preventDefault();
    visit(url, true);
  });

  // Fetch on hover, in place of the layout's prefetch rules. A page that cannot be
  // swapped goes back to the browser's own prefetch.
  document.getElementById('stk-prefetch')?.remove();
  document.addEventListener('mouseover', (event) => {
    clearTimeout(hover);
    const url = linkOf(event);
    if (!url || busy) return;
    hover = setTimeout(async () => {
      if (await get(url) || plain.has(url)) return;
      plain.add(url);
      const rules = JSON.stringify({ prefetch: [{ urls: [url] }] });
      document.head.append(Object.assign(document.createElement('script'), { type: 'speculationrules', text: rules }));
    }, 65);
  });

  history.replaceState({ ...history.state, stk: true }, '');
  window.addEventListener('popstate', (event) => {
    if (location.pathname + location.search === shown) return;
    // The page's own pushState, such as a filter in the query, is the page's to handle.
    if (!event.state?.stk && location.pathname === shown.split('?')[0]) return;
    busy ? location.reload() : visit(location.href, false);
  });
}

/**
 * Helper to resolve which component to use for a nav item
 */
function resolveNavComponent(item) {
  if ('heading' in item) return 'vertical-nav-section-title';
  if ('children' in item) return 'vertical-nav-group';
  return 'vertical-nav-link';
}

/**
 * Filter navigation items by user role
 * @param {Array} items - Navigation items
 * @param {Array} userRoles - User's roles (e.g., ['admin', 'user'])
 * @returns {Array} Filtered navigation items
 */
function filterNavByRole(items, userRoles = []) {
  // Pure on purpose: this runs inside a computed, so mutating a nav item would
  // re-trigger that computed forever (Vue 3.5 prod loops instead of warning).
  return items
    .filter(item => !item.role || userRoles.includes(item.role))
    .map(item =>
      item.children
        ? { ...item, children: filterNavByRole(item.children, userRoles) }
        : item
    );
}
