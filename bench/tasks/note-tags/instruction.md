Notes need tags so people can group them.

A note can have several tags, and the same tag can be on many notes. Tags are just names. When a note is created or updated through the API with `item.tags` as a list of names, any tag that does not exist yet is created, and the note's tags become exactly that list.

`GET /api/notes` should return each note with a `tags` field: the note's tag names, sorted. `GET /api/notes?tag=urgent` lists only the notes tagged `urgent`, and its `total` counts only those.
