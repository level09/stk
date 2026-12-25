/**
 * VerticalNavLink Component
 * Renders a single navigation link item
 */

const VerticalNavLink = {
  name: 'VerticalNavLink',

  props: {
    item: {
      type: Object,
      required: true
    }
  },

  template: `
    <li class="nav-link" :class="{ 'active': isActive }">
      <a :href="item.to" :title="item.title" :target="item.target || '_self'">
        <i v-if="item.icon" :class="item.icon" class="nav-item-icon"></i>
        <span class="nav-item-title">{{ item.title }}</span>
        <span v-if="item.badge" class="nav-item-badge" :class="item.badgeClass || ''">
          {{ item.badge }}
        </span>
      </a>
    </li>
  `,

  computed: {
    isActive() {
      const currentPath = stkPage.path;
      // Exact match or starts with (for nested routes); `match` lists other pages of the entry
      return [this.item.to, ...(this.item.match || [])].some(to =>
        currentPath === to || (to !== '/' && currentPath.startsWith(to + '/')));
    }
  }
};
