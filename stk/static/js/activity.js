// Reads an activity log entry for people: what it was about and what changed.
const stkActivity = {
    // An update is logged as {old, new}; anything else is one record or a few named values.
    details(data) {
        const isRecord = value => value !== null && typeof value === 'object' && !Array.isArray(value);
        if (data === null || data === undefined) return {changed: false, rows: []};
        if (!isRecord(data)) return {changed: false, rows: [{label: 'Value', value: stkActivity.show(data)}]};

        const label = key => (key.charAt(0).toUpperCase() + key.slice(1)).replaceAll('_', ' ');
        const automatic = ['id', 'created_at', 'updated_at'];
        if (isRecord(data.old) && isRecord(data.new)) {
            const keys = Object.keys({...data.old, ...data.new}).filter(key =>
                !automatic.includes(key) && JSON.stringify(data.old[key]) !== JSON.stringify(data.new[key]));
            return {changed: true, rows: keys.map(key => (
                {label: label(key), before: stkActivity.show(data.old[key]), value: stkActivity.show(data.new[key])}))};
        }
        const filled = Object.keys(data).filter(key => stkActivity.show(data[key]) !== 'none');
        const keys = filled.filter(key => !automatic.includes(key));
        return {changed: false, rows: (keys.length ? keys : filled).map(key => (
            {label: label(key), value: stkActivity.show(data[key])}))};
    },

    show(value) {
        if (value === null || value === undefined || value === '') return 'none';
        if (typeof value === 'boolean') return value ? 'yes' : 'no';
        if (Array.isArray(value)) return value.map(stkActivity.show).join(', ') || 'none';
        if (typeof value === 'object') return String(value.name ?? JSON.stringify(value));
        return String(value).replace(/^(\d{4}-\d\d-\d\d)T(\d\d:\d\d).*$/, '$1 $2');
    },

    summary(data) {
        const {changed, rows} = stkActivity.details(data);
        const record = (changed ? data.old : data) ?? {};
        const key = ['name', 'title', 'email'].find(key => record[key]);
        const subject = key && stkActivity.show(record[key]);
        if (!changed && subject) return subject;
        const parts = rows.slice(0, 2).map(row =>
            changed ? `${row.label}: ${row.before} → ${row.value}` : `${row.label}: ${row.value}`);
        if (rows.length > 2) parts.push(`${rows.length - 2} more`);
        if (changed && !rows.length) parts.push('no changes');
        if (changed && subject && data.new[key] === record[key]) parts.unshift(subject);
        return parts.join(' · ');
    },

    ago(date) {
        const seconds = (new Date(date.replace(' ', 'T')) - Date.now()) / 1000;
        const [unit, size] = [['day', 86400], ['hour', 3600], ['minute', 60]]
            .find(([, size]) => Math.abs(seconds) >= size) || ['second', 1];
        if (unit === 'second') return 'just now';
        return new Intl.RelativeTimeFormat('en', {numeric: 'auto'}).format(Math.round(seconds / size), unit);
    }
};
