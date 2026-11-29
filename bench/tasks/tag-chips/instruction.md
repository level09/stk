Notes need tags, and people want to see and use them on the notes page.

A note can have several tags, and the same tag can be on many notes. Tags are just names. When a note is created or updated through the API with `item.tags` as a list of names, any tag that does not exist yet is created, and the note's tags become exactly that list. `GET /api/notes` returns each note with a `tags` field, its tag names sorted, and `GET /api/notes?tag=urgent` lists only the notes tagged `urgent`, with `total` counting only those.

On the notes page, each row shows its note's tags as chips. Clicking a chip filters the table to notes with that tag, and the filter can be cleared again.
