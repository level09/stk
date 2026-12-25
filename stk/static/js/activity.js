// Activity log entries as sentences: "Updated user Ann", and what changed under it.
const stkActivity = {
    // stk logs "User Create" and apps also write "Create CRM request": both read as "Created ...".
    verbs: {create: 'Created', update: 'Updated', delete: 'Deleted', revoke: 'Revoked', upload: 'Uploaded'},

    title(action) {
        const words = action.replace(/-[A-Z](?=[a-z])/g, part => part.toLowerCase()).split(' ');
        const at = [words.length - 1, 0].find(i => stkActivity.verbs[words[i].toLowerCase()]);
        const lower = word => (/^[A-Z][a-z]/.test(word) ? word.toLowerCase() : word);
        if (at === undefined || words.length === 1) return [words[0], ...words.slice(1).map(lower)].join(' ');
        const [verb] = words.splice(at, 1);
        return [stkActivity.verbs[verb.toLowerCase()], ...words.map(lower)].join(' ');
    },

    show(value) {
        if (value === null || value === undefined || value === '') return 'none';
        if (typeof value === 'boolean') return value ? 'yes' : 'no';
        if (Array.isArray(value)) return value.map(stkActivity.show).join(', ') || 'none';
        if (typeof value === 'object') return String(value.name ?? JSON.stringify(value));
        const text = String(value).replace(/^(\d{4}-\d\d-\d\d)T(\d\d:\d\d).*$/, '$1 $2').replace(/\s+/g, ' ');
        return text.length > 120 ? text.slice(0, 120) + '…' : text;
    },

    // What the entry is about, and its lines: an update is logged as {old, new}, anything else
    // is the record itself, whose name is enough, or a few named values.
    read({action, data, user}) {
        const isRecord = value => value !== null && typeof value === 'object' && !Array.isArray(value);
        const label = key => (key.charAt(0).toUpperCase() + key.slice(1)).replaceAll('_', ' ');
        const {show} = stkActivity;
        const title = stkActivity.title(action);
        if (data === null || data === undefined) return {title, lines: []};
        if (!isRecord(data)) return {title, lines: [{value: show(data)}]};

        const isUpdate = isRecord(data.old) && isRecord(data.new);
        const record = isUpdate ? data.new : data;
        const key = ['name', 'title', 'email', 'target_user'].find(key => record[key]);
        const subject = key && show(record[key]) !== user ? show(record[key]) : '';
        if (key && !isUpdate) return {title, subject, lines: []};

        const hidden = ['id', 'created_at', 'updated_at'];
        const keys = Object.keys(isUpdate ? {...data.old, ...data.new} : data).filter(key => !hidden.includes(key));
        if (!isUpdate) {
            return {title, subject, lines: keys.filter(key => show(data[key]) !== 'none' && !key.endsWith('_id'))
                .map(key => ({label: label(key), value: show(data[key])}))};
        }
        return {title, subject, lines: keys
            .filter(key => JSON.stringify(data.old[key]) !== JSON.stringify(data.new[key]))
            .map(key => ({label: label(key), before: show(data.old[key]), value: show(data.new[key])}))};
    },

    day(date) {
        const day = new Date(date.replace(' ', 'T'));
        const days = Math.round((new Date().setHours(0, 0, 0, 0) - new Date(day).setHours(0, 0, 0, 0)) / 86400000);
        if (days === 0) return 'Today';
        if (days === 1) return 'Yesterday';
        return day.toLocaleDateString(undefined, {weekday: 'long', day: 'numeric', month: 'long', year: 'numeric'});
    }
};

// The feed on the dashboard and the activity page. `items` come newest first.
const StkActivityFeed = {
    props: {items: {type: Array, required: true}},
    computed: {
        days() {
            const days = [];
            for (const entry of this.items) {
                const name = stkActivity.day(entry.created_at);
                if (days.at(-1)?.name !== name) days.push({name, entries: []});
                days.at(-1).entries.push({...entry, ...stkActivity.read(entry)});
            }
            return days;
        }
    },
    template: `
    <div class="stk-panel">
        <section v-for="day in days" :key="day.name">
            <h3 class="stk-panel-head">{{ day.name }}</h3>
            <ul class="stk-rows">
                <li v-for="entry in day.entries" :key="entry.id" class="stk-entry">
                    <div class="stk-grow">
                        <div>{{ entry.title }} <strong v-if="entry.subject">{{ entry.subject }}</strong></div>
                        <div v-for="line in entry.lines" class="stk-muted">
                            <template v-if="line.label">{{ line.label }}: </template>
                            <template v-if="line.before"><del>{{ line.before }}</del> → </template>{{ line.value }}
                        </div>
                    </div>
                    <div class="stk-muted stk-entry-who">{{ entry.user }}</div>
                    <time class="stk-muted" :title="entry.created_at">{{ entry.created_at.slice(11, 16) }}</time>
                </li>
            </ul>
        </section>
    </div>
    `
};
