Right now only admins can use Notes. We want every signed-in user to have their own notes.

Each note belongs to the user who created it. A user sees only their own notes in the list and the page, and can only edit or delete their own. Admins still see and manage everyone's notes. Notes that already exist have no owner; only admins see those.

Include the owner's id as `user_id` in each note the API returns.
