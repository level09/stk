/**
 * stk Components Registration
 * Registers all custom components globally on a Vue app
 */

function registerStkComponents(app) {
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

/** A v-data-table-server's options as the query of a list endpoint. */
function tableParams({ page, itemsPerPage, sortBy = [] }) {
  const [sort] = sortBy;
  return { page, per_page: itemsPerPage, sort: sort && (sort.order === 'desc' ? '-' : '') + sort.key };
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
