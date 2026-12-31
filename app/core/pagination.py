"""Page through long lists with a cursor.

A cursor means "continue after this row". Page numbers would skip or repeat rows when
someone adds a record while you are reading; a cursor does not.
"""

import base64
import binascii
import json
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Annotated, Any

from fastapi import Depends, Query
from sqlalchemy import Select, tuple_
from sqlalchemy.orm import InstrumentedAttribute, Session

from app.core.errors import InvalidInputError
from app.core.schemas import ResponseBody


class Page[Item](ResponseBody):
    """One page of results. `next_cursor` is null on the last page."""

    items: list[Item]
    next_cursor: str | None


@dataclass(frozen=True)
class PageRequest:
    limit: int
    cursor: str | None


def get_page_request(
    limit: Annotated[int, Query(ge=1, le=100, description="Rows per page")] = 20,
    cursor: Annotated[
        str | None, Query(max_length=1000, description="next_cursor from the previous page")
    ] = None,
) -> PageRequest:
    return PageRequest(limit, cursor)


# Routes write `page: Paging` to accept ?limit= and ?cursor=.
Paging = Annotated[PageRequest, Depends(get_page_request)]


def _encode_cursor(sort_value: Any, row_id: uuid.UUID) -> str:
    value = sort_value.isoformat() if isinstance(sort_value, datetime) else sort_value
    return base64.urlsafe_b64encode(json.dumps([value, str(row_id)]).encode()).decode()


def _decode_cursor(cursor: str, sort_type: type) -> tuple[Any, uuid.UUID]:
    try:
        value, row_id = json.loads(base64.urlsafe_b64decode(cursor.encode()))
        if not isinstance(value, str) or not value.isprintable():
            raise ValueError
        if sort_type is datetime:
            value = datetime.fromisoformat(value)
            if value.tzinfo is None:
                raise ValueError
        return value, uuid.UUID(row_id)
    except (ValueError, TypeError, AttributeError, binascii.Error) as error:
        raise InvalidInputError("INVALID_CURSOR", "The cursor is not valid.") from error


def fetch_page(
    db: Session,
    query: Select[Any],
    page: PageRequest,
    sort_by: InstrumentedAttribute[Any],
    id_column: InstrumentedAttribute[uuid.UUID],
) -> tuple[Sequence[Any], str | None]:
    """Return one page of rows and the cursor for the next page.

    Rows are sorted by `sort_by` and then by ID. The ID breaks ties, so two events that
    start at the same time always appear in the same order.
    """
    if page.cursor:
        position = _decode_cursor(page.cursor, sort_by.type.python_type)
        query = query.where(tuple_(sort_by, id_column) > position)

    # Also select the two sorting columns, and one extra row to learn if there is a next page.
    query = query.add_columns(sort_by, id_column).order_by(sort_by, id_column)
    rows = db.execute(query.limit(page.limit + 1)).all()

    has_more = len(rows) > page.limit
    rows = rows[: page.limit]
    next_cursor = _encode_cursor(rows[-1][-2], rows[-1][-1]) if has_more else None

    # Remove the sorting columns again. A query for one thing gives a plain list of it.
    items = [row[0] if len(row) == 3 else tuple(row[:-2]) for row in rows]
    return items, next_cursor
