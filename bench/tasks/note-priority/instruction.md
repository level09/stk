Add a priority to notes: `low`, `normal`, or `high`.

New notes are `normal` unless the request says otherwise, and every note that already exists becomes `normal`. A create or update with any other value is rejected with a 400 and changes nothing. The API returns `priority` with each note.

`GET /api/notes?sort=priority` lists high first, then normal, then low.
