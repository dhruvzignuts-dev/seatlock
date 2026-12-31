"""Building blocks for request and response bodies."""

from typing import Annotated, Any

from pydantic import (
    AfterValidator,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    EmailStr,
    StringConstraints,
    model_validator,
)


def _reject_control_characters(value: str) -> str:
    """Refuse invisible characters. PostgreSQL cannot store some, and none belong in a name."""
    if not value.isprintable():
        raise ValueError("must not contain control characters or line breaks")
    return value


def _strip(value: Any) -> Any:
    return value.strip() if isinstance(value, str) else value


def _lower(value: str) -> str:
    return value.lower()


# Names and other one-line text: trimmed, not empty, at most 200 characters.
ShortText = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=200),
    AfterValidator(_reject_control_characters),
]

# The email policy, used everywhere an address enters the system:
#   1. remove spaces around it, 2. check the format, 3. make it lowercase.
# "  Riya@Example.com " and "riya@example.com" are therefore the same account.
Email = Annotated[EmailStr, BeforeValidator(_strip), AfterValidator(_lower)]


class RequestBody(BaseModel):
    """Parent of all request bodies. A misspelled field is an error, not silently ignored."""

    model_config = ConfigDict(extra="forbid")


class PatchBody(RequestBody):
    """Parent of PATCH bodies, where the caller sends only the fields to change."""

    @model_validator(mode="before")
    @classmethod
    def check_something_to_change(cls, data: Any) -> Any:
        if isinstance(data, dict):
            if not data:
                raise ValueError("send at least one field to change")
            empty = [name for name, value in data.items() if value is None]
            if empty:
                raise ValueError(f"cannot be empty: {', '.join(empty)}")
        return data

    def changes(self) -> dict[str, Any]:
        """Return only the fields the caller actually sent."""
        return self.model_dump(exclude_unset=True)


class ResponseBody(BaseModel):
    """Parent of all responses. Can be built directly from a database object."""

    model_config = ConfigDict(from_attributes=True)


class MessageResponse(ResponseBody):
    message: str
