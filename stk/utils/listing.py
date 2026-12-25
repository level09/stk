"""What every list endpoint shares."""

from quart import request
from sqlalchemy import String, func


def sort_by(query, columns, default):
    """Order a list by ``?sort=name``, or ``?sort=-name`` for descending.

    ``columns`` maps the names a client may sort by to their columns; any other name
    gives the ``default`` order. ``default`` must be unique, such as ``Note.id``: it also
    breaks ties, so no row repeats or goes missing between pages.
    """
    sort = request.args.get("sort", "")
    column = columns.get(sort.removeprefix("-"))
    if column is None:
        return query.order_by(default)
    if isinstance(column.type, String):
        column = func.lower(column)
    return query.order_by(column.desc() if sort[0] == "-" else column.asc(), default)
