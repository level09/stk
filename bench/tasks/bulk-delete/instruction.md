Admins clean up notes in batches and want to delete several at once.

Add `POST /api/notes/bulk-delete` taking `{"item": {"ids": [1, 2, 3]}}`. It deletes those notes and records the same audit entry for each one that a single delete records.

If any of the ids does not exist, delete nothing and answer 404 with the missing ids in a `missing` list.
